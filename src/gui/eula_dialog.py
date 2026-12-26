import html
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)


class EulaDialog(QDialog):
    def __init__(self, file_contents: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Minecraft EULA")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "The server cannot start until you review and accept the Minecraft EULA."
            )
        )

        eula_url = re.search(r"https?://[^\s<>()]+", file_contents)
        if eula_url:
            url = eula_url.group().rstrip(".,;:!?]\"'")
            link = QLabel(
                f'<a href="{html.escape(url, quote=True)}">Read the Minecraft EULA</a>'
            )
            link.setTextFormat(Qt.TextFormat.RichText)
            link.setOpenExternalLinks(True)
            layout.addWidget(link)

        contents = QPlainTextEdit()
        contents.setReadOnly(True)
        contents.setPlainText(file_contents)
        contents.setMaximumHeight(220)
        layout.addWidget(contents)

        self.accept_checkbox = QCheckBox("I have read and agree to the Minecraft EULA.")
        layout.addWidget(self.accept_checkbox)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Accept EULA")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Decline")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.accept_checkbox.toggled.connect(
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
