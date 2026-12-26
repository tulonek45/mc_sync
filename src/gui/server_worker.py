from PySide6.QtCore import QObject, Slot, Signal
from config import ServerConfig
from manager import ServerManager
from errors import EulaError


class ServerWorker(QObject):
    output = Signal(str)
    status = Signal(str)
    request_eula = Signal(str)
    error = Signal(str)
    finished = Signal(int)

    def __init__(self, config: ServerConfig, parent: QObject | None = None):
        super().__init__(parent)
        self.config = config
        self.manager = None

    @Slot()
    def start_server(self):
        exit_code = 1
        try:
            self.manager = ServerManager(
                self.config,
                output_callback=self.output.emit,
                status_callback=self.status.emit,
            )
            exit_code = self.manager.run()
        except EulaError as exc:
            self.request_eula.emit(exc.file_contents)
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            if self.manager is not None:
                self.manager.minecraft.output_callback = None
                self.manager.status_callback = None
                self.manager = None
            self.finished.emit(exit_code)

    @Slot()
    def request_stop(self):
        if self.manager:
            self.manager.stop()

    @Slot(str)
    def send_console(self, command: str):
        if self.manager is None or not self.manager.minecraft.is_running():
            self.error.emit("Cannot send command because Minecraft is not running.")
            return

        self.manager.minecraft.send_console(command)
        self.output.emit(f"> {command}")
