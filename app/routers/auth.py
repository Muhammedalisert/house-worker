from datetime import timedelta, timezone
import re

from fastapi import APIRouter, Depends, HTTPException, Query, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo.errors import DuplicateKeyError

from app.core.config import get_settings
from app.core.database import get_database, get_next_sequence
from app.core.deps import get_current_user, parse_int_id
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_otp_code,
    hash_otp_code,
    hash_password,
    utc_now,
    verify_otp_code,
    verify_password,
)
from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RefreshTokenRequest,
    RegisterRequest,
    RegisterResponse,
    ResendCodeRequest,
    ResendCodeResponse,
    ResetPasswordRequest,
    TokenResponse,
    UserProfile,
    VerifyEmailRequest,
)
from app.schemas.common import MessageResponse, UserSummary
from app.services.brevo_service import send_verification_email

router = APIRouter(prefix="/auth", tags=["Kimlik Doğrulama (Auth)"])


def _serialize_user(user: dict) -> UserProfile:
    return UserProfile(
        id=int(user["_id"]),
        username=user["username"],
        email=user["email"],
        full_name=user["full_name"],
        is_verified=user.get("is_verified", False),
        created_at=user["created_at"],
    )


def _ensure_utc(dt):
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


async def _enforce_otp_cooldown(
    db: AsyncIOMotorDatabase,
    email: str,
    purpose: str,
) -> None:
    settings = get_settings()
    existing_otp = await db.verification_codes.find_one(
        {"email": email, "purpose": purpose}
    )
    if existing_otp:
        elapsed = (utc_now() - _ensure_utc(existing_otp["created_at"])).total_seconds()
        if elapsed < settings.OTP_RESEND_COOLDOWN_SECONDS:
            wait_sec = int(settings.OTP_RESEND_COOLDOWN_SECONDS - elapsed) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Yeni kod istemek için lütfen {wait_sec} saniye bekleyin.",
            )


async def _issue_otp_and_send(
    db: AsyncIOMotorDatabase,
    email: str,
    full_name: str,
    purpose: str,
) -> dict:
    settings = get_settings()
    now = utc_now()
    code = generate_otp_code()
    expires_at = now + timedelta(minutes=settings.OTP_EXPIRE_MINUTES)

    await db.verification_codes.delete_many({"email": email, "purpose": purpose})
    otp_id = await get_next_sequence(db, "verification_codes")
    await db.verification_codes.insert_one(
        {
            "_id": otp_id,
            "email": email,
            "purpose": purpose,
            "code_hash": hash_otp_code(code),
            "attempts": 0,
            "created_at": now,
            "expires_at": expires_at,
        }
    )

    return await send_verification_email(
        to_email=email,
        full_name=full_name,
        code=code,
        purpose=purpose,
    )


async def _validate_otp(
    db: AsyncIOMotorDatabase,
    email: str,
    code: str,
    purpose: str,
) -> None:
    settings = get_settings()
    otp_doc = await db.verification_codes.find_one(
        {"email": email, "purpose": purpose}
    )
    if not otp_doc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Geçerli bir doğrulama kodu bulunamadı. Lütfen yeni kod isteyin.",
        )

    now = utc_now()
    if _ensure_utc(otp_doc["expires_at"]) < now:
        await db.verification_codes.delete_one({"_id": otp_doc["_id"]})
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Doğrulama kodunun süresi dolmuş. Lütfen yeni kod isteyin.",
        )

    if otp_doc.get("attempts", 0) >= settings.OTP_MAX_ATTEMPTS:
        await db.verification_codes.delete_one({"_id": otp_doc["_id"]})
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Çok fazla hatalı deneme yapıldı. Lütfen yeni doğrulama kodu isteyin.",
        )

    if not verify_otp_code(code, otp_doc["code_hash"]):
        new_attempts = otp_doc.get("attempts", 0) + 1
        await db.verification_codes.update_one(
            {"_id": otp_doc["_id"]},
            {"$set": {"attempts": new_attempts}},
        )
        remaining = max(0, settings.OTP_MAX_ATTEMPTS - new_attempts)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Doğrulama kodu hatalı. Kalan deneme hakkı: {remaining}",
        )

    await db.verification_codes.delete_many({"email": email, "purpose": purpose})


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Yeni kullanıcı kaydı (integer ID) ve Brevo ile 6 haneli doğrulama kodu gönderimi",
)
async def register(
    payload: RegisterRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> RegisterResponse:
    username_lower = payload.username.lower()
    email = payload.email.lower()

    existing_username = await db.users.find_one({"username_lower": username_lower})
    if existing_username:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bu kullanıcı adı zaten kullanımda.",
        )

    existing_email = await db.users.find_one({"email": email})
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bu e-posta adresi zaten kayıtlı.",
        )

    now = utc_now()
    user_id = await get_next_sequence(db, "users")
    user_doc = {
        "_id": user_id,
        "username": payload.username,
        "username_lower": username_lower,
        "email": email,
        "full_name": payload.full_name,
        "password_hash": hash_password(payload.password),
        "is_verified": False,
        "created_at": now,
        "updated_at": now,
    }

    try:
        await db.users.insert_one(user_doc)
    except DuplicateKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Kullanıcı adı veya e-posta zaten kayıtlı.",
        ) from exc

    mail_result = await _issue_otp_and_send(
        db=db,
        email=email,
        full_name=payload.full_name,
        purpose="register",
    )

    msg = (
        "Kayıt oluşturuldu. 6 haneli doğrulama kodu e-posta adresinize gönderildi."
        if mail_result["delivered"]
        else "Kayıt oluşturuldu (geliştirme modu: Brevo API anahtarı girilmediği için kod sunucu loguna yazıldı)."
    )

    return RegisterResponse(
        message=msg,
        user_id=user_id,
        username=payload.username,
        email=email,
        email_sent=mail_result["delivered"],
        dev_code=mail_result.get("dev_code"),
    )


@router.post(
    "/verify-email",
    response_model=TokenResponse,
    summary="6 haneli kod ile e-posta doğrulama ve otomatik giriş (JWT)",
)
async def verify_email(
    payload: VerifyEmailRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> TokenResponse:
    user = await db.users.find_one({"email": payload.email})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bu e-posta adresi ile kayıtlı kullanıcı bulunamadı.",
        )

    if user.get("is_verified", False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bu hesap zaten doğrulanmış. Giriş yapabilirsiniz.",
        )

    await _validate_otp(db, payload.email, payload.code, purpose="register")

    now = utc_now()
    await db.users.update_one(
        {"_id": user["_id"]},
        {"$set": {"is_verified": True, "verified_at": now, "updated_at": now}},
    )
    user["is_verified"] = True

    uid = int(user["_id"])
    return TokenResponse(
        access_token=create_access_token(uid, user["username"]),
        refresh_token=create_refresh_token(uid, user["username"]),
        user=_serialize_user(user),
    )


@router.post(
    "/resend-code",
    response_model=ResendCodeResponse,
    summary="6 haneli doğrulama kodunu tekrar gönder",
)
async def resend_code(
    payload: ResendCodeRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ResendCodeResponse:
    user = await db.users.find_one({"email": payload.email})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bu e-posta adresi ile kayıtlı kullanıcı bulunamadı.",
        )

    if payload.purpose == "register" and user.get("is_verified", False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bu hesap zaten doğrulanmış.",
        )

    await _enforce_otp_cooldown(db, payload.email, payload.purpose)

    mail_result = await _issue_otp_and_send(
        db=db,
        email=payload.email,
        full_name=user["full_name"],
        purpose=payload.purpose,
    )

    return ResendCodeResponse(
        message="Yeni 6 haneli doğrulama kodu gönderildi.",
        email_sent=mail_result["delivered"],
        dev_code=mail_result.get("dev_code"),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Kullanıcı adı (veya e-posta) ve şifre ile JWT giriş",
)
async def login(
    payload: LoginRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> TokenResponse:
    identifier = payload.username.strip().lower()
    user = await db.users.find_one(
        {"$or": [{"username_lower": identifier}, {"email": identifier}]}
    )
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kullanıcı adı veya şifre hatalı.",
        )

    if not user.get("is_verified", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="E-posta adresiniz doğrulanmamış. Lütfen 6 haneli kod ile doğrulayın.",
        )

    uid = int(user["_id"])
    return TokenResponse(
        access_token=create_access_token(uid, user["username"]),
        refresh_token=create_refresh_token(uid, user["username"]),
        user=_serialize_user(user),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Refresh token ile yeni access token al",
)
async def refresh_token(
    payload: RefreshTokenRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> TokenResponse:
    token_data = decode_token(payload.refresh_token, expected_type="refresh")
    raw_sub = token_data.get("sub")
    if not raw_sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Geçersiz refresh token.",
        )

    user_id = parse_int_id(raw_sub, label="kullanıcı ID")
    user = await db.users.find_one({"_id": user_id})
    if not user or not user.get("is_verified", False):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kullanıcı geçersiz veya doğrulanmamış.",
        )

    return TokenResponse(
        access_token=create_access_token(user_id, user["username"]),
        refresh_token=create_refresh_token(user_id, user["username"]),
        user=_serialize_user(user),
    )


@router.post(
    "/forgot-password",
    response_model=ResendCodeResponse,
    summary="Şifre sıfırlama için 6 haneli kod gönder",
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ResendCodeResponse:
    user = await db.users.find_one({"email": payload.email})
    if not user:
        return ResendCodeResponse(
            message="Eğer bu e-posta sistemde kayıtlıysa şifre sıfırlama kodu gönderildi.",
            email_sent=False,
        )

    await _enforce_otp_cooldown(db, payload.email, "reset_password")

    mail_result = await _issue_otp_and_send(
        db=db,
        email=payload.email,
        full_name=user["full_name"],
        purpose="reset_password",
    )
    return ResendCodeResponse(
        message="6 haneli şifre sıfırlama kodu gönderildi.",
        email_sent=mail_result["delivered"],
        dev_code=mail_result.get("dev_code"),
    )


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    summary="6 haneli kod ile şifre sıfırlama",
)
async def reset_password(
    payload: ResetPasswordRequest,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    user = await db.users.find_one({"email": payload.email})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kullanıcı bulunamadı.",
        )

    await _validate_otp(db, payload.email, payload.code, purpose="reset_password")

    now = utc_now()
    await db.users.update_one(
        {"_id": user["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.new_password),
                "is_verified": True,
                "updated_at": now,
            }
        },
    )
    return MessageResponse(message="Şifreniz başarıyla güncellendi.")


@router.get(
    "/me",
    response_model=UserProfile,
    summary="Giriş yapmış kullanıcının profil bilgisi",
)
async def get_me(current_user: dict = Depends(get_current_user)) -> UserProfile:
    return _serialize_user(current_user)


@router.patch(
    "/change-password",
    response_model=MessageResponse,
    summary="Giriş yapmış kullanıcının mevcut şifresini doğrulayarak yeni şifre belirlemesi",
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> MessageResponse:
    if not verify_password(payload.current_password, current_user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Mevcut şifreniz hatalı.",
        )

    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Yeni şifre mevcut şifreden farklı olmalıdır.",
        )

    await db.users.update_one(
        {"_id": current_user["_id"]},
        {
            "$set": {
                "password_hash": hash_password(payload.new_password),
                "updated_at": utc_now(),
            }
        },
    )
    return MessageResponse(message="Şifreniz başarıyla güncellendi.")


@router.get(
    "/users",
    response_model=list[UserSummary],
    summary="Doğrulanmış kullanıcıları integer ID değerleriyle listele",
)
async def list_verified_users(
    search: str | None = Query(default=None, description="Kullanıcı adı, ad soyad veya e-posta filtresi"),
    _current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> list[UserSummary]:
    query: dict = {"is_verified": True}
    if search and search.strip():
        escaped = re.escape(search.strip())
        query["$or"] = [
            {"username": {"$regex": escaped, "$options": "i"}},
            {"full_name": {"$regex": escaped, "$options": "i"}},
            {"email": {"$regex": escaped, "$options": "i"}},
        ]

    users = await db.users.find(query).sort("_id", 1).to_list(length=200)
    return [
        UserSummary(
            id=int(u["_id"]),
            username=u["username"],
            full_name=u["full_name"],
            email=u["email"],
        )
        for u in users
    ]
