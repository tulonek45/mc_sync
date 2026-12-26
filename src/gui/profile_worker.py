from PySide6.QtCore import QObject, Signal, Slot
from client import SyncClient
from config import ServerConfig
from credentials import get_token


class ProfileWorker(QObject):
    profiles_loaded = Signal(object)
    profiles_error = Signal(str)
    whoami_loaded = Signal(object)
    whoami_error = Signal(str)
    finished = Signal()

    def __init__(self, config: ServerConfig, parent: QObject | None = None):
        super().__init__(parent)
        self.config = config

    @Slot()
    def load(self):
        try:
            try:
                client = SyncClient(get_token(), self.config)
                self.whoami_loaded.emit(client.whoami())
            except Exception as exc:
                self.whoami_error.emit(str(exc))
                return
            profiles = client.list_profiles()
            self.profiles_loaded.emit(profiles)
        except Exception as exc:
            self.profiles_error.emit(str(exc))
        finally:
            self.finished.emit()
