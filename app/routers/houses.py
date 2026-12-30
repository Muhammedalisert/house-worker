from fastapi import APIRouter, Depends, HTTPException, Path, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.database import get_database, get_next_sequence
from app.core.deps import get_current_user
from app.core.security import utc_now
from app.schemas.common import MessageResponse
from app.schemas.house import (
    AddMemberRequest,
    HouseCreate,
    HouseResponse,
    HouseUpdate,
    TransferAdminRequest,
)
from app.services.house_service import get_house_and_verify_member, serialize_house

router = APIRouter(prefix="/houses", tags=["Ev Yönetimi (Houses)"])


async def _unassign_departing_member_work(
    db: AsyncIOMotorDatabase,
    house_id: int,
    departing_user_id: int,
) -> None:
    """Evden ayrılan/çıkarılan üyenin açık görev ve alınmamış alışveriş atamalarını temizler."""
    now = utc_now()
    await db.tasks.update_many(
        {
            "house_id": house_id,
            "assigned_to": departing_user_id,
            "status": {"$in": ["pending", "in_progress"]},
        },
        {"$set": {"assigned_to": None, "updated_at": now}},
    )
    await db.shopping_items.update_many(
        {
            "house_id": house_id,
            "assigned_to": departing_user_id,
            "is_purchased": False,
        },
        {"$set": {"assigned_to": None, "updated_at": now}},
    )


@router.post(
    "",
    response_model=HouseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Yeni ev oluştur (integer ID, oluşturan kişi tek yönetici olur)",
)
async def create_house(
    payload: HouseCreate,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> HouseResponse:
    now = utc_now()
    user_id = int(current_user["_id"])
    house_id = await get_next_sequence(db, "houses")

    house_doc = {
        "_id": house_id,
        "name": payload.name,
        "description": payload.description,
        "admin_id": user_id,
        "members": [
            {
                "user_id": user_id,
                "role": "admin",
                "joined_at": now,
            }
        ],
        "created_at": now,
        "updated_at": now,
    }

    await db.houses.insert_one(house_doc)
    return await serialize_house(db, house_doc, user_id)


@router.get(
    "",
    response_model=list[HouseResponse],
    summary="Kullanıcının üyesi olduğu tüm evleri listele",
)
async def list_my_houses(
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> list[HouseResponse]:
    user_id = int(current_user["_id"])
    houses = (
        await db.houses.find({"members.user_id": user_id})
        .sort("_id", 1)
        .to_list(length=100)
    )
    return [await serialize_house(db, house, user_id) for house in houses]


@router.get(
    "/{house_id}",
    response_model=HouseResponse,
    summary="Ev detayını ve üyelerini integer house_id ile getir",
)
async def get_house(
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> HouseResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)
    return await serialize_house(db, house, user_id)


@router.patch(
    "/{house_id}",
    response_model=HouseResponse,
    summary="Ev bilgilerini integer house_id ile güncelle (sadece ev yöneticisi)",
)
async def update_house(
    payload: HouseUpdate,
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> HouseResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(
        db, house_id, user_id, require_admin=True
    )

    update_fields: dict = {"updated_at": utc_now()}
    if payload.name is not None:
        cleaned = payload.name.strip()
        if len(cleaned) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Ev adı en az 2 karakter olmalıdır.",
            )
        update_fields["name"] = cleaned
    if payload.description is not None:
        update_fields["description"] = payload.description

    await db.houses.update_one({"_id": house["_id"]}, {"$set": update_fields})
    updated = await db.houses.find_one({"_id": house["_id"]})
    return await serialize_house(db, updated, user_id)


@router.delete(
    "/{house_id}",
    response_model=MessageResponse,
    summary="Evi ve bağlı görev/alışveriş verilerini integer house_id ile sil (sadece ev yöneticisi)",
)
async def delete_house(
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(
        db, house_id, user_id, require_admin=True
    )

    await db.tasks.delete_many({"house_id": house["_id"]})
    await db.shopping_items.delete_many({"house_id": house["_id"]})
    await db.houses.delete_one({"_id": house["_id"]})
    return MessageResponse(message="Ev ve bağlı tüm kayıtlar silindi.")


@router.post(
    "/{house_id}/members",
    response_model=HouseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Eve integer user_id ile yeni üye ekle (sadece ev yöneticisi)",
)
async def add_member(
    payload: AddMemberRequest,
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> HouseResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(
        db, house_id, user_id, require_admin=True
    )

    target_user = await db.users.find_one({"_id": payload.user_id})
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ID={payload.user_id} olan kullanıcı bulunamadı.",
        )

    if not target_user.get("is_verified", False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kullanıcının e-posta adresi henüz doğrulanmamış.",
        )

    target_uid = int(target_user["_id"])
    if any(int(m["user_id"]) == target_uid for m in house.get("members", [])):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bu kullanıcı zaten evin üyesi.",
        )

    now = utc_now()
    new_member = {
        "user_id": target_uid,
        "role": "member",
        "joined_at": now,
    }

    await db.houses.update_one(
        {"_id": house["_id"]},
        {"$push": {"members": new_member}, "$set": {"updated_at": now}},
    )
    updated = await db.houses.find_one({"_id": house["_id"]})
    return await serialize_house(db, updated, user_id)


@router.delete(
    "/{house_id}/members/{member_user_id}",
    response_model=HouseResponse,
    summary="Evden integer user_id ile üye çıkar (sadece ev yöneticisi)",
)
async def remove_member(
    house_id: int = Path(..., ge=1),
    member_user_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> HouseResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(
        db, house_id, user_id, require_admin=True
    )

    if member_user_id == int(house["admin_id"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ev yöneticisi kendini çıkaramaz. Önce yönetici yetkisini devredin veya evi silin.",
        )

    if not any(int(m["user_id"]) == member_user_id for m in house.get("members", [])):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kullanıcı bu evin üyesi değil.",
        )

    await db.houses.update_one(
        {"_id": house["_id"]},
        {
            "$pull": {"members": {"user_id": member_user_id}},
            "$set": {"updated_at": utc_now()},
        },
    )
    await _unassign_departing_member_work(db, int(house["_id"]), member_user_id)
    updated = await db.houses.find_one({"_id": house["_id"]})
    return await serialize_house(db, updated, user_id)


@router.post(
    "/{house_id}/transfer-admin",
    response_model=HouseResponse,
    summary="Ev yöneticiliğini integer new_admin_user_id ile başka bir üyeye devret",
)
async def transfer_admin(
    payload: TransferAdminRequest,
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> HouseResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(
        db, house_id, user_id, require_admin=True
    )
    new_admin_id = payload.new_admin_user_id

    if new_admin_id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Zaten ev yöneticisisiniz.",
        )

    if not any(int(m["user_id"]) == new_admin_id for m in house.get("members", [])):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Hedef kullanıcı bu evin üyesi değil.",
        )

    updated_members = []
    for member in house["members"]:
        member_copy = dict(member)
        member_copy["role"] = "admin" if int(member_copy["user_id"]) == new_admin_id else "member"
        updated_members.append(member_copy)

    await db.houses.update_one(
        {"_id": house["_id"]},
        {
            "$set": {
                "admin_id": new_admin_id,
                "members": updated_members,
                "updated_at": utc_now(),
            }
        },
    )
    updated = await db.houses.find_one({"_id": house["_id"]})
    return await serialize_house(db, updated, user_id)


@router.post(
    "/{house_id}/leave",
    response_model=MessageResponse,
    summary="Evden ayrıl (yönetici olmayan üyeler için)",
)
async def leave_house(
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)

    if int(house["admin_id"]) == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ev yöneticisi ayrılmadan önce yöneticiliği devretmeli veya evi silmelidir.",
        )

    await db.houses.update_one(
        {"_id": house["_id"]},
        {
            "$pull": {"members": {"user_id": user_id}},
            "$set": {"updated_at": utc_now()},
        },
    )
    await _unassign_departing_member_work(db, int(house["_id"]), user_id)
    return MessageResponse(message="Evden başarıyla ayrıldınız.")
