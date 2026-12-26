from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
    QWidget,
    QDialog,
)

from gui.server_worker import ServerWorker
from gui.profile_worker import ProfileWorker
from gui.token_dialog import TokenDialog
from gui.eula_dialog import EulaDialog
from gui.console import ConsoleOutput, ConsoleInput
from config import ProfileConfig, ServerConfig
from client import Profiles, Whoami
from dataclasses import asdict
import credentials


class MainWindow(QMainWindow):
    stop_requested = Signal()
    command_entered = Signal(str)

    def __init__(self, config_path: str):
        super().__init__()
        self.config_path = config_path
        self.config = ServerConfig.load_from_json(config_path)
        self._signed_in_id = None
        self._closing = False
        self._close_scheduled = False

        self.setWindowTitle("MC Sync")
        self.resize(900, 600)
        central = QWidget()
        layout = QVBoxLayout(central)

        # Whoami label and token update
        header_row = QHBoxLayout()
        self.whoami_label = QLabel("Signed in as: ")
        self.token_button = QPushButton("Update Token")
        header_row.addWidget(self.whoami_label)
        header_row.addStretch()
        header_row.addWidget(self.token_button)
        layout.addLayout(header_row)

        # Profile selection
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Profile"))
        self.profile_combo = QComboBox()
        profile_row.addWidget(self.profile_combo, 1)
        layout.addLayout(profile_row)

        # Start/stop/clear buttons
        control_row = QHBoxLayout()
        self.start_button = QPushButton("Start Server")
        self.stop_button = QPushButton("Stop Server")
        self.clear_button = QPushButton("Clear Console")
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        control_row.addWidget(self.start_button)
        control_row.addWidget(self.stop_button)
        control_row.addStretch()
        control_row.addWidget(self.clear_button)
        layout.addLayout(control_row)

        # MC server console output
        self.console = ConsoleOutput()
        layout.addWidget(self.console)

        # MC server console input
        self.console_input = ConsoleInput()
        self.console_input.setPlaceholderText("Enter server command")
        self.console_input.setEnabled(False)
        layout.addWidget(self.console_input)

        # Status bar
        self.status_bar = QStatusBar()
        self.status_bar.showMessage("Initializing...")
        self.setStatusBar(self.status_bar)

        # Connect signals and slots
        self.token_button.clicked.connect(
            lambda: self.prompt_for_token(is_initial=False)
        )
        self.profile_combo.currentTextChanged.connect(self.switch_profile)
        self.start_button.clicked.connect(self.start_server)
        self.stop_button.clicked.connect(self.stop_server)
        self.clear_button.clicked.connect(self.console.clear_console)
        self.console_input.returnPressed.connect(self.send_console_command)
        self.server_thread = None
        self.server_worker = None
        self.profile_thread = None
        self.profile_worker = None

        self.setCentralWidget(central)
        QTimer.singleShot(0, self.initialize_session)

    def is_signed_in(self) -> bool:
        return self._signed_in_id is not None

    def initialize_session(self):
        if not credentials.get_token():
            if not self.prompt_for_token(is_initial=True):
                self.clear_whoami()
                return
        self.load_profiles()

    def prompt_for_token(self, is_initial: bool = False) -> bool:
        if self.server_worker is not None:
            QMessageBox.warning(
                self, "Server Running", "Stop the server before updating the token."
            )
            return False
        if self.profile_worker is not None:
            QMessageBox.warning(
                self, "Busy", "Please wait until the current operation finishes."
            )
            return False
        dialog = TokenDialog(self, is_initial=is_initial)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            credentials.store_token(dialog.get_token_value())
            self.status_bar.showMessage("Token updated. Reloading account...")
            if not is_initial:
                self.load_profiles()
            return True
        return False

    def load_profiles(self):
        if self.profile_thread is not None:
            return
        self.token_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.profile_thread = QThread(self)
        self.profile_worker = ProfileWorker(self.config)
        self.profile_worker.moveToThread(self.profile_thread)
        self.profile_thread.started.connect(self.profile_worker.load)
        self.profile_worker.profiles_loaded.connect(self.profile_success)
        self.profile_worker.profiles_error.connect(self.profile_error)
        self.profile_worker.whoami_loaded.connect(self.whoami_success)
        self.profile_worker.whoami_error.connect(self.whoami_error)
        self.profile_worker.finished.connect(self.profile_thread.quit)
        self.profile_thread.finished.connect(self.profile_thread_finished)
        self.profile_thread.start()

    def profile_success(self, response: Profiles):
        profiles = response.profiles
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        if profiles:
            self.profile_combo.addItems([profile.name for profile in profiles])
            self.config.add_profiles(
                [ProfileConfig.from_dict(asdict(profile)) for profile in profiles]
            )
        index = self.profile_combo.findText(self.config.profile)
        if index >= 0:
            self.profile_combo.setCurrentIndex(index)
        else:
            self.profile_combo.setCurrentIndex(0)
            self.config.profile = self.profile_combo.currentText()
        self.profile_combo.blockSignals(False)

    def profile_error(self, message: str):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(self.config.profile)
        self.profile_combo.blockSignals(False)
        QMessageBox.warning(
            self, "Profile Error", f"Could not load profiles:\n{message}"
        )

    def clear_profiles(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.blockSignals(False)

    def whoami_success(self, identity: Whoami):
        self._signed_in_id = identity.id or "unknown"
        display_name = identity.name or "unknown"
        self.whoami_label.setText(f"Signed in as: {display_name}")
        self.status_bar.showMessage("Ready")
        self.start_button.setEnabled(True)

    def whoami_error(self, message: str):
        credentials.clear_token()
        self.clear_whoami()
        QMessageBox.warning(
            self,
            "Authorization error",
            f"Could not load account information:\n{message}",
        )

    def clear_whoami(self):
        self._signed_in_id = None
        self.whoami_label.setText("Signed in as: Not authenticated")
        self.status_bar.showMessage("API token required")
        self.start_button.setEnabled(False)
        self.clear_profiles()

    def switch_profile(self, profile: str):
        if not profile or profile == self.config.profile:
            return
        if self.server_worker is not None:
            self.profile_combo.blockSignals(True)
            index = self.profile_combo.findText(self.config.profile)
            if index >= 0:
                self.profile_combo.setCurrentIndex(index)
            self.profile_combo.blockSignals(False)
            QMessageBox.warning(
                self, "Server Running", "Stop the server before switching profiles."
            )
            return

        self.config.switch_profile(profile)
        self.status_bar.showMessage(f"Profile switched to {profile}")

    def profile_thread_finished(self):
        thread = self.profile_thread
        if thread:
            thread.wait()
        self.token_button.setEnabled(True)
        self.start_button.setEnabled(self.is_signed_in())
        self.profile_thread = None
        self.profile_worker = None
        self.close_when_workers_finished()

    def start_server(self):
        if self.server_thread is not None:
            return

        self.start_button.setEnabled(False)
        self.profile_combo.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.token_button.setEnabled(False)
        self.status_bar.showMessage("Starting server...")

        self.server_thread = QThread(self)
        self.server_worker = ServerWorker(self.config)
        self.server_worker.moveToThread(self.server_thread)

        self.stop_requested.connect(
            self.server_worker.request_stop, Qt.ConnectionType.DirectConnection
        )
        self.command_entered.connect(
            self.server_worker.send_console, Qt.ConnectionType.DirectConnection
        )

        self.server_thread.started.connect(self.server_worker.start_server)
        self.server_worker.output.connect(self.console.append_text)
        self.server_worker.status.connect(self.update_server_status)
        self.server_worker.request_eula.connect(self.handle_eula_request)
        self.server_worker.error.connect(self.show_server_error)
        self.server_worker.finished.connect(self.server_finished)
        self.server_worker.finished.connect(self.server_thread.quit)
        self.server_thread.finished.connect(self.server_thread_finished)

        self.server_thread.start()

    def stop_server(self):
        if self.server_worker:
            self.stop_button.setEnabled(False)
            self.console_input.setEnabled(False)
            self.stop_requested.emit()

    def send_console_command(self):
        if self.server_worker:
            command = self.console_input.text()
            if command.strip():
                self.console_input.add_to_history(command)
                self.console_input.clear()
                self.command_entered.emit(command)

    def update_server_status(self, status: str):
        self.status_bar.showMessage(status)
        self.console_input.setEnabled(status == "Server running")

    def show_server_error(self, message: str):
        self.console.append_text(f"Error: {message}")
        QMessageBox.critical(self, "Server Error", message)

    def handle_eula_request(self, file_contents: str):
        dialog = EulaDialog(file_contents, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        lines = file_contents.splitlines()
        eula_found = False
        for index, line in enumerate(lines):
            key, separator, _ = line.partition("=")
            if separator and key.strip().lower() == "eula":
                lines[index] = f"{key}=true"
                eula_found = True
        if not eula_found:
            lines.append("eula=true")
        eula_path = self.config.server_dir / "eula.txt"
        try:
            eula_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "EULA Error", f"Could not save eula.txt:\n{exc}")
            return
        QMessageBox.information(
            self, "EULA Accepted", "Start the server again to continue."
        )

    def server_finished(self, exit_code):
        self.status_bar.showMessage(
            "Stopped" if exit_code == 0 else "Server stopped with an error"
        )

    def server_thread_finished(self):
        thread = self.server_thread
        if thread:
            thread.wait()
        self.start_button.setEnabled(self.is_signed_in())
        self.profile_combo.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.console_input.setEnabled(False)
        self.token_button.setEnabled(True)
        self.server_thread = None
        self.server_worker = None
        self.close_when_workers_finished()

    def close_when_workers_finished(self):
        if self._closing and not self._close_scheduled:
            self._close_scheduled = True
            QTimer.singleShot(0, self.close)

    # Override closeEvent to handle graceful shutdown
    def closeEvent(self, event: QCloseEvent):
        if self.server_thread is not None or self.profile_thread is not None:
            self._closing = True
            event.ignore()
            if self.server_thread is not None:
                self.stop_server()
            return

        self.config.save_to_json(self.config_path)
        event.accept()
