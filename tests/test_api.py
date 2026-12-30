from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio

from app.core.config import get_settings
from app.core.database import db_manager
from app.main import app
from app.services.brevo_service import BREVO_API_URL, send_verification_email

TEST_DB_NAME = "house_worker_test"


@pytest_asyncio.fixture
async def client():
    settings = get_settings()
    test_settings = settings.model_copy(
        update={"BREVO_API_KEY": "", "APP_ENV": "development"}
    )
    await db_manager.connect(
        mongodb_url=settings.MONGODB_URL,
        db_name=TEST_DB_NAME,
    )
    # Temiz baslangic (counters dahil)
    db = db_manager.get_db()
    for col in ("counters", "users", "verification_codes", "houses", "tasks", "shopping_items"):
        await db[col].delete_many({})
    await db_manager.ensure_indexes()

    transport = httpx.ASGITransport(app=app)
    with patch("app.services.brevo_service.get_settings", return_value=test_settings):
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac

    await db_manager.client.drop_database(TEST_DB_NAME)
    await db_manager.close()


async def _register_and_verify(
    client: httpx.AsyncClient,
    username: str,
    email: str,
    password: str,
    full_name: str,
) -> dict:
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": email,
            "password": password,
            "full_name": full_name,
        },
    )
    assert reg.status_code == 201, reg.text
    reg_data = reg.json()
    assert isinstance(reg_data["user_id"], int) and reg_data["user_id"] >= 1
    assert reg_data["dev_code"] and len(reg_data["dev_code"]) == 6

    ver = await client.post(
        "/api/v1/auth/verify-email",
        json={"email": email, "code": reg_data["dev_code"]},
    )
    assert ver.status_code == 200, ver.text
    data = ver.json()
    assert isinstance(data["user"]["id"], int)
    return data


def _auth_header(token_payload: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_payload['access_token']}"}


@pytest.mark.asyncio
async def test_health_check(client: httpx.AsyncClient):
    res = await client.get("/health")
    assert res.status_code == 200
    assert res.json()["database"] == "connected"


@pytest.mark.asyncio
async def test_auth_unique_username_otp_and_jwt_flow(client: httpx.AsyncClient):
    # 1. Kayit (integer user_id = 1)
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "BabaAhmet",
            "email": "ahmet@example.com",
            "password": "Password123!",
            "full_name": "Ahmet Yilmaz",
        },
    )
    assert reg.status_code == 201
    assert reg.json()["user_id"] == 1
    code = reg.json()["dev_code"]
    assert len(code) == 6

    # 2. Ayni kullanici adi (buyuk/kucuk harf farkli olsa bile) reddedilmeli
    dup = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "babaahmet",
            "email": "baska@example.com",
            "password": "Password123!",
            "full_name": "Baska Kisi",
        },
    )
    assert dup.status_code == 409

    # 3. Dogrulanmadan giris engellenmeli
    early_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "BabaAhmet", "password": "Password123!"},
    )
    assert early_login.status_code == 403

    # 4. Hatali 6 haneli kod reddedilmeli
    wrong_code = "000000" if code != "000000" else "999999"
    bad_ver = await client.post(
        "/api/v1/auth/verify-email",
        json={"email": "ahmet@example.com", "code": wrong_code},
    )
    assert bad_ver.status_code == 400

    # 5. Dogru kod ile dogrulama + otomatik JWT token donusu
    ok_ver = await client.post(
        "/api/v1/auth/verify-email",
        json={"email": "ahmet@example.com", "code": code},
    )
    assert ok_ver.status_code == 200
    tokens = ok_ver.json()
    assert tokens["user"]["id"] == 1
    assert tokens["user"]["username"] == "BabaAhmet"
    assert tokens["user"]["is_verified"] is True

    # 6. /auth/me, /auth/users ve refresh token
    me = await client.get("/api/v1/auth/me", headers=_auth_header(tokens))
    assert me.status_code == 200
    assert me.json()["id"] == 1

    users_list = await client.get("/api/v1/auth/users", headers=_auth_header(tokens))
    assert users_list.status_code == 200
    assert users_list.json()[0]["id"] == 1

    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"]

    # 7. Sifre sifirlama (6 haneli kod + spam cooldown testi)
    fp = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "ahmet@example.com"},
    )
    assert fp.status_code == 200
    reset_code = fp.json()["dev_code"]

    fp_spam = await client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "ahmet@example.com"},
    )
    assert fp_spam.status_code == 429

    rp = await client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": "ahmet@example.com",
            "code": reset_code,
            "new_password": "YeniSifre456!",
        },
    )
    assert rp.status_code == 200

    new_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "BabaAhmet", "password": "YeniSifre456!"},
    )
    assert new_login.status_code == 200

    # 8. Oturum acikken sifre guncelleme (Profil sayfasi)
    bad_cp = await client.patch(
        "/api/v1/auth/change-password",
        headers=_auth_header(new_login.json()),
        json={"current_password": "YanlisSifre", "new_password": "SonSifre789!"},
    )
    assert bad_cp.status_code == 400

    ok_cp = await client.patch(
        "/api/v1/auth/change-password",
        headers=_auth_header(new_login.json()),
        json={"current_password": "YeniSifre456!", "new_password": "SonSifre789!"},
    )
    assert ok_cp.status_code == 200

    final_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "BabaAhmet", "password": "SonSifre789!"},
    )
    assert final_login.status_code == 200


@pytest.mark.asyncio
async def test_house_admin_tasks_and_shopping_full_flow_with_int_ids(client: httpx.AsyncClient):
    # Aile uyelerini olustur ve dogrula (ID: 1, 2, 3, 4)
    baba = await _register_and_verify(client, "ali", "baba@ev.com", "Pass1234", "Ali Yilmaz")
    anne = await _register_and_verify(client, "ayse", "anne@ev.com", "Pass1234", "Ayse Yilmaz")
    kardes = await _register_and_verify(client, "can", "can@ev.com", "Pass1234", "Can Yilmaz")
    yabanci = await _register_and_verify(client, "yabanci", "x@ev.com", "Pass1234", "Yabanci Kisi")

    assert [baba["user"]["id"], anne["user"]["id"], kardes["user"]["id"], yabanci["user"]["id"]] == [1, 2, 3, 4]

    # 1. Yeni ev olustur (house_id = 1)
    house_res = await client.post(
        "/api/v1/houses",
        headers=_auth_header(baba),
        json={"name": "Yilmaz Ailesi", "description": "Ana ev"},
    )
    assert house_res.status_code == 201
    house = house_res.json()
    house_id = house["id"]
    assert house_id == 1
    assert house["admin_id"] == 1
    assert house["my_role"] == "admin"
    assert house["member_count"] == 1

    # 1b. Ev ismini guncelleme (Profil sayfasindan yonetici)
    renamed = await client.patch(
        f"/api/v1/houses/{house_id}",
        headers=_auth_header(baba),
        json={"name": "Ana Ev", "description": "Guncel aciklama"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Ana Ev"

    # 2. Yonetici sadece integer user_id ile uye ekler (name/username degil!)
    add_anne = await client.post(
        f"/api/v1/houses/{house_id}/members",
        headers=_auth_header(baba),
        json={"user_id": anne["user"]["id"]},
    )
    assert add_anne.status_code == 201
    assert add_anne.json()["member_count"] == 2

    add_kardes = await client.post(
        f"/api/v1/houses/{house_id}/members",
        headers=_auth_header(baba),
        json={"user_id": kardes["user"]["id"]},
    )
    assert add_kardes.status_code == 201
    members = add_kardes.json()["members"]
    assert len([m for m in members if m["role"] == "admin"]) == 1

    # String isim gonderilirse 422 validation hatasi donmeli
    bad_member = await client.post(
        f"/api/v1/houses/{house_id}/members",
        headers=_auth_header(baba),
        json={"user_id": "yabanci"},
    )
    assert bad_member.status_code == 422

    # 3. Yonetici olmayan uye baska birini eve ekleyemez
    forbidden_add = await client.post(
        f"/api/v1/houses/{house_id}/members",
        headers=_auth_header(anne),
        json={"user_id": yabanci["user"]["id"]},
    )
    assert forbidden_add.status_code == 403

    # 4. Ev uyesi olmayan yabanci eve erisemez
    forbidden_get = await client.get(
        f"/api/v1/houses/{house_id}",
        headers=_auth_header(yabanci),
    )
    assert forbidden_get.status_code == 403

    # 5. Gorev atama tamamen integer assigned_to_id ile yapilir
    t1 = await client.post(
        f"/api/v1/houses/{house_id}/tasks",
        headers=_auth_header(anne),
        json={
            "title": "Copu cikar",
            "description": "Aksam 8'den once",
            "assigned_to_id": kardes["user"]["id"],
            "priority": "high",
        },
    )
    assert t1.status_code == 201, t1.text
    task1 = t1.json()
    assert task1["id"] == 1
    assert task1["created_by"]["id"] == anne["user"]["id"]
    assert task1["assigned_to"]["id"] == kardes["user"]["id"]
    assert task1["assigned_to"]["role"] == "member"

    # 5b. Atanmadan (genel) gorev acilabilmeli
    t_unassigned = await client.post(
        f"/api/v1/houses/{house_id}/tasks",
        headers=_auth_header(baba),
        json={"title": "Balkonu yika", "priority": "low"},
    )
    assert t_unassigned.status_code == 201
    assert t_unassigned.json()["created_by"]["id"] == baba["user"]["id"]
    assert t_unassigned.json()["assigned_to"] is None

    # assigned_to_id filtresi ile listeleme
    filtered = await client.get(
        f"/api/v1/houses/{house_id}/tasks?assigned_to_id={kardes['user']['id']}",
        headers=_auth_header(baba),
    )
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["id"] == 1

    # Gorevi tamamla (PATCH /tasks/{task_id})
    done = await client.patch(
        f"/api/v1/houses/{house_id}/tasks/{task1['id']}",
        headers=_auth_header(kardes),
        json={"status": "completed"},
    )
    assert done.status_code == 200
    assert done.json()["status"] == "completed"
    assert done.json()["completed_at"] is not None

    # 6. Alisveris listesi tamamen integer assigned_to_id ve item_id ile
    s1 = await client.post(
        f"/api/v1/houses/{house_id}/shopping",
        headers=_auth_header(anne),
        json={
            "name": "Sut",
            "quantity": "2 litre",
            "category": "Market",
            "note": "Yarim yagli",
            "assigned_to_id": baba["user"]["id"],
        },
    )
    assert s1.status_code == 201
    item1 = s1.json()
    assert item1["id"] == 1
    assert item1["assigned_to"]["id"] == baba["user"]["id"]

    s2 = await client.post(
        f"/api/v1/houses/{house_id}/shopping",
        headers=_auth_header(kardes),
        json={"name": "Ekmek", "quantity": "3 adet", "category": "Firin"},
    )
    assert s2.status_code == 201
    assert s2.json()["id"] == 2

    tog = await client.patch(
        f"/api/v1/houses/{house_id}/shopping/{item1['id']}/toggle",
        headers=_auth_header(baba),
    )
    assert tog.status_code == 200
    assert tog.json()["is_purchased"] is True
    assert tog.json()["purchased_by"]["id"] == baba["user"]["id"]

    cleared = await client.delete(
        f"/api/v1/houses/{house_id}/shopping/purchased",
        headers=_auth_header(anne),
    )
    assert cleared.status_code == 200
    remaining = await client.get(
        f"/api/v1/houses/{house_id}/shopping",
        headers=_auth_header(anne),
    )
    assert len(remaining.json()) == 1
    assert remaining.json()[0]["id"] == 2

    # 7. Uye ayrildiginda/cikarildiginda acik gorevleri bosa cikar, tamamlanan korunur
    t_open = await client.post(
        f"/api/v1/houses/{house_id}/tasks",
        headers=_auth_header(baba),
        json={"title": "Camasirlari as", "assigned_to_id": kardes["user"]["id"]},
    )
    assert t_open.status_code == 201
    open_task_id = t_open.json()["id"]

    rem = await client.delete(
        f"/api/v1/houses/{house_id}/members/{kardes['user']['id']}",
        headers=_auth_header(baba),
    )
    assert rem.status_code == 200
    all_tasks_after = await client.get(
        f"/api/v1/houses/{house_id}/tasks",
        headers=_auth_header(baba),
    )
    by_id = {t["id"]: t for t in all_tasks_after.json()}
    assert by_id[open_task_id]["assigned_to"] is None
    assert by_id[task1["id"]]["assigned_to"]["id"] == kardes["user"]["id"]

    # 8. Yoneticilik devri integer ID ile
    transfer = await client.post(
        f"/api/v1/houses/{house_id}/transfer-admin",
        headers=_auth_header(baba),
        json={"new_admin_user_id": anne["user"]["id"]},
    )
    assert transfer.status_code == 200
    transferred = transfer.json()
    assert transferred["admin_id"] == anne["user"]["id"]
    assert len([m for m in transferred["members"] if m["role"] == "admin"]) == 1


@pytest.mark.asyncio
async def test_brevo_http_request_format():
    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.content = b'{"messageId": "<abc@brevo>"}'
    mock_response.json.return_value = {"messageId": "<abc@brevo>"}

    mock_post = AsyncMock(return_value=mock_response)
    mock_client = AsyncMock()
    mock_client.post = mock_post
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    fake_settings = get_settings().model_copy(
        update={
            "BREVO_API_KEY": "xkeysib-real-test-key",
            "BREVO_SENDER_EMAIL": "noreply@veyltech.com",
            "BREVO_SENDER_NAME": "House Worker",
        }
    )

    with (
        patch("app.services.brevo_service.get_settings", return_value=fake_settings),
        patch("app.services.brevo_service.httpx.AsyncClient", return_value=mock_client),
    ):
        result = await send_verification_email(
            to_email="test@example.com",
            full_name="Test Kullanici",
            code="654321",
            purpose="register",
        )

    assert result["delivered"] is True
    assert result["mode"] == "brevo"
    assert result["message_id"] == "<abc@brevo>"
    mock_post.assert_awaited_once()
    call_args = mock_post.call_args
    assert call_args.args[0] == BREVO_API_URL
    assert call_args.kwargs["headers"]["api-key"] == "xkeysib-real-test-key"
    assert "654321" in call_args.kwargs["json"]["htmlContent"]
