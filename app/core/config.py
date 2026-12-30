from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "House Worker API"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # MongoDB
    MONGO_ROOT_USER: str = "veyltech"
    MONGO_ROOT_PASSWORD: str = "Vt135246"
    MONGO_DB_NAME: str = "house_worker"
    MONGODB_URL: str = (
        "mongodb://veyltech:Vt135246@localhost:27017/house_worker?authSource=admin"
    )

    # JWT
    JWT_SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 saat (PyQt5 masaustu istemcisi icin uygun)
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # Brevo & OTP
    BREVO_API_KEY: str = ""
    BREVO_SENDER_EMAIL: str = "noreply@veyltech.com"
    BREVO_SENDER_NAME: str = "House Worker"
    OTP_EXPIRE_MINUTES: int = 10
    OTP_RESEND_COOLDOWN_SECONDS: int = 60
    OTP_MAX_ATTEMPTS: int = 5


@lru_cache
def get_settings() -> Settings:
    return Settings()
