from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.database import get_database, get_next_sequence
from app.core.deps import get_current_user
from app.core.security import utc_now
from app.schemas.common import MessageResponse
from app.schemas.task import (
    TaskCreate,
    TaskPriority,
    TaskResponse,
    TaskStatus,
    TaskUpdate,
)
from app.services.house_service import (
    build_user_summary_map,
    fallback_user_summary,
    get_house_and_verify_member,
    verify_house_member_id,
)

router = APIRouter(prefix="/houses/{house_id}/tasks", tags=["Görevler (Tasks)"])


def _serialize_task(task: dict, user_map: dict) -> TaskResponse:
    created_by_id = int(task["created_by"])
    created_by = user_map.get(created_by_id) or fallback_user_summary(created_by_id)

    assigned_to = None
    if task.get("assigned_to") is not None:
        assigned_to_id = int(task["assigned_to"])
        assigned_to = user_map.get(assigned_to_id) or fallback_user_summary(assigned_to_id)

    return TaskResponse(
        id=int(task["_id"]),
        house_id=int(task["house_id"]),
        title=task["title"],
        description=task.get("description"),
        status=task["status"],
        priority=task["priority"],
        due_date=task.get("due_date"),
        completed_at=task.get("completed_at"),
        created_by=created_by,
        assigned_to=assigned_to,
        created_at=task["created_at"],
        updated_at=task["updated_at"],
    )


@router.post(
    "",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Evde yapılacak iş oluştur (isteğe bağlı integer assigned_to_id ile ata)",
)
async def create_task(
    payload: TaskCreate,
    house_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> TaskResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)

    assignee_id = None
    if payload.assigned_to_id is not None:
        assignee_id = await verify_house_member_id(db, house, payload.assigned_to_id)

    now = utc_now()
    task_id = await get_next_sequence(db, "tasks")
    task_doc = {
        "_id": task_id,
        "house_id": int(house["_id"]),
        "title": payload.title,
        "description": payload.description,
        "status": "pending",
        "priority": payload.priority,
        "due_date": payload.due_date,
        "completed_at": None,
        "created_by": user_id,
        "assigned_to": assignee_id,
        "created_at": now,
        "updated_at": now,
    }

    await db.tasks.insert_one(task_doc)
    user_map = await build_user_summary_map(db, house)
    return _serialize_task(task_doc, user_map)


@router.get(
    "",
    response_model=list[TaskResponse],
    summary="Evdeki tüm görevleri listele (integer ID ve durum filtre destekli)",
)
async def list_tasks(
    house_id: int = Path(..., ge=1),
    task_status: TaskStatus | None = Query(default=None, alias="status"),
    priority: TaskPriority | None = Query(default=None),
    assigned_to_id: int | None = Query(
        default=None,
        ge=1,
        description="Belirli bir uyeye atanan gorevler (integer user_id)",
    ),
    created_by_id: int | None = Query(
        default=None,
        ge=1,
        description="Belirli bir uyenin olusturdugu gorevler (integer user_id)",
    ),
    only_mine: bool = Query(
        default=False,
        description="True ise sadece bana atanan gorevleri getirir",
    ),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> list[TaskResponse]:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)

    query: dict = {"house_id": int(house["_id"])}
    if task_status:
        query["status"] = task_status
    if priority:
        query["priority"] = priority
    if only_mine:
        query["assigned_to"] = user_id
    elif assigned_to_id is not None:
        await verify_house_member_id(db, house, assigned_to_id)
        query["assigned_to"] = assigned_to_id

    if created_by_id is not None:
        await verify_house_member_id(db, house, created_by_id)
        query["created_by"] = created_by_id

    tasks = await db.tasks.find(query).sort("_id", -1).to_list(length=500)

    extra_ids = {int(t["created_by"]) for t in tasks} | {
        int(t["assigned_to"]) for t in tasks if t.get("assigned_to") is not None
    }
    user_map = await build_user_summary_map(db, house, extra_user_ids=extra_ids)
    return [_serialize_task(task, user_map) for task in tasks]


@router.patch(
    "/{task_id}",
    response_model=TaskResponse,
    summary="Görevi integer task_id ile güncelle (durum, başlık, öncelik veya assigned_to_id)",
)
async def update_task(
    payload: TaskUpdate,
    house_id: int = Path(..., ge=1),
    task_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> TaskResponse:
    house = await get_house_and_verify_member(db, house_id, int(current_user["_id"]))
    task = await db.tasks.find_one({"_id": task_id, "house_id": int(house["_id"])})
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Görev bulunamadı.",
        )

    now = utc_now()
    updates: dict = {"updated_at": now}
    data = payload.model_dump(exclude_unset=True)

    if "title" in data and data["title"] is not None:
        cleaned = data["title"].strip()
        if len(cleaned) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Görev başlığı en az 2 karakter olmalıdır.",
            )
        updates["title"] = cleaned

    if "description" in data:
        updates["description"] = data["description"]

    if "priority" in data and data["priority"] is not None:
        updates["priority"] = data["priority"]

    if "due_date" in data:
        updates["due_date"] = data["due_date"]

    if "assigned_to_id" in data:
        if data["assigned_to_id"] is not None:
            assignee_id = await verify_house_member_id(db, house, data["assigned_to_id"])
            updates["assigned_to"] = assignee_id
        else:
            updates["assigned_to"] = None

    if "status" in data and data["status"] is not None:
        updates["status"] = data["status"]
        updates["completed_at"] = now if data["status"] == "completed" else None

    await db.tasks.update_one({"_id": task_id}, {"$set": updates})
    updated = await db.tasks.find_one({"_id": task_id})
    extra_ids = {int(updated["created_by"])}
    if updated.get("assigned_to") is not None:
        extra_ids.add(int(updated["assigned_to"]))
    user_map = await build_user_summary_map(db, house, extra_user_ids=extra_ids)
    return _serialize_task(updated, user_map)


@router.delete(
    "/{task_id}",
    response_model=MessageResponse,
    summary="Görevi integer task_id ile sil (oluşturan kişi veya ev yöneticisi)",
)
async def delete_task(
    house_id: int = Path(..., ge=1),
    task_id: int = Path(..., ge=1),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    user_id = int(current_user["_id"])
    house = await get_house_and_verify_member(db, house_id, user_id)
    task = await db.tasks.find_one({"_id": task_id, "house_id": int(house["_id"])})
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Görev bulunamadı.",
        )

    is_admin = int(house["admin_id"]) == user_id
    is_creator = int(task["created_by"]) == user_id
    if not (is_admin or is_creator):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Görevi sadece oluşturan kişi veya ev yöneticisi silebilir.",
        )

    await db.tasks.delete_one({"_id": task_id})
    return MessageResponse(message="Görev silindi.")
