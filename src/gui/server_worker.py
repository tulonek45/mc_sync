import threading

from PySide6.QtCore import QObject, Slot, Signal
from manager import ServerManager


class ServerWorker(QObject):
    output = Signal(str)
    status = Signal(str)
    error = Signal(str)
    finished = Signal(int)


    def __init__(self, config):
        super().__init__()
        self.config = config
        self.manager = None
        self.stop_requested = threading.Event()


    @Slot()
    def start_server(self):
        try:
            self.manager = ServerManager(self.config, output_callback=self.output.emit, status_callback=self.status.emit)
            if self.stop_requested.is_set():
                self.manager.stop()
            exit_code = self.manager.run()
            self.finished.emit(exit_code)
        except Exception as exc:
            self.error.emit(str(exc))
            self.finished.emit(1)


    def request_stop(self):
        self.stop_requested.set()
        if self.manager:
            self.manager.stop()


    def send_console(self, command):
        if (self.manager is None or self.manager.minecraft.process is None or self.manager.minecraft.process.poll() is not None):
            self.error.emit("Cannot send command because Minecraft is not running.")
            return

        self.manager.minecraft.send_console(command)
        self.output.emit(f"> {command}")

