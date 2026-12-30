from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.database import get_database, get_next_sequence
from app.core.deps import get_current_user
from app.core.security import utc_now
from app.schemas.common import MessageResponse
from app.schemas.shopping import (
    ShoppingItemCreate,
    ShoppingItemResponse,
)
from app.services.house_service import (
    build_user_summary_map,
    fallback_user_summary,
    get_house_and_verify_member,
    verify_house_member_id,
)

router = APIRouter(
    prefix="/houses/{house_id}/shopping",
    tags=["Alışveriş Listesi (Shopping List)"],
)


def _serialize_item(item: dict, user_map: dict) -> ShoppingItemResponse:
    added_by_id = int(item["added_by"])
    added_by = user_map.get(added_by_id) or fallback_user_summary(added_by_id)

    assigned_to = None
    if item.get("assigned_to") is not None:
        aid = int(item["assigned_to"])
        assigned_to = user_map.get(aid) or fallback_user_summary(aid)

    purchased_by = None
    if item.get("purchased_by") is not None:
        pid = int(item["purchased_by"])
        purchased_by = user_map.get(pid) or fallback_user_summary(pid)

    return ShoppingItemResponse(
        id=int(item["_id"]),
        house_id=int(item["house_id"]),
        name=item["name"],
        quantity=item["quantity"],
        category=item["category"],
        note=item.get("note"),
        is_purchased=item.get("is_purchased", False),
        added_by=added_by,
        assigned_to=assigned_to,
        purchased_by=purchased_by,
        purchased_at=item.get("purchased_at"),
        created_at=item["created_at"],
        updated_at=item["updated_at"],
    )


def _collect_item_user_ids(items: list[dict]) -> set[int]:
    ids: set[int] = set()
    for item in items:
        ids.add(int(item["added_by"]))
        if item.get("assigned_to") is not None:
            ids.add(int(item["assigned_to"]))
        if item.get("purchased_by") is not None:
            ids.add(int(item["purchased_by"]))
    return ids


@router.post(
    "",
    response_model=ShoppingItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Evin alışveriş listesine integer ID ile yeni ürün ekle",
)
async def add_shopping_item(
    payload: ShoppingItemCreate,
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ShoppingItemResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)

    assigned_id = None
    if payload.assigned_to_id is not None:
        assigned_id = await verify_house_member_id(db, house, payload.assigned_to_id)

    now = utc_now()
    item_id = await get_next_sequence(db, "shopping_items")
    item_doc = {
        "_id": item_id,
        "house_id": int(house["_id"]),
        "name": payload.name,
        "quantity": payload.quantity,
        "category": payload.category,
        "note": payload.note,
        "is_purchased": False,
        "added_by": user_id,
        "assigned_to": assigned_id,
        "purchased_by": None,
        "purchased_at": None,
        "created_at": now,
        "updated_at": now,
    }

    await db.shopping_items.insert_one(item_doc)
    user_map = await build_user_summary_map(db, house)
    return _serialize_item(item_doc, user_map)


@router.get(
    "",
    response_model=list[ShoppingItemResponse],
    summary="Evin alışveriş listesini integer house_id ile getir",
)
async def list_shopping_items(
    house_id: int = Path(..., ge=1),
    is_purchased: bool | None = Query(default=None),
    category: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> list[ShoppingItemResponse]:
    house = await get_house_and_verify_member(db, house_id, int(current_user["_id"]))

    query: dict = {"house_id": int(house["_id"])}
    if is_purchased is not None:
        query["is_purchased"] = is_purchased
    if category:
        query["category"] = category.strip()

    items = (
        await db.shopping_items.find(query)
        .sort([("is_purchased", 1), ("_id", -1)])
        .to_list(length=500)
    )
    user_map = await build_user_summary_map(
        db, house, extra_user_ids=_collect_item_user_ids(items)
    )
    return [_serialize_item(item, user_map) for item in items]


@router.delete(
    "/purchased",
    response_model=MessageResponse,
    summary="Alınmış olarak işaretlenen tüm ürünleri listeden temizle",
)
async def clear_purchased_items(
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    house = await get_house_and_verify_member(db, house_id, int(current_user["_id"]))
    result = await db.shopping_items.delete_many(
        {"house_id": int(house["_id"]), "is_purchased": True}
    )
    return MessageResponse(
        message=f"Alınan {result.deleted_count} ürün listeden temizlendi."
    )


@router.patch(
    "/{item_id}/toggle",
    response_model=ShoppingItemResponse,
    summary="Ürünün alındı/alınmadı durumunu integer item_id ile tek tıkla değiştir",
)
async def toggle_shopping_item(
    house_id: int = Path(..., ge=1),
    item_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ShoppingItemResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)
    item = await db.shopping_items.find_one({"_id": item_id, "house_id": int(house["_id"])})
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alışveriş ürünü bulunamadı.",
        )

    now = utc_now()
    new_state = not item.get("is_purchased", False)
    updates = {
        "is_purchased": new_state,
        "purchased_by": user_id if new_state else None,
        "purchased_at": now if new_state else None,
        "updated_at": now,
    }
    await db.shopping_items.update_one({"_id": item_id}, {"$set": updates})
    updated = await db.shopping_items.find_one({"_id": item_id})
    user_map = await build_user_summary_map(
        db, house, extra_user_ids=_collect_item_user_ids([updated])
    )
    return _serialize_item(updated, user_map)


@router.delete(
    "/{item_id}",
    response_model=MessageResponse,
    summary="Alışveriş listesinden integer item_id ile ürün sil",
)
async def delete_shopping_item(
    house_id: int = Path(..., ge=1),
    item_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    house = await get_house_and_verify_member(db, house_id, int(current_user["_id"]))
    result = await db.shopping_items.delete_one(
        {"_id": item_id, "house_id": int(house["_id"])}
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Alışveriş ürünü bulunamadı.",
        )
    return MessageResponse(message="Ürün alışveriş listesinden silindi.")
