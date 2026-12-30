from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.schemas.common import UserSummary
from app.schemas.house import HouseMemberResponse, HouseResponse


async def get_house_and_verify_member(
    db: AsyncIOMotorDatabase,
    house_id: int,
    user_id: int,
    require_admin: bool = False,
) -> dict:
    house = await db.houses.find_one({"_id": house_id})
    if not house:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ev bulunamadı.",
        )

    is_member = any(member["user_id"] == user_id for member in house.get("members", []))
    if not is_member:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu eve erişim yetkiniz yok.",
        )

    if require_admin and house["admin_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bu işlem sadece ev yöneticisi tarafından yapılabilir.",
        )

    return house


async def verify_house_member_id(
    db: AsyncIOMotorDatabase,
    house: dict,
    target_user_id: int,
) -> int:
    """
    Verilen integer user_id degerinin evin uyesi oldugunu dogrular.
    Name/username degil yalnizca integer ID kabul eder.
    """
    member_ids = {m["user_id"] for m in house.get("members", [])}
    if target_user_id not in member_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Kullanıcı ID ({target_user_id}) bu evin üyesi değil.",
        )

    user = await db.users.find_one({"_id": target_user_id})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Kullanıcı ID ({target_user_id}) bulunamadı.",
        )
    return target_user_id


async def build_user_summary_map(
    db: AsyncIOMotorDatabase,
    house: dict,
    extra_user_ids: set[int] | None = None,
) -> dict[int, UserSummary]:
    member_meta: dict[int, dict] = {
        m["user_id"]: m for m in house.get("members", [])
    }
    user_ids = set(member_meta.keys())
    if extra_user_ids:
        user_ids.update(extra_user_ids)

    if not user_ids:
        return {}

    users = await db.users.find({"_id": {"$in": list(user_ids)}}).to_list(length=len(user_ids))
    summary_map: dict[int, UserSummary] = {}
    for user in users:
        uid = int(user["_id"])
        meta = member_meta.get(uid)
        summary_map[uid] = UserSummary(
            id=uid,
            username=user["username"],
            full_name=user["full_name"],
            email=user["email"],
            role=meta["role"] if meta else None,
        )
    return summary_map


def fallback_user_summary(user_id: int) -> UserSummary:
    return UserSummary(
        id=int(user_id),
        username="silinmis_kullanici",
        full_name="Silinmiş Kullanıcı",
        email="",
    )


async def serialize_house(
    db: AsyncIOMotorDatabase,
    house: dict,
    current_user_id: int,
) -> HouseResponse:
    member_docs = house.get("members", [])
    user_ids = [m["user_id"] for m in member_docs]
    users = await db.users.find({"_id": {"$in": user_ids}}).to_list(length=len(user_ids))
    users_by_id = {int(u["_id"]): u for u in users}

    members: list[HouseMemberResponse] = []
    for member in member_docs:
        user = users_by_id.get(int(member["user_id"]))
        if not user:
            continue
        members.append(
            HouseMemberResponse(
                user_id=int(user["_id"]),
                username=user["username"],
                full_name=user["full_name"],
                email=user["email"],
                role=member["role"],
                joined_at=member["joined_at"],
            )
        )

    my_role = "admin" if int(house["admin_id"]) == int(current_user_id) else "member"
    return HouseResponse(
        id=int(house["_id"]),
        name=house["name"],
        description=house.get("description"),
        admin_id=int(house["admin_id"]),
        my_role=my_role,
        member_count=len(members),
        members=members,
        created_at=house["created_at"],
        updated_at=house["updated_at"],
    )
