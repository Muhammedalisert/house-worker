from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import UserSummary

TaskStatus = Literal["pending", "in_progress", "completed", "cancelled"]
TaskPriority = Literal["low", "medium", "high", "urgent"]


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=150, examples=["Bulasiklari makineye yerlestir"])
    description: str | None = Field(default=None, max_length=1000)
    assigned_to_id: int | None = Field(
        default=None,
        ge=1,
        description="Istege bagli: isin atanacagi ev uyesinin integer user_id degeri (bos ise atanmamis olur)",
        examples=[2],
    )
    priority: TaskPriority = "medium"
    due_date: datetime | None = None

    @field_validator("title")
    @classmethod
    def strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Bu alan bos birakilamaz.")
        return cleaned


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=1000)
    assigned_to_id: int | None = Field(
        default=None,
        ge=1,
        description="Yeni sorumlu ev uyesinin integer user_id degeri",
    )
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    due_date: datetime | None = None


class TaskResponse(BaseModel):
    id: int
    house_id: int
    title: str
    description: str | None = None
    status: TaskStatus
    priority: TaskPriority
    due_date: datetime | None = None
    completed_at: datetime | None = None
    created_by: UserSummary
    assigned_to: UserSummary | None = None
    created_at: datetime
    updated_at: datetime
