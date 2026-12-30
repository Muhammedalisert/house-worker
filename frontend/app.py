import sys

from PyQt5.QtWidgets import QApplication

from frontend.api_client import ApiClient, ApiError
from frontend.views.auth_window import AuthWindow
from frontend.views.main_window import MainWindow


class HouseWorkerDesktopApp:
    def __init__(self) -> None:
        self.app = QApplication(sys.argv)
        self.app.setApplicationName("House Worker")
        self.api = ApiClient()
        self.auth_window: AuthWindow | None = None
        self.main_window: MainWindow | None = None

    def start(self) -> int:
        if self.api.access_token:
            try:
                user = self.api.get_me()
                self._open_main(user)
                return self.app.exec_()
            except ApiError:
                self.api.clear_session()

        self._open_auth()
        return self.app.exec_()

    def _open_auth(self) -> None:
        if self.main_window is not None:
            self.main_window.close()
            self.main_window = None
        self.auth_window = AuthWindow(self.api)
        self.auth_window.authenticated.connect(self._open_main)
        self.auth_window.show()

    def _open_main(self, user: dict) -> None:
        if self.auth_window is not None:
            self.auth_window.close()
            self.auth_window = None
        self.main_window = MainWindow(self.api, user)
        self.main_window.logged_out.connect(self._open_auth)
        self.main_window.show()


def main() -> None:
    desktop_app = HouseWorkerDesktopApp()
    sys.exit(desktop_app.start())


if __name__ == "__main__":
    main()
