from pathlib import Path

from PyQt5 import uic
from PyQt5.QtCore import pyqtSignal
from PyQt5.QtWidgets import QDialog, QMainWindow, QMessageBox

from frontend.api_client import ApiClient
from frontend.worker import ApiWorker

UI_DIR = Path(__file__).resolve().parent.parent / "ui"


class ForgotPasswordDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        uic.loadUi(str(UI_DIR / "forgot_password_dialog.ui"), self)
        self.api = api
        self._workers: list[ApiWorker] = []

        self.btnSendResetCode.clicked.connect(self._on_send_code)
        self.btnResetPassword.clicked.connect(self._on_reset_password)

    def _run_async(self, fn, on_ok, on_err=None) -> None:
        worker = ApiWorker(fn)
        self._workers.append(worker)

        def cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)

        worker.finished.connect(lambda res: (cleanup(), on_ok(res)))
        worker.failed.connect(
            lambda msg, code: (
                cleanup(),
                on_err(msg, code)
                if on_err
                else QMessageBox.warning(self, "Hata", msg),
            )
        )
        worker.start()

    def _on_send_code(self) -> None:
        email = self.txtForgotEmail.text().strip()
        if not email:
            QMessageBox.warning(self, "Eksik Bilgi", "Lütfen e-posta adresinizi girin.")
            return
        self.btnSendResetCode.setEnabled(False)
        self.lblForgotStatus.setText("Kod gönderiliyor...")

        def ok(res: dict) -> None:
            self.btnSendResetCode.setEnabled(True)
            dev_code = res.get("dev_code")
            if dev_code:
                self.lblForgotStatus.setText(f"Geliştirme modu kodu: {dev_code}")
                self.txtResetCode.setText(dev_code)
            else:
                self.lblForgotStatus.setText(res.get("message", "Kod gönderildi."))

        def err(msg: str, _code: int) -> None:
            self.btnSendResetCode.setEnabled(True)
            self.lblForgotStatus.setText(msg)
            QMessageBox.warning(self, "Hata", msg)

        self._run_async(lambda: self.api.forgot_password(email), ok, err)

    def _on_reset_password(self) -> None:
        email = self.txtForgotEmail.text().strip()
        code = self.txtResetCode.text().strip()
        new_pass = self.txtNewPassword.text()
        if not email or len(code) != 6 or len(new_pass) < 6:
            QMessageBox.warning(
                self,
                "Eksik Bilgi",
                "Geçerli e-posta, 6 haneli kod ve en az 6 karakterli yeni şifre girin.",
            )
            return
        self.btnResetPassword.setEnabled(False)

        def ok(res: dict) -> None:
            self.btnResetPassword.setEnabled(True)
            QMessageBox.information(
                self,
                "Başarılı",
                res.get("message", "Şifreniz güncellendi."),
            )
            self.accept()

        def err(msg: str, _code: int) -> None:
            self.btnResetPassword.setEnabled(True)
            QMessageBox.warning(self, "Hata", msg)

        self._run_async(
            lambda: self.api.reset_password(email, code, new_pass), ok, err
        )


class AuthWindow(QMainWindow):
    authenticated = pyqtSignal(dict)

    def __init__(self, api: ApiClient) -> None:
        super().__init__()
        uic.loadUi(str(UI_DIR / "auth_window.ui"), self)
        self.api = api
        self._workers: list[ApiWorker] = []

        self.lblAuthStatus.setText(f"Sunucu: {self.api.base_url}")

        self.btnLogin.clicked.connect(self._on_login)
        self.txtLoginPassword.returnPressed.connect(self._on_login)
        self.btnGoForgot.clicked.connect(self._on_open_forgot)

        self.btnRegister.clicked.connect(self._on_register)
        self.txtRegPassword.returnPressed.connect(self._on_register)

        self.btnVerifyEmail.clicked.connect(self._on_verify_email)
        self.txtVerifyCode.returnPressed.connect(self._on_verify_email)
        self.btnResendCode.clicked.connect(self._on_resend_code)

    def _set_busy(self, busy: bool, status_text: str | None = None) -> None:
        for btn in (
            self.btnLogin,
            self.btnRegister,
            self.btnVerifyEmail,
            self.btnResendCode,
        ):
            btn.setEnabled(not busy)
        if status_text is not None:
            self.lblAuthStatus.setText(status_text)

    def _run_async(self, fn, on_ok, on_err=None) -> None:
        worker = ApiWorker(fn)
        self._workers.append(worker)

        def cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)

        worker.finished.connect(lambda res: (cleanup(), on_ok(res)))
        worker.failed.connect(
            lambda msg, code: (
                cleanup(),
                on_err(msg, code)
                if on_err
                else (
                    self._set_busy(False, msg),
                    QMessageBox.warning(self, "Hata", msg),
                ),
            )
        )
        worker.start()

    def _on_login(self) -> None:
        username = self.txtLoginUsername.text().strip()
        password = self.txtLoginPassword.text()
        if not username or not password:
            QMessageBox.warning(self, "Eksik Bilgi", "Kullanıcı adı ve şifre girin.")
            return

        self._set_busy(True, "Giriş yapılıyor...")

        def ok(res: dict) -> None:
            self._set_busy(False, "Giriş başarılı!")
            self.authenticated.emit(res["user"])

        def err(msg: str, code: int) -> None:
            self._set_busy(False, msg)
            QMessageBox.warning(self, "Giriş Hatası", msg)
            if code == 403:
                if "@" in username:
                    self.txtVerifyEmail.setText(username)
                self.tabAuth.setCurrentWidget(self.tabVerify)

        self._run_async(lambda: self.api.login(username, password), ok, err)

    def _on_register(self) -> None:
        full_name = self.txtRegFullName.text().strip()
        username = self.txtRegUsername.text().strip()
        email = self.txtRegEmail.text().strip()
        password = self.txtRegPassword.text()

        if not full_name or not username or not email or len(password) < 6:
            QMessageBox.warning(
                self,
                "Eksik Bilgi",
                "Tüm alanları doldurun (şifre en az 6 karakter olmalıdır).",
            )
            return

        self._set_busy(True, "Kayıt oluşturuluyor ve 6 haneli kod gönderiliyor...")

        def ok(res: dict) -> None:
            self._set_busy(False, res.get("message", "Kayıt başarılı."))
            self.txtVerifyEmail.setText(email)
            dev_code = res.get("dev_code")
            if dev_code:
                self.txtVerifyCode.setText(dev_code)
                QMessageBox.information(
                    self,
                    "Doğrulama Kodu (Geliştirme Modu)",
                    f"Brevo API anahtarı henüz girilmediği için 6 haneli test kodunuz:\n\n{dev_code}",
                )
            else:
                QMessageBox.information(
                    self,
                    "E-posta Gönderildi",
                    "6 haneli doğrulama kodu e-posta adresinize gönderildi.",
                )
            self.tabAuth.setCurrentWidget(self.tabVerify)

        self._run_async(
            lambda: self.api.register(full_name, username, email, password),
            ok,
        )

    def _on_verify_email(self) -> None:
        email = self.txtVerifyEmail.text().strip()
        code = self.txtVerifyCode.text().strip()
        if not email or len(code) != 6 or not code.isdigit():
            QMessageBox.warning(
                self,
                "Geçersiz Kod",
                "Lütfen e-posta adresinizi ve 6 haneli sayısal kodu girin.",
            )
            return

        self._set_busy(True, "Kod doğrulanıyor...")

        def ok(res: dict) -> None:
            self._set_busy(False, "Hesap doğrulandı!")
            self.authenticated.emit(res["user"])

        self._run_async(lambda: self.api.verify_email(email, code), ok)

    def _on_resend_code(self) -> None:
        email = self.txtVerifyEmail.text().strip()
        if not email:
            QMessageBox.warning(self, "Eksik Bilgi", "Lütfen e-posta adresinizi girin.")
            return

        self._set_busy(True, "Yeni kod gönderiliyor...")

        def ok(res: dict) -> None:
            self._set_busy(False, res.get("message", "Yeni kod gönderildi."))
            dev_code = res.get("dev_code")
            if dev_code:
                self.txtVerifyCode.setText(dev_code)
                QMessageBox.information(
                    self,
                    "Yeni Kod (Geliştirme Modu)",
                    f"Yeni 6 haneli doğrulama kodunuz: {dev_code}",
                )
            else:
                QMessageBox.information(
                    self,
                    "Kod Gönderildi",
                    "Yeni 6 haneli doğrulama kodu e-postanıza gönderildi.",
                )

        self._run_async(lambda: self.api.resend_code(email, "register"), ok)

    def _on_open_forgot(self) -> None:
        dialog = ForgotPasswordDialog(self.api, self)
        dialog.exec_()
