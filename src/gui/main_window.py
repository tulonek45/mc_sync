from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from gui.server_worker import ServerWorker
from gui.profile_worker import ProfileWorker


class MainWindow(QMainWindow):
    console_command = Signal(str)


    def __init__(self, config):
        super().__init__()
        self.config = config
        self.setWindowTitle("MC Sync")
        self.resize(900, 600)
        central = QWidget()
        layout = QVBoxLayout(central)

        # Whoami label
        self.whoami_label = QLabel()
        self.whoami_label.setText("Signed in as: ")
        layout.addWidget(self.whoami_label)

        # Profile selection
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Profile"))
        self.profile_combo = QComboBox()
        profile_row.addWidget(self.profile_combo, 1)
        layout.addLayout(profile_row)

        # Start/stop buttons
        control_row = QHBoxLayout()
        self.start_button = QPushButton("Start Server")
        self.stop_button = QPushButton("Stop Server")
        self.stop_button.setEnabled(False)
        control_row.addWidget(self.start_button)
        control_row.addWidget(self.stop_button)
        control_row.addStretch()
        layout.addLayout(control_row)

        # MC server console output
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setPlaceholderText("Server console output")
        layout.addWidget(self.console)

        # MC server console input
        self.console_input = QLineEdit()
        self.console_input.setPlaceholderText("Enter server command")
        self.console_input.setEnabled(False)
        layout.addWidget(self.console_input)

        # Status bar
        self.status_bar = QStatusBar()
        self.status_bar.showMessage("Ready")
        self.setStatusBar(self.status_bar)

        # Connect signals and slots
        self.profile_combo.currentTextChanged.connect(self.switch_profile)
        self.start_button.clicked.connect(self.start_server)
        self.stop_button.clicked.connect(self.stop_server)
        self.console_input.returnPressed.connect(self.send_console_command)
        self.server_thread = None
        self.server_worker = None
        self.profile_thread = None
        self.profile_worker = None

        self.setCentralWidget(central)
        self.load_profiles()


    def load_profiles(self):
        self.profile_thread = QThread(self)
        self.profile_worker = ProfileWorker(self.config)
        self.profile_worker.moveToThread(self.profile_thread)
        self.profile_thread.started.connect(self.profile_worker.load)
        self.profile_worker.profiles_loaded.connect(self.populate_profiles)
        self.profile_worker.profiles_error.connect(self.profile_load_error)
        self.profile_worker.whoami_loaded.connect(self.show_whoami)
        self.profile_worker.whoami_error.connect(self.whoami_load_error)
        self.profile_worker.profiles_loaded.connect(self.profile_thread.quit)
        self.profile_worker.profiles_error.connect(self.profile_thread.quit)
        self.profile_worker.whoami_loaded.connect(self.profile_thread.quit)
        self.profile_worker.whoami_error.connect(self.profile_thread.quit)
        self.profile_thread.finished.connect(self.profile_thread_finished)
        self.profile_thread.finished.connect(self.profile_worker.deleteLater)
        self.profile_thread.start()


    def populate_profiles(self, profiles):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        if profiles:
            self.profile_combo.addItems(profiles)
        else:
            self.profile_combo.addItem(self.config.profile)

        index = self.profile_combo.findText(self.config.profile)
        if index >= 0:
            self.profile_combo.setCurrentIndex(index)
        self.profile_combo.blockSignals(False)


    def profile_load_error(self, message):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItem(self.config.profile)
        self.profile_combo.blockSignals(False)
        QMessageBox.warning(self, "Profile Error", f"Could not load profiles:\n{message}")


    def show_whoami(self, identity):
        display_name = identity.get("name")
        if display_name is not None:
            self.whoami_label.setText(f"Signed in as: {display_name}")
            return


    def whoami_load_error(self, message):
        QMessageBox.warning(self, "Authorization error", f"Could not load account information:\n{message}")


    def switch_profile(self, profile):
        if not profile or profile == self.config.profile:
            return
        if self.server_worker is not None:
            self.profile_combo.blockSignals(True)
            index = self.profile_combo.findText(self.config.profile)
            if index >= 0:
                self.profile_combo.setCurrentIndex(index)
            self.profile_combo.blockSignals(False)
            QMessageBox.warning(self, "Server Running", "Stop the server before switching profiles.")
            return

        self.config.profile = profile
        self.status_bar.showMessage(f"Profile switched to {profile}")


    def start_server(self):
        if self.server_thread is not None:
            return

        self.start_button.setEnabled(False)
        self.profile_combo.setEnabled(False)
        self.status_bar.showMessage("Starting server...")

        self.server_thread = QThread(self)
        self.server_worker = ServerWorker(self.config)
        self.server_worker.moveToThread(self.server_thread)

        self.server_thread.started.connect(self.server_worker.start_server)
        self.server_worker.output.connect(self.console.appendPlainText)
        self.server_worker.status.connect(self.update_server_status)
        self.server_worker.error.connect(self.show_server_error)
        self.server_worker.finished.connect(self.server_finished)
        self.server_thread.finished.connect(self.server_thread_finished)
        self.server_thread.finished.connect(self.server_worker.deleteLater)

        self.server_thread.start()


    def stop_server(self):
        if self.server_worker:
            self.stop_button.setEnabled(False)
            self.server_worker.request_stop()


    def send_console_command(self):
        if self.server_worker:
            command = self.console_input.text()
            if command:
                self.console_input.clear()
                self.server_worker.send_console(command)


    def update_server_status(self, status):
        self.status_bar.showMessage(status)
        self.console_input.setEnabled(status == "Server running")
        self.stop_button.setEnabled(status == "Server running")



    def show_server_error(self, message):
        self.console.appendPlainText(f"Error: {message}")
        QMessageBox.critical(self, "Server Error", message)


    def server_finished(self, exit_code):
        self.status_bar.showMessage("Stopped" if exit_code == 0 else "Server stopped with an error")
        self.server_thread.quit()


    def profile_thread_finished(self):
        thread = self.profile_thread
        self.profile_thread = None
        self.profile_worker = None
        if thread:
            thread.deleteLater()
        self.close_when_workers_finished()


    def server_thread_finished(self):
        thread = self.server_thread
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.console_input.setEnabled(False)
        self.profile_combo.setEnabled(True)
        self.server_thread = None
        self.server_worker = None
        if thread:
            thread.deleteLater()
        self.close_when_workers_finished()


    def close_when_workers_finished(self):
        if (getattr(self, "_closing", False) and self.server_thread is None and self.profile_thread is None):
            self._allow_close = True
            self.close()


    # Override closeEvent to handle graceful shutdown
    def closeEvent(self, event):
        if getattr(self, "_allow_close", False):
            event.accept()
            return

        if self.server_thread is not None or self.profile_thread is not None:
            self._closing = True
            event.ignore()
            if self.server_thread is not None:
                self.stop_server()
            return

        event.accept()

