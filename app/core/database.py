import logging
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, ReturnDocument

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    client: AsyncIOMotorClient | None = None
    db: AsyncIOMotorDatabase | None = None

    async def connect(self, mongodb_url: str | None = None, db_name: str | None = None) -> None:
        settings = get_settings()
        url = mongodb_url or settings.MONGODB_URL
        target_db = db_name or settings.MONGO_DB_NAME

        self.client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=5000)
        self.db = self.client[target_db]

        # Baglantiyi dogrula
        await self.client.admin.command("ping")
        await self.ensure_indexes()
        logger.info("MongoDB baglantisi basarili: %s", target_db)

    async def close(self) -> None:
        if self.client is not None:
            self.client.close()
            self.client = None
            self.db = None
            logger.info("MongoDB baglantisi kapatildi.")

    def get_db(self) -> AsyncIOMotorDatabase:
        if self.db is None:
            raise RuntimeError("Veritabani baglantisi henuz kurulmadi.")
        return self.db

    async def ensure_indexes(self) -> None:
        db = self.get_db()

        # Users: username (buyuk/kucuk harf duyarsiz) ve email benzersiz
        await db.users.create_index("username_lower", unique=True, name="uniq_username_lower")
        await db.users.create_index("email", unique=True, name="uniq_email")

        # Verification codes (6 haneli Brevo OTP): suresi dolunca otomatik silinir
        await db.verification_codes.create_index(
            [("email", ASCENDING), ("purpose", ASCENDING)],
            name="idx_otp_email_purpose",
        )
        await db.verification_codes.create_index(
            "expires_at",
            expireAfterSeconds=0,
            name="ttl_otp_expires_at",
        )

        # Houses
        await db.houses.create_index("admin_id", name="idx_house_admin")
        await db.houses.create_index("members.user_id", name="idx_house_members")

        # Tasks
        await db.tasks.create_index(
            [("house_id", ASCENDING), ("status", ASCENDING)],
            name="idx_tasks_house_status",
        )
        await db.tasks.create_index(
            [("house_id", ASCENDING), ("assigned_to", ASCENDING)],
            name="idx_tasks_house_assignee",
        )
        await db.tasks.create_index(
            [("house_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_tasks_house_created",
        )

        # Shopping items
        await db.shopping_items.create_index(
            [("house_id", ASCENDING), ("is_purchased", ASCENDING)],
            name="idx_shopping_house_purchased",
        )
        await db.shopping_items.create_index(
            [("house_id", ASCENDING), ("created_at", DESCENDING)],
            name="idx_shopping_house_created",
        )


db_manager = DatabaseManager()


def get_database() -> AsyncIOMotorDatabase:
    return db_manager.get_db()


async def get_next_sequence(db: AsyncIOMotorDatabase, name: str) -> int:
    """MongoDB counters koleksiyonu ile atomik otomatik artan integer ID uretir."""
    counter = await db.counters.find_one_and_update(
        {"_id": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(counter["seq"])
