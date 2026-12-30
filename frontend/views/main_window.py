from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt5 import uic
from PyQt5.QtCore import QDateTime, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QDialog,
    QHeaderView,
    QMainWindow,
    QMessageBox,
    QTableWidgetItem,
)

from frontend.api_client import ApiClient
from frontend.worker import ApiWorker

UI_DIR = Path(__file__).resolve().parent.parent / "ui"

STATUS_LABELS = {
    "pending": "Bekliyor",
    "in_progress": "Devam Ediyor",
    "completed": "Tamamlandı",
    "cancelled": "İptal",
}

STATUS_FILTER_VALUES = [None, "pending", "in_progress", "completed", "cancelled"]

PRIORITY_LABELS = {
    "low": "Düşük",
    "medium": "Orta",
    "high": "Yüksek",
    "urgent": "Acil",
}

PRIORITY_VALUES = ["low", "medium", "high", "urgent"]

ROLE_LABELS = {
    "admin": "Yönetici",
    "member": "Üye",
}


def _format_dt(iso_str: str | None) -> str:
    if not iso_str:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return iso_str


class CreateHouseDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        uic.loadUi(str(UI_DIR / "create_house_dialog.ui"), self)
        self.btnSaveHouse.clicked.connect(self._on_save)
        self.btnCancelHouse.clicked.connect(self.reject)

    def _on_save(self) -> None:
        if len(self.txtHouseName.text().strip()) < 2:
            QMessageBox.warning(self, "Eksik Bilgi", "Ev adı en az 2 karakter olmalıdır.")
            return
        self.accept()

    def get_data(self) -> tuple[str, str | None]:
        return (
            self.txtHouseName.text().strip(),
            self.txtHouseDesc.text().strip() or None,
        )


class CreateTaskDialog(QDialog):
    def __init__(
        self,
        members: list[dict[str, Any]],
        creator_user: dict[str, Any],
        parent=None,
        existing_task: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(parent)
        uic.loadUi(str(UI_DIR / "create_task_dialog.ui"), self)

        display_creator = (
            existing_task["created_by"] if existing_task else creator_user
        )
        self.lblTaskCreatorInfo.setText(
            f"İşi Açan: #{display_creator['id']} {display_creator['full_name']} (@{display_creator['username']})"
        )

        self.cmbTaskPriority.setCurrentIndex(1)  # Orta
        self.dtTaskDueDate.setDateTime(QDateTime.currentDateTime().addDays(1))
        self.chkUseDueDate.toggled.connect(self.dtTaskDueDate.setEnabled)

        self.cmbTaskAssignee.addItem("Atanmadı (Genel)", None)
        for member in members:
            role_label = ROLE_LABELS.get(member.get("role", "member"), "Üye")
            uid = int(member["user_id"])
            label = f"#{uid} - {member['full_name']} ({role_label})"
            self.cmbTaskAssignee.addItem(label, uid)

        if existing_task:
            self.setWindowTitle(f"Görevi Düzenle (#{existing_task['id']})")
            self.txtTaskTitle.setText(existing_task.get("title", ""))
            self.txtTaskDesc.setPlainText(existing_task.get("description") or "")
            prio = existing_task.get("priority", "medium")
            if prio in PRIORITY_VALUES:
                self.cmbTaskPriority.setCurrentIndex(PRIORITY_VALUES.index(prio))
            assignee = existing_task.get("assigned_to")
            if assignee:
                idx = self.cmbTaskAssignee.findData(int(assignee["id"]))
                if idx >= 0:
                    self.cmbTaskAssignee.setCurrentIndex(idx)
            due_iso = existing_task.get("due_date")
            if due_iso:
                try:
                    dt = datetime.fromisoformat(due_iso.replace("Z", "+00:00"))
                    self.chkUseDueDate.setChecked(True)
                    self.dtTaskDueDate.setDateTime(QDateTime(dt.year, dt.month, dt.day, dt.hour, dt.minute))
                except ValueError:
                    pass

        self.btnSaveTask.clicked.connect(self._on_save)
        self.btnCancelTask.clicked.connect(self.reject)

    def _on_save(self) -> None:
        if len(self.txtTaskTitle.text().strip()) < 2:
            QMessageBox.warning(self, "Eksik Bilgi", "Görev başlığı en az 2 karakter olmalıdır.")
            return
        self.accept()

    def get_data(self) -> dict[str, Any]:
        due_date = None
        if self.chkUseDueDate.isChecked():
            due_date = self.dtTaskDueDate.dateTime().toPyDateTime().isoformat()
        assignee_data = self.cmbTaskAssignee.currentData()
        return {
            "title": self.txtTaskTitle.text().strip(),
            "description": self.txtTaskDesc.toPlainText().strip() or None,
            "assigned_to_id": int(assignee_data) if assignee_data is not None else None,
            "priority": PRIORITY_VALUES[self.cmbTaskPriority.currentIndex()],
            "due_date": due_date,
        }


class MainWindow(QMainWindow):
    logged_out = pyqtSignal()

    def __init__(self, api: ApiClient, user: dict[str, Any]) -> None:
        super().__init__()
        uic.loadUi(str(UI_DIR / "main_window.ui"), self)
        self.api = api
        self.user = user
        self._workers: list[ApiWorker] = []

        self.houses: list[dict[str, Any]] = []
        self.all_users: list[dict[str, Any]] = []
        self.current_house: dict[str, Any] | None = None
        self.tasks: list[dict[str, Any]] = []
        self.shopping_items: list[dict[str, Any]] = []

        self._populate_profile_info()
        self._configure_tables()
        self._connect_signals()
        self.refresh_houses()
        self.refresh_users()

    def _populate_profile_info(self) -> None:
        u = self.user
        self.lblCurrentUser.setText(f"#{u['id']} {u['full_name']}")
        self.lblProfileUserId.setText(f"ID: {u['id']}")
        self.lblProfileFullName.setText(f"Ad Soyad: {u['full_name']}")
        self.lblProfileUsername.setText(f"Kullanıcı Adı: @{u['username']}")
        self.lblProfileEmail.setText(f"E-posta: {u['email']}")

    def _configure_tables(self) -> None:
        for table in (self.tblTasks, self.tblShopping, self.tblMembers):
            header = table.horizontalHeader()
            header.setSectionResizeMode(QHeaderView.Stretch)
            header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
            table.verticalHeader().setVisible(False)

    def _connect_signals(self) -> None:
        # Top bar
        self.cmbHouses.currentIndexChanged.connect(self._on_house_changed)
        self.btnCreateHouse.clicked.connect(self._on_create_house)
        self.btnRefreshAll.clicked.connect(self._on_refresh_all)
        self.btnLogout.clicked.connect(lambda: self._on_logout(ask_confirm=True))

        # Tasks
        self.cmbTaskStatusFilter.currentIndexChanged.connect(self.refresh_tasks)
        self.chkOnlyMine.toggled.connect(self.refresh_tasks)
        self.btnNewTask.clicked.connect(self._on_create_task)
        self.btnTaskEdit.clicked.connect(self._on_edit_task)
        self.tblTasks.cellDoubleClicked.connect(lambda _r, _c: self._on_edit_task())
        self.btnTaskInProgress.clicked.connect(lambda: self._on_change_task_status("in_progress"))
        self.btnTaskComplete.clicked.connect(lambda: self._on_change_task_status("completed"))
        self.btnTaskDelete.clicked.connect(self._on_delete_task)

        # Shopping
        self.btnShopAdd.clicked.connect(self._on_add_shopping_item)
        self.txtShopName.returnPressed.connect(self._on_add_shopping_item)
        self.cmbShopCategoryFilter.currentIndexChanged.connect(self.refresh_shopping)
        self.chkHidePurchased.toggled.connect(self.refresh_shopping)
        self.btnShopToggle.clicked.connect(self._on_toggle_shopping_item)
        self.tblShopping.cellDoubleClicked.connect(lambda _r, _c: self._on_toggle_shopping_item())
        self.btnShopDelete.clicked.connect(self._on_delete_shopping_item)
        self.btnShopClearPurchased.clicked.connect(self._on_clear_purchased)

        # House & Members
        self.btnRemoveMember.clicked.connect(self._on_remove_member)
        self.btnTransferAdmin.clicked.connect(self._on_transfer_admin)
        self.btnDeleteHouse.clicked.connect(self._on_delete_house)
        self.btnLeaveHouse.clicked.connect(self._on_leave_house)

        # Profile tab (password change, house rename, add member)
        self.btnChangePassword.clicked.connect(self._on_change_password)
        self.txtConfirmPassword.returnPressed.connect(self._on_change_password)
        self.btnProfileSaveHouse.clicked.connect(self._on_update_house_name)
        self.btnProfileAddMember.clicked.connect(self._on_add_member)

    def _on_refresh_all(self) -> None:
        self.refresh_houses()
        self.refresh_users()

    def _run_async(self, fn, on_ok, status_msg: str | None = None) -> None:
        if status_msg:
            self.statusbar.showMessage(status_msg)
        worker = ApiWorker(fn)
        self._workers.append(worker)

        def cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)

        def handle_ok(res: Any) -> None:
            cleanup()
            self.statusbar.clearMessage()
            on_ok(res)

        def handle_err(msg: str, code: int) -> None:
            cleanup()
            self.statusbar.showMessage(msg, 5000)
            if code == 401:
                QMessageBox.warning(self, "Oturum Süresi Doldu", msg)
                self._on_logout(ask_confirm=False)
                return
            QMessageBox.warning(self, "Hata", msg)

        worker.finished.connect(handle_ok)
        worker.failed.connect(handle_err)
        worker.start()

    # --- Profile: Password & Users ---
    def _on_change_password(self) -> None:
        current_pw = self.txtCurrentPassword.text()
        new_pw = self.txtNewPassword.text()
        confirm_pw = self.txtConfirmPassword.text()

        if not current_pw or len(new_pw) < 6:
            QMessageBox.warning(
                self,
                "Eksik Bilgi",
                "Mevcut şifrenizi ve en az 6 karakterli yeni şifrenizi girin.",
            )
            return
        if new_pw != confirm_pw:
            QMessageBox.warning(self, "Şifre Uyuşmazlığı", "Yeni şifre ve tekrarı eşleşmiyor.")
            return

        def ok(res: dict) -> None:
            self.txtCurrentPassword.clear()
            self.txtNewPassword.clear()
            self.txtConfirmPassword.clear()
            QMessageBox.information(
                self,
                "Başarılı",
                res.get("message", "Şifreniz başarıyla güncellendi."),
            )

        self._run_async(
            lambda: self.api.change_password(current_pw, new_pw),
            ok,
            "Şifre güncelleniyor...",
        )

    def refresh_users(self) -> None:
        def ok(users: list[dict[str, Any]]) -> None:
            self.all_users = users
            self._populate_addable_users()

        self._run_async(self.api.list_users, ok)

    def _populate_addable_users(self) -> None:
        self.cmbProfileMemberUser.clear()
        existing_ids = set()
        if self.current_house:
            existing_ids = {int(m["user_id"]) for m in self.current_house.get("members", [])}

        candidates = [u for u in self.all_users if int(u["id"]) not in existing_ids]
        if not candidates:
            self.cmbProfileMemberUser.addItem("Eklenebilecek doğrulanmış kullanıcı yok", None)
            self.btnProfileAddMember.setEnabled(False)
            return

        self.btnProfileAddMember.setEnabled(True)
        for u in candidates:
            uid = int(u["id"])
            self.cmbProfileMemberUser.addItem(
                f"ID: {uid} - {u['full_name']} (@{u['username']})",
                uid,
            )

    # --- Houses ---
    def refresh_houses(self, select_house_id: int | None = None) -> None:
        target_id = select_house_id or (
            int(self.current_house["id"]) if self.current_house else None
        )

        def ok(houses: list[dict[str, Any]]) -> None:
            self.houses = houses
            self.cmbHouses.blockSignals(True)
            self.cmbHouses.clear()
            selected_idx = 0
            for idx, house in enumerate(houses):
                role_text = ROLE_LABELS.get(house["my_role"], "Üye")
                hid = int(house["id"])
                self.cmbHouses.addItem(f"#{hid} - {house['name']} ({role_text})", hid)
                if target_id is not None and hid == target_id:
                    selected_idx = idx
            self.cmbHouses.blockSignals(False)

            if houses:
                self.cmbHouses.setCurrentIndex(selected_idx)
                self._apply_current_house(houses[selected_idx])
            else:
                self._apply_current_house(None)

        self._run_async(self.api.list_houses, ok, "Evler yükleniyor...")

    def _on_house_changed(self, index: int) -> None:
        if 0 <= index < len(self.houses):
            self._apply_current_house(self.houses[index])
        else:
            self._apply_current_house(None)

    def _apply_current_house(self, house: dict[str, Any] | None) -> None:
        self.current_house = house
        has_house = house is not None

        # Profil sekmesi ev olmasa da her zaman acik kalir
        for tab in (self.tabTasks, self.tabShopping, self.tabHouseMembers):
            tab.setEnabled(has_house)

        if not has_house:
            self.lblHouseName.setText("Henüz bir eviniz yok. '+ Yeni Ev' ile oluşturun.")
            self.lblHouseDesc.setText("")
            self.lblHouseRoleBadge.setText("Rol: -")
            self.tblTasks.setRowCount(0)
            self.tblShopping.setRowCount(0)
            self.tblMembers.setRowCount(0)
            self.grpProfileHouseEdit.setVisible(False)
            self.grpProfileAddMember.setVisible(False)
            self.tabMain.setCurrentWidget(self.tabProfile)
            self.statusbar.showMessage("Başlamak için üstten '+ Yeni Ev' butonuna tıklayın.", 6000)
            return

        is_admin = house["my_role"] == "admin"
        self.lblHouseName.setText(f"#{house['id']} - {house['name']}")
        self.lblHouseDesc.setText(house.get("description") or "")
        self.lblHouseRoleBadge.setText(
            f"Rol: {ROLE_LABELS['admin']}" if is_admin else f"Rol: {ROLE_LABELS['member']}"
        )

        # Profil sekmesindeki yonetici alanlari
        self.grpProfileHouseEdit.setVisible(is_admin)
        self.grpProfileAddMember.setVisible(is_admin)
        self.txtProfileHouseName.setText(house["name"])
        self.txtProfileHouseDesc.setText(house.get("description") or "")

        # Ev & Uyeler sekmesindeki yonetici/uye butonlari
        self.btnRemoveMember.setVisible(is_admin)
        self.btnTransferAdmin.setVisible(is_admin)
        self.btnDeleteHouse.setVisible(is_admin)
        self.btnLeaveHouse.setVisible(not is_admin)

        self._populate_members(house["members"])
        self._populate_shopping_assignees(house["members"])
        self._populate_addable_users()
        self.refresh_tasks()
        self.refresh_shopping()

    def _populate_members(self, members: list[dict[str, Any]]) -> None:
        self.tblMembers.setRowCount(len(members))
        for row, member in enumerate(members):
            uid = int(member["user_id"])
            role_label = ROLE_LABELS.get(member.get("role", "member"), "Üye")
            values = [
                str(uid),
                member["full_name"],
                f"@{member['username']}",
                role_label,
                member["email"],
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                item.setData(Qt.UserRole, uid)
                if col == 0:
                    item.setTextAlignment(Qt.AlignCenter)
                self.tblMembers.setItem(row, col, item)

    def _populate_shopping_assignees(self, members: list[dict[str, Any]]) -> None:
        self.cmbShopAssignee.clear()
        self.cmbShopAssignee.addItem("Kim alsın? (Fark etmez)", None)
        for member in members:
            uid = int(member["user_id"])
            role_label = ROLE_LABELS.get(member.get("role", "member"), "Üye")
            self.cmbShopAssignee.addItem(
                f"#{uid} - {member['full_name']} ({role_label})",
                uid,
            )

    def _on_create_house(self) -> None:
        dialog = CreateHouseDialog(self)
        if dialog.exec_() != QDialog.Accepted:
            return
        name, desc = dialog.get_data()

        def ok(new_house: dict[str, Any]) -> None:
            self.statusbar.showMessage(f"#{new_house['id']} '{new_house['name']}' evi oluşturuldu.", 4000)
            self.refresh_houses(select_house_id=int(new_house["id"]))

        self._run_async(
            lambda: self.api.create_house(name, desc),
            ok,
            "Yeni ev oluşturuluyor...",
        )

    def _on_update_house_name(self) -> None:
        if not self.current_house:
            return
        name = self.txtProfileHouseName.text().strip()
        desc = self.txtProfileHouseDesc.text().strip() or None
        if len(name) < 2:
            QMessageBox.warning(self, "Eksik Bilgi", "Ev adı en az 2 karakter olmalıdır.")
            return

        house_id = int(self.current_house["id"])

        def ok(updated_house: dict[str, Any]) -> None:
            QMessageBox.information(
                self,
                "Başarılı",
                f"Ev adı '{updated_house['name']}' olarak güncellendi.",
            )
            self.refresh_houses(select_house_id=int(updated_house["id"]))

        self._run_async(
            lambda: self.api.update_house(house_id, name, desc),
            ok,
            "Ev bilgileri güncelleniyor...",
        )

    def _on_add_member(self) -> None:
        if not self.current_house:
            return
        selected_user_id = self.cmbProfileMemberUser.currentData()
        if selected_user_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Eklenecek bir kullanıcı seçin.")
            return

        house_id = int(self.current_house["id"])
        target_uid = int(selected_user_id)

        def ok(updated_house: dict[str, Any]) -> None:
            QMessageBox.information(
                self,
                "Üye Eklendi",
                f"Kullanıcı ID #{target_uid} eve başarıyla eklendi.",
            )
            self.refresh_houses(select_house_id=int(updated_house["id"]))

        self._run_async(
            lambda: self.api.add_member(house_id, target_uid),
            ok,
            "Kullanıcı eve ekleniyor...",
        )

    def _selected_member_id(self) -> int | None:
        row = self.tblMembers.currentRow()
        if row < 0:
            return None
        item = self.tblMembers.item(row, 0)
        val = item.data(Qt.UserRole) if item else None
        return int(val) if val is not None else None

    def _on_remove_member(self) -> None:
        if not self.current_house:
            return
        member_id = self._selected_member_id()
        if member_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Çıkarmak için bir üye seçin.")
            return
        reply = QMessageBox.question(
            self,
            "Üye Çıkar",
            f"ID #{member_id} numaralı üyeyi evden çıkarmak istediğinize emin misiniz?",
        )
        if reply != QMessageBox.Yes:
            return

        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.remove_member(house_id, member_id),
            lambda h: self.refresh_houses(select_house_id=int(h["id"])),
            "Üye çıkarılıyor...",
        )

    def _on_transfer_admin(self) -> None:
        if not self.current_house:
            return
        member_id = self._selected_member_id()
        if member_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Yöneticiliği devredeceğiniz üyeyi seçin.")
            return
        reply = QMessageBox.question(
            self,
            "Yöneticilik Devri",
            f"Ev yöneticiliğini ID #{member_id} numaralı üyeye devretmek istiyor musunuz?",
        )
        if reply != QMessageBox.Yes:
            return

        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.transfer_admin(house_id, member_id),
            lambda h: self.refresh_houses(select_house_id=int(h["id"])),
            "Yöneticilik devrediliyor...",
        )

    def _on_delete_house(self) -> None:
        if not self.current_house:
            return
        reply = QMessageBox.question(
            self,
            "Evi Sil",
            f"#{self.current_house['id']} '{self.current_house['name']}' evini ve tüm verilerini silmek istiyor musunuz?",
        )
        if reply != QMessageBox.Yes:
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.delete_house(house_id),
            lambda _: self.refresh_houses(),
            "Ev siliniyor...",
        )

    def _on_leave_house(self) -> None:
        if not self.current_house:
            return
        reply = QMessageBox.question(
            self,
            "Evden Ayrıl",
            f"#{self.current_house['id']} '{self.current_house['name']}' evinden ayrılmak istediğinize emin misiniz?",
        )
        if reply != QMessageBox.Yes:
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.leave_house(house_id),
            lambda _: self.refresh_houses(),
            "Evden ayrılınıyor...",
        )

    # --- Tasks ---
    def refresh_tasks(self) -> None:
        if not self.current_house:
            return
        house_id = int(self.current_house["id"])
        status_filter = STATUS_FILTER_VALUES[self.cmbTaskStatusFilter.currentIndex()]
        only_mine = self.chkOnlyMine.isChecked()

        def ok(tasks: list[dict[str, Any]]) -> None:
            self.tasks = tasks
            self.tblTasks.setRowCount(len(tasks))
            for row, task in enumerate(tasks):
                tid = int(task["id"])
                creator = task["created_by"]
                creator_role = ROLE_LABELS.get(creator.get("role") or "member", "Üye")
                creator_text = f"#{creator['id']} {creator['full_name']} ({creator_role})"

                assignee = task.get("assigned_to")
                if assignee:
                    assignee_role = ROLE_LABELS.get(assignee.get("role") or "member", "Üye")
                    assignee_text = f"#{assignee['id']} {assignee['full_name']} ({assignee_role})"
                else:
                    assignee_text = "Atanmadı"

                title_text = task["title"]
                if task.get("description"):
                    title_text = f"{title_text} — {task['description']}"

                values = [
                    str(tid),
                    title_text,
                    creator_text,
                    assignee_text,
                    PRIORITY_LABELS.get(task["priority"], task["priority"]),
                    STATUS_LABELS.get(task["status"], task["status"]),
                    _format_dt(task.get("due_date")),
                ]
                for col, val in enumerate(values):
                    item = QTableWidgetItem(val)
                    item.setData(Qt.UserRole, tid)
                    if col == 0:
                        item.setTextAlignment(Qt.AlignCenter)
                    self.tblTasks.setItem(row, col, item)

        self._run_async(
            lambda: self.api.list_tasks(
                house_id, status_filter=status_filter, only_mine=only_mine
            ),
            ok,
            "Görevler yükleniyor...",
        )

    def _on_create_task(self) -> None:
        if not self.current_house:
            return
        dialog = CreateTaskDialog(self.current_house["members"], self.user, self)
        if dialog.exec_() != QDialog.Accepted:
            return
        data = dialog.get_data()
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.create_task(house_id, **data),
            lambda _: self.refresh_tasks(),
            "Görev kaydediliyor...",
        )

    def _on_edit_task(self) -> None:
        if not self.current_house:
            return
        task_id = self._selected_task_id()
        if task_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Düzenlemek için bir görev seçin.")
            return
        task = next((t for t in self.tasks if int(t["id"]) == task_id), None)
        if not task:
            return
        dialog = CreateTaskDialog(
            self.current_house["members"],
            self.user,
            self,
            existing_task=task,
        )
        if dialog.exec_() != QDialog.Accepted:
            return
        data = dialog.get_data()
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.update_task(house_id, task_id, **data),
            lambda _: self.refresh_tasks(),
            "Görev güncelleniyor...",
        )

    def _selected_task_id(self) -> int | None:
        row = self.tblTasks.currentRow()
        if row < 0:
            return None
        item = self.tblTasks.item(row, 0)
        val = item.data(Qt.UserRole) if item else None
        return int(val) if val is not None else None

    def _on_change_task_status(self, new_status: str) -> None:
        if not self.current_house:
            return
        task_id = self._selected_task_id()
        if task_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Lütfen bir görev seçin.")
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.update_task_status(house_id, task_id, new_status),
            lambda _: self.refresh_tasks(),
            "Görev durumu güncelleniyor...",
        )

    def _on_delete_task(self) -> None:
        if not self.current_house:
            return
        task_id = self._selected_task_id()
        if task_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Silmek için bir görev seçin.")
            return
        reply = QMessageBox.question(
            self, "Görev Sil", f"ID #{task_id} numaralı görevi silmek istediğinize emin misiniz?"
        )
        if reply != QMessageBox.Yes:
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.delete_task(house_id, task_id),
            lambda _: self.refresh_tasks(),
            "Görev siliniyor...",
        )

    # --- Shopping ---
    def refresh_shopping(self) -> None:
        if not self.current_house:
            return
        house_id = int(self.current_house["id"])
        hide_purchased = self.chkHidePurchased.isChecked()
        cat_idx = self.cmbShopCategoryFilter.currentIndex()
        category = None if cat_idx <= 0 else self.cmbShopCategoryFilter.currentText()

        def ok(items: list[dict[str, Any]]) -> None:
            self.shopping_items = items
            self.tblShopping.setRowCount(len(items))
            for row, it in enumerate(items):
                iid = int(it["id"])
                status_txt = "✓ Alındı" if it["is_purchased"] else "○ Alınacak"
                note_parts = []
                if it.get("note"):
                    note_parts.append(it["note"])
                if it.get("assigned_to"):
                    note_parts.append(f"Alacak: #{it['assigned_to']['id']} {it['assigned_to']['full_name']}")
                if it.get("purchased_by"):
                    note_parts.append(f"Alan: #{it['purchased_by']['id']} {it['purchased_by']['full_name']}")

                added_by = it["added_by"]
                added_role = ROLE_LABELS.get(added_by.get("role") or "member", "Üye")
                values = [
                    str(iid),
                    status_txt,
                    it["name"],
                    it["quantity"],
                    it["category"],
                    " | ".join(note_parts) if note_parts else "-",
                    f"#{added_by['id']} {added_by['full_name']} ({added_role})",
                ]
                for col, val in enumerate(values):
                    cell = QTableWidgetItem(val)
                    cell.setData(Qt.UserRole, iid)
                    if col == 0:
                        cell.setTextAlignment(Qt.AlignCenter)
                    self.tblShopping.setItem(row, col, cell)

        self._run_async(
            lambda: self.api.list_shopping(
                house_id, hide_purchased=hide_purchased, category=category
            ),
            ok,
            "Alışveriş listesi yükleniyor...",
        )

    def _on_add_shopping_item(self) -> None:
        if not self.current_house:
            return
        name = self.txtShopName.text().strip()
        if not name:
            QMessageBox.warning(self, "Eksik Bilgi", "Lütfen ürün adını yazın.")
            return
        qty = self.txtShopQty.text().strip() or "1"
        category = self.cmbShopCategory.currentText().strip() or "Genel"
        note = self.txtShopNote.text().strip() or None
        assignee_id = self.cmbShopAssignee.currentData()
        house_id = int(self.current_house["id"])

        def ok(_item: dict[str, Any]) -> None:
            self.txtShopName.clear()
            self.txtShopQty.clear()
            self.txtShopNote.clear()
            self.refresh_shopping()

        self._run_async(
            lambda: self.api.add_shopping_item(
                house_id,
                name=name,
                quantity=qty,
                category=category,
                note=note,
                assigned_to_id=int(assignee_id) if assignee_id is not None else None,
            ),
            ok,
            "Ürün ekleniyor...",
        )

    def _selected_shopping_id(self) -> int | None:
        row = self.tblShopping.currentRow()
        if row < 0:
            return None
        item = self.tblShopping.item(row, 0)
        val = item.data(Qt.UserRole) if item else None
        return int(val) if val is not None else None

    def _on_toggle_shopping_item(self) -> None:
        if not self.current_house:
            return
        item_id = self._selected_shopping_id()
        if item_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Lütfen listeden bir ürün seçin.")
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.toggle_shopping_item(house_id, item_id),
            lambda _: self.refresh_shopping(),
            "Ürün durumu güncelleniyor...",
        )

    def _on_delete_shopping_item(self) -> None:
        if not self.current_house:
            return
        item_id = self._selected_shopping_id()
        if item_id is None:
            QMessageBox.warning(self, "Seçim Yok", "Silmek için bir ürün seçin.")
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.delete_shopping_item(house_id, item_id),
            lambda _: self.refresh_shopping(),
            "Ürün siliniyor...",
        )

    def _on_clear_purchased(self) -> None:
        if not self.current_house:
            return
        purchased_count = sum(1 for item in self.shopping_items if item.get("is_purchased"))
        if purchased_count == 0:
            QMessageBox.information(self, "Bilgi", "Temizlenecek alınmış ürün bulunmuyor.")
            return
        reply = QMessageBox.question(
            self,
            "Alınanları Temizle",
            f"Alınmış olarak işaretlenen {purchased_count} ürünü listeden temizlemek istiyor musunuz?",
        )
        if reply != QMessageBox.Yes:
            return
        house_id = int(self.current_house["id"])
        self._run_async(
            lambda: self.api.clear_purchased_items(house_id),
            lambda res: (
                self.statusbar.showMessage(res.get("message", "Temizlendi."), 4000),
                self.refresh_shopping(),
            ),
            "Alınan ürünler temizleniyor...",
        )

    def _on_logout(self, ask_confirm: bool = True) -> None:
        if ask_confirm:
            reply = QMessageBox.question(
                self,
                "Çıkış Yap",
                "Oturumunuzu kapatmak istediğinize emin misiniz?",
            )
            if reply != QMessageBox.Yes:
                return
        self.api.clear_session()
        self.logged_out.emit()
