from collections.abc import Callable
from typing import Any

from PyQt5.QtCore import QThread, pyqtSignal

from frontend.api_client import ApiError


class ApiWorker(QThread):
    finished = pyqtSignal(object)
    failed = pyqtSignal(str, int)

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            result = self._fn(*self._args, **self._kwargs)
            self.finished.emit(result)
        except ApiError as exc:
            self.failed.emit(exc.message, exc.status_code)
        except Exception as exc:  # pragma: no cover
            self.failed.emit(f"Beklenmeyen hata: {exc}", 0)
