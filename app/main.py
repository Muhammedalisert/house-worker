from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.core.database import db_manager
from app.routers import auth, houses, shopping, tasks

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

settings = get_settings()

OPENAPI_TAGS = [
    {
        "name": "Kimlik Doğrulama (Auth)",
        "description": "Benzersiz kullanıcı adı ile kayıt, Brevo 6 haneli OTP doğrulama, JWT giriş/yenileme, şifre değiştirme ve sıfırlama.",
    },
    {
        "name": "Ev Yönetimi (Houses)",
        "description": "Yeni ev oluşturma, tek yönetici kuralı, üye ekleme/çıkarma, ev ismi güncelleme ve yöneticilik devri.",
    },
    {
        "name": "Görevler (Tasks)",
        "description": "Ev üyelerinin birbirine öncelikli ve son tarihli iş ataması, düzenleme, durum ve filtreleme işlemleri.",
    },
    {
        "name": "Alışveriş Listesi (Shopping List)",
        "description": "Evin ortak alışveriş listesi, kategori filtreleme, tek tıkla alındı işaretleme ve alınanları temizleme.",
    },
    {
        "name": "Sistem",
        "description": "API ve MongoDB bağlantı sağlık kontrolü.",
    },
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db_manager.connect()
    try:
        yield
    finally:
        await db_manager.close()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description=(
        "Ev ici gorev atama ve ortak alisveris listesi yonetimi icin "
        "FastAPI + MongoDB + JWT + Brevo 6 haneli dogrulama backend servisi. "
        "PyQt5 masaustu istemcisi ile tam uyumludur."
    ),
    openapi_tags=OPENAPI_TAGS,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    swagger_ui_parameters={
        "persistAuthorization": True,
        "docExpansion": "list",
        "filter": True,
    },
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(houses.router, prefix=settings.API_V1_PREFIX)
app.include_router(tasks.router, prefix=settings.API_V1_PREFIX)
app.include_router(shopping.router, prefix=settings.API_V1_PREFIX)


@app.get("/health", tags=["Sistem"])
async def health_check() -> dict:
    db = db_manager.get_db()
    await db.command("ping")
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "database": "connected",
    }
