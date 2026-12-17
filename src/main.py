from pathlib import Path
from PySide6.QtWidgets import QApplication
from gui.main_window import MainWindow


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "server_config.json"


def main():
    app = QApplication([])
    window = MainWindow(CONFIG_PATH)
    window.show()
    return app.exec()


if __name__ == "__main__":
    main()