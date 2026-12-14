from pathlib import Path
from PySide6.QtWidgets import QApplication, QMessageBox

from config import ServerConfig
from errors import ConfigurationError
from gui.main_window import MainWindow


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "server_config.json"


def main():
    app = QApplication([])

    try:
        config = ServerConfig.load_from_json(CONFIG_PATH)
    except ConfigurationError as exc:
        QMessageBox.critical(None, "Configuration Error", str(exc))
        return 2

    window = MainWindow(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    main()