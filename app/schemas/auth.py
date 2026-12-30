from datetime import datetime
import re
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
OTP_PATTERN = re.compile(r"^\d{6}$")


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32, examples=["kullaniciadi"])
    email: EmailStr = Field(..., examples=["example@mail.com"])
    password: str = Field(..., min_length=6, max_length=128, examples=["GucluSifre123"])
    full_name: str = Field(..., min_length=2, max_length=80, examples=["Ad Soyad"])

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        cleaned = v.strip()
        if not USERNAME_PATTERN.match(cleaned):
            raise ValueError(
                "Kullanıcı adı 3-32 karakter olmalı; sadece harf, rakam, '_', '.' ve '-' içerebilir."
            )
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("full_name")
    @classmethod
    def clean_full_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Ad soyad en az 2 karakter olmalıdır.")
        return cleaned


class RegisterResponse(BaseModel):
    message: str
    user_id: int
    username: str
    email: str
    email_sent: bool
    dev_code: str | None = None


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6, examples=["123456"])

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        cleaned = v.strip()
        if not OTP_PATTERN.match(cleaned):
            raise ValueError("Doğrulama kodu 6 haneli rakam olmalıdır.")
        return cleaned


class ResendCodeRequest(BaseModel):
    email: EmailStr
    purpose: Literal["register", "reset_password"] = "register"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class ResendCodeResponse(BaseModel):
    message: str
    email_sent: bool
    dev_code: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(
        ...,
        min_length=3,
        max_length=120,
        description="Kullanici adi veya e-posta adresi",
        examples=["kullaniciadi"],
    )
    password: str = Field(..., min_length=1, max_length=128)


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6)
    new_password: str = Field(..., min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        cleaned = v.strip()
        if not OTP_PATTERN.match(cleaned):
            raise ValueError("Doğrulama kodu 6 haneli rakam olmalıdır.")
        return cleaned


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class UserProfile(BaseModel):
    id: int
    username: str
    email: str
    full_name: str
    is_verified: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserProfile
