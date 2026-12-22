from PySide6.QtWidgets import QTextEdit, QLineEdit, QWidget
from PySide6.QtGui import QTextCursor, QKeyEvent
from PySide6.QtCore import Qt


class ConsoleOutput(QTextEdit):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setPlaceholderText("Server console output")
        self.setReadOnly(True)

    def append_text(self, text: str):
        scrollbar = self.verticalScrollBar()
        at_bottom = scrollbar.value() >= (scrollbar.maximum() - 4)

        doc = self.document()
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        has_existing = doc.characterCount() > 1
        if has_existing:
            cursor.insertBlock()

        cursor.insertText(text)

        start_block_number = cursor.blockNumber()
        end_block_number = cursor.blockNumber()
        block = doc.findBlockByNumber(start_block_number)
        while block.isValid() and block.blockNumber() <= end_block_number:
            block_cursor = QTextCursor(block)
            block_format = block.blockFormat()
            if block.blockNumber() > start_block_number or has_existing:
                previous_block = block.previous()
                follows_command = (
                    previous_block.isValid() and previous_block.text().startswith("> ")
                )
                block_format.setTopMargin(0.0 if follows_command else 8.0)

            block_cursor.setBlockFormat(block_format)
            block = block.next()

        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    def clear_console(self):
        self.clear()


class ConsoleInput(QLineEdit):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setPlaceholderText("Enter server command")
        self._history: list[str] = []
        self._history_index = 0
        self._history_draft = ""

    def add_to_history(self, command: str):
        if not self._history or self._history[-1] != command:
            self._history.append(command)
        self._history_index = len(self._history)
        self._history_draft = ""

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Up and self._history:
            if self._history_index == len(self._history):
                self._history_draft = self.text()
            self._history_index = max(0, self._history_index - 1)
            self.setText(self._history[self._history_index])
            self.setCursorPosition(len(self.text()))
            event.accept()
            return

        if event.key() == Qt.Key.Key_Down and self._history:
            if self._history_index < len(self._history) - 1:
                self._history_index += 1
                self.setText(self._history[self._history_index])
            elif self._history_index < len(self._history):
                self._history_index = len(self._history)
                self.setText(self._history_draft)
            self.setCursorPosition(len(self.text()))
            event.accept()
            return

        super().keyPressEvent(event)

    def setEnabled(self, arg__1):
        if arg__1 == False:
            self.clear()
        return super().setEnabled(arg__1)
