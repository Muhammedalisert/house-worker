import os
from pathlib import Path
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5 import uic
from PyQt5.QtWidgets import QApplication
import pytest

from frontend.api_client import ApiClient
from frontend.views.auth_window import AuthWindow, ForgotPasswordDialog
from frontend.views.main_window import CreateHouseDialog, CreateTaskDialog, MainWindow

UI_DIR = Path(__file__).resolve().parent.parent / "frontend" / "ui"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.mark.parametrize(
    "ui_filename",
    [
        "auth_window.ui",
        "forgot_password_dialog.ui",
        "create_house_dialog.ui",
        "create_task_dialog.ui",
        "main_window.ui",
    ],
)
def test_qt_designer_ui_files_load_cleanly(qapp, ui_filename: str):
    ui_path = UI_DIR / ui_filename
    assert ui_path.exists(), f"{ui_filename} bulunamadi"
    widget = uic.loadUi(str(ui_path))
    assert widget is not None
    widget.deleteLater()


def test_auth_and_dialogs_instantiate(qapp):
    api = ApiClient(base_url="http://localhost:8000")
    auth_win = AuthWindow(api)
    assert auth_win.tabAuth.count() == 3
    assert auth_win.txtVerifyCode.maxLength() == 6
    assert auth_win.txtRegFullName.placeholderText() == "Ad Soyad"
    assert auth_win.txtRegUsername.placeholderText() == "Kullanıcı Adı"
    assert auth_win.txtLoginUsername.placeholderText() == "Kullanıcı Adı veya example@mail.com"
    assert auth_win.txtRegEmail.placeholderText() == "example@mail.com"
    for idx in range(auth_win.tabAuth.count()):
        assert "&" not in auth_win.tabAuth.tabText(idx)

    forgot_dlg = ForgotPasswordDialog(api)
    assert forgot_dlg.txtResetCode.maxLength() == 6
    assert forgot_dlg.txtForgotEmail.placeholderText() == "example@mail.com"

    house_dlg = CreateHouseDialog()
    house_dlg.txtHouseName.setText("Ana Ev")
    name, desc = house_dlg.get_data()
    assert name == "Ana Ev"
    assert desc is None
    assert not hasattr(house_dlg, "cmbCreatorRelation")

    creator = {"id": 1, "username": "kullanici1", "full_name": "Test Kullanici"}
    members = [
        {"user_id": 1, "username": "kullanici1", "full_name": "Test Kullanici", "role": "admin"},
        {"user_id": 2, "username": "kullanici2", "full_name": "Ikinci Kullanici", "role": "member"},
    ]
    task_dlg = CreateTaskDialog(members, creator)
    assert "İşi Açan:" in task_dlg.lblTaskCreatorInfo.text()
    assert task_dlg.cmbTaskAssignee.count() == 3  # Atanmadi + 2 uye
    assert task_dlg.cmbTaskAssignee.currentData() is None
    task_dlg.cmbTaskAssignee.setCurrentIndex(2)
    task_dlg.txtTaskTitle.setText("Odayi topla")
    data = task_dlg.get_data()
    assert data["title"] == "Odayi topla"
    assert data["assigned_to_id"] == 2

    # Gorev duzenleme modu testi
    edit_dlg = CreateTaskDialog(
        members,
        creator,
        existing_task={
            "id": 5,
            "title": "Mevcut Gorev",
            "description": "Detay",
            "priority": "high",
            "created_by": creator,
            "assigned_to": {"id": 2, "full_name": "Ikinci Kullanici", "username": "kullanici2"},
            "due_date": None,
        },
    )
    assert edit_dlg.txtTaskTitle.text() == "Mevcut Gorev"
    assert edit_dlg.get_data()["assigned_to_id"] == 2
    assert edit_dlg.get_data()["priority"] == "high"
    edit_dlg.deleteLater()

    for w in (auth_win, forgot_dlg, house_dlg, task_dlg):
        w.deleteLater()


def test_main_window_profile_and_int_id_tables(qapp):
    api = MagicMock(spec=ApiClient)
    api.base_url = "http://localhost:8000"
    api.list_houses.return_value = []
    api.list_users.return_value = []
    api.list_tasks.return_value = []
    api.list_shopping.return_value = []

    user = {"id": 1, "username": "kullanici1", "full_name": "Test Kullanici", "email": "example@mail.com"}
    win = MainWindow(api, user)

    assert win.tabMain.count() == 4
    for idx in range(win.tabMain.count()):
        assert "&" not in win.tabMain.tabText(idx)

    assert win.tblTasks.columnCount() == 7
    assert hasattr(win, "btnTaskEdit")
    assert hasattr(win, "cmbShopCategoryFilter")
    assert win.tblTasks.horizontalHeaderItem(2).text() == "İşi Açan"
    assert win.tblTasks.horizontalHeaderItem(3).text() == "Atanan Kişi"
    assert win.tblShopping.columnCount() == 7
    assert win.tblMembers.columnCount() == 5
    assert win.tblMembers.horizontalHeaderItem(0).text() == "ID"

    # Ev yokken bile Profil sekmesi aktif kalmali ve otomatik Profil sekmesine gecmeli
    win._apply_current_house(None)
    assert win.tabProfile.isEnabled()
    assert not win.tabTasks.isEnabled()
    assert win.tabMain.currentWidget() is win.tabProfile

    admin_house = {
        "id": 1,
        "name": "Ana Ev",
        "description": "Ortak takip",
        "admin_id": 1,
        "my_role": "admin",
        "member_count": 2,
        "members": [
            {
                "user_id": 1,
                "username": "kullanici1",
                "full_name": "Test Kullanici",
                "email": "example@mail.com",
                "role": "admin",
                "joined_at": "2026-01-01T00:00:00Z",
            },
            {
                "user_id": 2,
                "username": "kullanici2",
                "full_name": "Ikinci Kullanici",
                "email": "user2@mail.com",
                "role": "member",
                "joined_at": "2026-01-01T00:00:00Z",
            },
        ],
    }

    win._apply_current_house(admin_house)
    assert not win.grpProfileHouseEdit.isHidden()
    assert not win.grpProfileAddMember.isHidden()
    assert win.txtProfileHouseName.text() == "Ana Ev"
    assert not win.btnDeleteHouse.isHidden()
    assert win.btnLeaveHouse.isHidden()
    assert win.tblMembers.rowCount() == 2
    assert win.tblMembers.item(0, 0).text() == "1"
    assert win.tblMembers.item(0, 3).text() == "Yönetici"
    assert win.tblMembers.item(1, 0).text() == "2"
    assert win.tblMembers.item(1, 3).text() == "Üye"

    member_house = dict(admin_house, my_role="member")
    win._apply_current_house(member_house)
    assert win.grpProfileHouseEdit.isHidden()
    assert win.grpProfileAddMember.isHidden()
    assert win.btnDeleteHouse.isHidden()
    assert not win.btnLeaveHouse.isHidden()

    win.deleteLater()
