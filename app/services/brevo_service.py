import logging
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.core.config import get_settings

logger = logging.getLogger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"


def _build_email_content(code: str, full_name: str, purpose: str) -> tuple[str, str]:
    settings = get_settings()
    if purpose == "reset_password":
        subject = f"{settings.APP_NAME} - Şifre Sıfırlama Kodunuz: {code}"
        headline = "Şifre Sıfırlama Doğrulama Kodu"
        intro = "Şifrenizi sıfırlamak için aşağıdaki 6 haneli doğrulama kodunu kullanın:"
    else:
        subject = f"{settings.APP_NAME} - E-posta Doğrulama Kodunuz: {code}"
        headline = "Hesap Doğrulama Kodu"
        intro = "House Worker hesabınızı doğrulamak için aşağıdaki 6 haneli kodu uygulamaya girin:"

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 520px; margin: 0 auto; padding: 24px; border: 1px solid #e5e7eb; border-radius: 12px;">
        <h2 style="color: #111827; margin-top: 0;">{headline}</h2>
        <p style="color: #374151;">Merhaba <strong>{full_name}</strong>,</p>
        <p style="color: #374151;">{intro}</p>
        <div style="margin: 24px 0; padding: 16px; background: #f3f4f6; border-radius: 8px; text-align: center;">
            <span style="font-size: 32px; font-weight: bold; letter-spacing: 8px; color: #1d4ed8;">{code}</span>
        </div>
        <p style="color: #6b7280; font-size: 13px;">
            Bu kod {settings.OTP_EXPIRE_MINUTES} dakika boyunca geçerlidir. Bu işlemi siz yapmadıysanız bu e-postayı dikkate almayın.
        </p>
    </div>
    """
    return subject, html


async def send_verification_email(
    to_email: str,
    full_name: str,
    code: str,
    purpose: str = "register",
) -> dict[str, Any]:
    """
    Brevo Transactional Email API ile 6 haneli dogrulama kodu gonderir.
    BREVO_API_KEY tanimli degilse development ortaminda kodu loglayarak test etmeye izin verir.
    """
    settings = get_settings()
    subject, html_content = _build_email_content(code, full_name, purpose)

    if not settings.BREVO_API_KEY or settings.BREVO_API_KEY.startswith("xkeysib-your"):
        logger.warning(
            "[DEV MODE - BREVO_API_KEY yok] %s adresine gonderilecek %s kodu: %s",
            to_email,
            purpose,
            code,
        )
        result: dict[str, Any] = {
            "delivered": False,
            "mode": "dev_fallback",
        }
        if settings.APP_ENV == "development":
            result["dev_code"] = code
        return result

    payload = {
        "sender": {
            "name": settings.BREVO_SENDER_NAME,
            "email": settings.BREVO_SENDER_EMAIL,
        },
        "to": [{"email": to_email, "name": full_name}],
        "subject": subject,
        "htmlContent": html_content,
    }
    headers = {
        "accept": "application/json",
        "content-type": "application/json",
        "api-key": settings.BREVO_API_KEY,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(BREVO_API_URL, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.exception("Brevo API baglanti hatasi")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Doğrulama e-postası gönderilirken servis hatası oluştu.",
        ) from exc

    if response.status_code >= 400:
        logger.error("Brevo API hatasi (%s): %s", response.status_code, response.text)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Brevo üzerinden e-posta gönderilemedi. API anahtarı ve gönderici adresini kontrol edin.",
        )

    data = response.json() if response.content else {}
    return {
        "delivered": True,
        "mode": "brevo",
        "message_id": data.get("messageId"),
    }
