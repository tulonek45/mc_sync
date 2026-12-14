from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QMainWindow, QPlainTextEdit, QStatusBar, QVBoxLayout, QWidget


class MainWindow(QMainWindow):
    def __init__(self, config):
        super().__init__()
        self.config = config

        self.setWindowTitle("MC Sync")
        self.resize(900, 600)

        central = QWidget()
        layout = QVBoxLayout(central)

        self.profile_label = QLabel(f"Profile: {config.profile}")
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setPlaceholderText("Server console output")

        layout.addWidget(self.profile_label)
        layout.addWidget(self.console)
        self.setCentralWidget(central)

