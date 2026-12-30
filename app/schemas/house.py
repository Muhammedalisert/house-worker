from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class HouseCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=80, examples=["Ana Ev"])
    description: str | None = Field(default=None, max_length=300)

    @field_validator("name")
    @classmethod
    def strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Bu alan bos birakilamaz.")
        return cleaned


class HouseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=300)


class AddMemberRequest(BaseModel):
    user_id: int = Field(
        ...,
        ge=1,
        description="Eve eklenecek dogrulanmis kullanicinin integer ID degeri",
        examples=[2],
    )


class TransferAdminRequest(BaseModel):
    new_admin_user_id: int = Field(
        ...,
        ge=1,
        description="Yeni yonetici olacak ev uyesinin integer ID degeri",
        examples=[2],
    )


class HouseMemberResponse(BaseModel):
    user_id: int
    username: str
    full_name: str
    email: str
    role: Literal["admin", "member"]
    joined_at: datetime


class HouseResponse(BaseModel):
    id: int
    name: str
    description: str | None = None
    admin_id: int
    my_role: Literal["admin", "member"]
    member_count: int
    members: list[HouseMemberResponse]
    created_at: datetime
    updated_at: datetime
