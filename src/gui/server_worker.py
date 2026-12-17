import threading

from PySide6.QtCore import QObject, Slot, Signal
from config import ServerConfig
from manager import ServerManager


class ServerWorker(QObject):
    output = Signal(str)
    status = Signal(str)
    error = Signal(str)
    finished = Signal(int)


    def __init__(self, config: ServerConfig, allow_downloads: bool = False):
        super().__init__()
        self.config = config
        self.allow_downloads = allow_downloads
        self.manager = None
        self.stop_requested = threading.Event()


    @Slot()
    def start_server(self):
        exit_code = 1
        try:
            self.manager = ServerManager(self.config, output_callback=self.output.emit, status_callback=self.status.emit, allow_downloads=self.allow_downloads)
            if self.stop_requested.is_set():
                self.manager.stop()
            exit_code = self.manager.run()
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            if self.manager is not None:
                self.manager.minecraft.output_callback = None
                self.manager.status_callback = None
                self.manager = None
            self.finished.emit(exit_code)


    def request_stop(self):
        self.stop_requested.set()
        if self.manager:
            self.manager.stop()


    def send_console(self, command: str):
        if (self.manager is None or not self.manager.minecraft.is_running()):
            self.error.emit("Cannot send command because Minecraft is not running.")
            return

        self.manager.minecraft.send_console(command)
        self.output.emit(f"> {command}")
