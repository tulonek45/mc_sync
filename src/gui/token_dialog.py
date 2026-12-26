from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)


class TokenDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, is_initial: bool = False):
        super().__init__(parent)
        self.setWindowTitle("API token required" if is_initial else "Update API token")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        prompt_text = (
            "Enter your API token to continue:"
            if is_initial
            else "Enter a new API token:"
        )
        layout.addWidget(QLabel(prompt_text))
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("Paste your token here...")
        layout.addWidget(self.token_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate_and_accept(self):
        if not self.token_input.text().strip():
            QMessageBox.warning(self, "Invalid Token", "Token cannot be empty.")
            return
        self.accept()

    def get_token_value(self):
        return self.token_input.text().strip()
