from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import UserSummary


class ShoppingItemCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, examples=["Sut"])
    quantity: str = Field(default="1", min_length=1, max_length=50, examples=["2 litre"])
    category: str = Field(default="Genel", min_length=1, max_length=50, examples=["Market"])
    note: str | None = Field(default=None, max_length=300, examples=["Laktozsuz olsun"])
    assigned_to_id: int | None = Field(
        default=None,
        ge=1,
        description="Istege bagli: almasini istediginiz ev uyesinin integer user_id degeri",
        examples=[2],
    )

    @field_validator("name", "quantity", "category")
    @classmethod
    def strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Bu alan bos birakilamaz.")
        return cleaned


class ShoppingItemResponse(BaseModel):
    id: int
    house_id: int
    name: str
    quantity: str
    category: str
    note: str | None = None
    is_purchased: bool
    added_by: UserSummary
    assigned_to: UserSummary | None = None
    purchased_by: UserSummary | None = None
    purchased_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
