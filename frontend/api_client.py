import json
import os
from pathlib import Path
from typing import Any

import httpx

SESSION_FILE = Path(__file__).resolve().parent / ".session.json"


class ApiError(Exception):
    def __init__(self, message: str, status_code: int = 0) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ApiClient:
    def __init__(self, base_url: str | None = None) -> None:
        env_url = os.getenv("HOUSE_WORKER_API_URL", "http://localhost:8000")
        self.base_url = (base_url or env_url).rstrip("/")
        self.api_prefix = "/api/v1"
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.current_user: dict[str, Any] | None = None
        self._load_session()

    def _load_session(self) -> None:
        if not SESSION_FILE.exists():
            return
        try:
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            self.access_token = data.get("access_token")
            self.refresh_token = data.get("refresh_token")
            self.current_user = data.get("user")
        except (OSError, json.JSONDecodeError):
            self.clear_session()

    def _save_session(self) -> None:
        payload = {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "user": self.current_user,
        }
        try:
            SESSION_FILE.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def clear_session(self) -> None:
        self.access_token = None
        self.refresh_token = None
        self.current_user = None
        if SESSION_FILE.exists():
            try:
                SESSION_FILE.unlink()
            except OSError:
                pass

    def _headers(self, auth: bool = True) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if auth and self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        return headers

    def _extract_error(self, response: httpx.Response) -> str:
        try:
            data = response.json()
            detail = data.get("detail")
            if isinstance(detail, str):
                return detail
            if isinstance(detail, list) and detail:
                first = detail[0]
                if isinstance(first, dict) and "msg" in first:
                    return str(first["msg"])
        except ValueError:
            pass
        return f"Sunucu hatası ({response.status_code})"

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        retry_refresh: bool = True,
    ) -> Any:
        url = f"{self.base_url}{self.api_prefix}{path}"
        try:
            with httpx.Client(timeout=15.0) as client:
                response = client.request(
                    method=method,
                    url=url,
                    json=json_body,
                    params=params,
                    headers=self._headers(auth=auth),
                )
        except httpx.HTTPError as exc:
            raise ApiError(
                f"Sunucuya bağlanılamadı ({self.base_url}). Backend çalışıyor mu?",
                status_code=0,
            ) from exc

        if response.status_code == 401 and auth and retry_refresh and self.refresh_token:
            if self._try_refresh():
                return self._request(
                    method,
                    path,
                    json_body=json_body,
                    params=params,
                    auth=auth,
                    retry_refresh=False,
                )

        if response.status_code >= 400:
            raise ApiError(self._extract_error(response), status_code=response.status_code)

        if not response.content:
            return None
        return response.json()

    def _try_refresh(self) -> bool:
        try:
            data = self._request(
                "POST",
                "/auth/refresh",
                json_body={"refresh_token": self.refresh_token},
                auth=False,
                retry_refresh=False,
            )
            self._apply_token_response(data)
            return True
        except ApiError:
            self.clear_session()
            return False

    def _apply_token_response(self, data: dict[str, Any]) -> dict[str, Any]:
        self.access_token = data["access_token"]
        self.refresh_token = data["refresh_token"]
        self.current_user = data["user"]
        self._save_session()
        return data

    # --- Auth ---
    def register(self, full_name: str, username: str, email: str, password: str) -> dict:
        return self._request(
            "POST",
            "/auth/register",
            json_body={
                "full_name": full_name,
                "username": username,
                "email": email,
                "password": password,
            },
            auth=False,
        )

    def verify_email(self, email: str, code: str) -> dict:
        data = self._request(
            "POST",
            "/auth/verify-email",
            json_body={"email": email, "code": code},
            auth=False,
        )
        return self._apply_token_response(data)

    def resend_code(self, email: str, purpose: str = "register") -> dict:
        return self._request(
            "POST",
            "/auth/resend-code",
            json_body={"email": email, "purpose": purpose},
            auth=False,
        )

    def login(self, username: str, password: str) -> dict:
        data = self._request(
            "POST",
            "/auth/login",
            json_body={"username": username, "password": password},
            auth=False,
        )
        return self._apply_token_response(data)

    def forgot_password(self, email: str) -> dict:
        return self._request(
            "POST",
            "/auth/forgot-password",
            json_body={"email": email},
            auth=False,
        )

    def reset_password(self, email: str, code: str, new_password: str) -> dict:
        return self._request(
            "POST",
            "/auth/reset-password",
            json_body={"email": email, "code": code, "new_password": new_password},
            auth=False,
        )

    def get_me(self) -> dict:
        user = self._request("GET", "/auth/me", auth=True)
        self.current_user = user
        self._save_session()
        return user

    def change_password(self, current_password: str, new_password: str) -> dict:
        return self._request(
            "PATCH",
            "/auth/change-password",
            json_body={
                "current_password": current_password,
                "new_password": new_password,
            },
        )

    def list_users(self, search: str | None = None) -> list[dict]:
        params = {"search": search} if search else None
        return self._request("GET", "/auth/users", params=params)

    # --- Houses ---
    def list_houses(self) -> list[dict]:
        return self._request("GET", "/houses")

    def create_house(self, name: str, description: str | None) -> dict:
        return self._request(
            "POST",
            "/houses",
            json_body={
                "name": name,
                "description": description or None,
            },
        )

    def update_house(self, house_id: int, name: str, description: str | None) -> dict:
        return self._request(
            "PATCH",
            f"/houses/{house_id}",
            json_body={
                "name": name,
                "description": description or None,
            },
        )

    def delete_house(self, house_id: int) -> dict:
        return self._request("DELETE", f"/houses/{house_id}")

    def leave_house(self, house_id: int) -> dict:
        return self._request("POST", f"/houses/{house_id}/leave")

    def add_member(self, house_id: int, user_id: int) -> dict:
        return self._request(
            "POST",
            f"/houses/{house_id}/members",
            json_body={"user_id": int(user_id)},
        )

    def remove_member(self, house_id: int, member_user_id: int) -> dict:
        return self._request("DELETE", f"/houses/{house_id}/members/{member_user_id}")

    def transfer_admin(self, house_id: int, new_admin_user_id: int) -> dict:
        return self._request(
            "POST",
            f"/houses/{house_id}/transfer-admin",
            json_body={"new_admin_user_id": int(new_admin_user_id)},
        )

    # --- Tasks ---
    def list_tasks(
        self,
        house_id: int,
        *,
        status_filter: str | None = None,
        only_mine: bool = False,
    ) -> list[dict]:
        params: dict[str, Any] = {}
        if status_filter:
            params["status"] = status_filter
        if only_mine:
            params["only_mine"] = "true"
        return self._request("GET", f"/houses/{house_id}/tasks", params=params)

    def create_task(
        self,
        house_id: int,
        *,
        title: str,
        description: str | None,
        assigned_to_id: int | None,
        priority: str,
        due_date: str | None = None,
    ) -> dict:
        body: dict[str, Any] = {
            "title": title,
            "description": description or None,
            "assigned_to_id": int(assigned_to_id) if assigned_to_id is not None else None,
            "priority": priority,
        }
        if due_date:
            body["due_date"] = due_date
        return self._request("POST", f"/houses/{house_id}/tasks", json_body=body)

    def update_task(
        self,
        house_id: int,
        task_id: int,
        *,
        title: str,
        description: str | None,
        assigned_to_id: int | None,
        priority: str,
        due_date: str | None = None,
    ) -> dict:
        return self._request(
            "PATCH",
            f"/houses/{house_id}/tasks/{task_id}",
            json_body={
                "title": title,
                "description": description or None,
                "assigned_to_id": int(assigned_to_id) if assigned_to_id is not None else None,
                "priority": priority,
                "due_date": due_date,
            },
        )

    def update_task_status(self, house_id: int, task_id: int, new_status: str) -> dict:
        return self._request(
            "PATCH",
            f"/houses/{house_id}/tasks/{task_id}",
            json_body={"status": new_status},
        )

    def delete_task(self, house_id: int, task_id: int) -> dict:
        return self._request("DELETE", f"/houses/{house_id}/tasks/{task_id}")

    # --- Shopping ---
    def list_shopping(
        self,
        house_id: int,
        *,
        hide_purchased: bool = False,
        category: str | None = None,
    ) -> list[dict]:
        params: dict[str, Any] = {}
        if hide_purchased:
            params["is_purchased"] = "false"
        if category:
            params["category"] = category
        return self._request("GET", f"/houses/{house_id}/shopping", params=params)

    def add_shopping_item(
        self,
        house_id: int,
        *,
        name: str,
        quantity: str,
        category: str,
        note: str | None,
        assigned_to_id: int | None,
    ) -> dict:
        return self._request(
            "POST",
            f"/houses/{house_id}/shopping",
            json_body={
                "name": name,
                "quantity": quantity or "1",
                "category": category or "Genel",
                "note": note or None,
                "assigned_to_id": int(assigned_to_id) if assigned_to_id is not None else None,
            },
        )

    def toggle_shopping_item(self, house_id: int, item_id: int) -> dict:
        return self._request("PATCH", f"/houses/{house_id}/shopping/{item_id}/toggle")

    def delete_shopping_item(self, house_id: int, item_id: int) -> dict:
        return self._request("DELETE", f"/houses/{house_id}/shopping/{item_id}")

    def clear_purchased_items(self, house_id: int) -> dict:
        return self._request("DELETE", f"/houses/{house_id}/shopping/purchased")
