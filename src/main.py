import sys
from pathlib import Path
from config import ServerConfig
from errors import ConfigurationError
from manager import ServerManager


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "server_config.json"


def main():
    try:
        config = ServerConfig.load_from_json(CONFIG_PATH)
        return ServerManager(config).run()
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    main()