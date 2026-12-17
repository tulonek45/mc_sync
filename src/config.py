import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from errors import ConfigurationError
import os
import sys


_RAM_RE = re.compile(r"^\d+(?:\.\d+)?\s*[mM]$")


def _parse_ram(value: str, field_name: str) -> float:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"{field_name} must be a non-empty size string like '1024M'.")
    match = _RAM_RE.match(value.strip())
    if not match:
        raise ConfigurationError(f"{field_name} has invalid format {value!r}; expected something like '1024M'.")
    amount = float(match.group(0)[:-1].strip())
    if amount <= 0:
        raise ConfigurationError(f"{field_name} must be greater than 0.")
    return amount


def default_data_dir() -> Path:
    platform = sys.platform
    if platform == "win32":
        return Path.home() / "AppData" / "Local"
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    raise ConfigurationError(f"Unsupported platform: {platform}")


def expand_path(value: str | Path) -> Path:
    macros = { 
        "${DATA_DIR}": str(default_data_dir())
    }
    s = str(value)
    for macro, replacement in macros.items():
        s = s.replace(macro, replacement)
    s = os.path.expandvars(str(s))
    return Path(s).expanduser().resolve()


DEFAULT_CONFIG_PATH = expand_path("${DATA_DIR}") / "McSync" / "server_config.json"


@dataclass
class ProfileConfig:
    name: str = None
    type: str = None
    java_version: str = None
    mc_version: str = None

    jre_dir: Path = "${DATA_DIR}/McSync/runtimes"
    world_name: str = "world"
    jar_name: str = "server.jar"
    min_ram: str = "1024M"
    max_ram: str = "4096M"
    jvm_args: list[str] = field(default_factory=list)
    server_args: list[str] = field(default_factory=lambda: ["nogui"])


    @property
    def jre_path(self) -> Path:
        return self.jre_dir / f"java-{self.java_version}" / "bin" / "java"
    

    def __post_init__(self):
        self.jre_dir = expand_path(self.jre_dir)
        self.validate()


    def validate(self):
        if not self.name or not str(self.name).strip():
            raise ConfigurationError("name must be a non-empty string")
        if not self.type or not str(self.type).strip():
            raise ConfigurationError("type must be a non-empty string")
        if not self.java_version or not str(self.java_version).strip():
            raise ConfigurationError("java_version must be a non-empty string")
        if not self.mc_version or not str(self.mc_version).strip():
            raise ConfigurationError("mc_version must be a non-empty string")
        if not self.jre_dir or not isinstance(self.jre_dir, Path):
            raise ConfigurationError("jre_dir must be a proper path")
        if not self.world_name or not str(self.world_name).strip():
            raise ConfigurationError("world_name must be a non-empty string")
        if not self.jar_name or not str(self.jar_name).strip():
            raise ConfigurationError("jar_name must be a non-empty string")
        if not str(self.jre_path).strip():
            raise ConfigurationError("jre_path must be specified")
        if not isinstance(self.jvm_args, list) or not all(isinstance(a, str) for a in self.jvm_args):
            raise ConfigurationError("jvm_args must be a list of strings")
        if not isinstance(self.server_args, list) or not all(isinstance(a, str) for a in self.server_args):
            raise ConfigurationError("server_args must be a list of strings")
        if _parse_ram(self.min_ram, "min_ram") > _parse_ram(self.max_ram, "max_ram"):
            raise ConfigurationError("min_ram cannot be greater than max_ram")


@dataclass
class BaseConfig:
    prod_env: bool = False
    prod_api: str = "https://mcsync.kasper-tulonen.workers.dev"
    test_api: str = "https://mcsync-e2e.kasper-tulonen.workers.dev"
    data_path: Path = Path("${DATA_DIR}") / "McSync"
    lease_ttl: int = 300
    lease_heartbeat: int = 290
    startup_timeout_s: int = 120
    save_timeout_s: int = 120
    stop_timeout_s: int = 120


@dataclass
class ServerConfig(BaseConfig):
    profile: str = None
    profiles: dict[str, ProfileConfig | None] = field(default_factory=dict)


    @property
    def api_url(self) -> str:
        return self.prod_api if self.prod_env else self.test_api


    @property
    def server_path(self) -> Path:
        if not self.profile:
            raise ConfigurationError("No profile selected")
        return self.data_path / self.profile
    

    def __post_init__(self):
        self.data_path = expand_path(self.data_path)
        self.validate()


    def __getattr__(self, name: str):
        return getattr(self.profiles[self.profile], name)


    def add_profiles(self, profiles: list[ProfileConfig]):
        for profile in profiles:
            if profile.name in self.profiles:
                continue
            self.profiles[profile.name] = profile
        if not self.profile:
            self.profile = profiles[0].name


    def switch_profile(self, name: str):
        if name not in self.profiles:
            raise ConfigurationError(f"Profile '{name}' does not exist")
        profile = self.profiles[name]
        if profile is not None:
            profile.validate()
        self.profile = name


    def to_dict(self) -> dict:
        payload = asdict(self)
        payload.pop("api_url", None)
        payload["data_path"] = str(self.data_path)
        for prof_data in payload.get("profiles", {}).values():
            if isinstance(prof_data, dict) and "jre_dir" in prof_data:
                prof_data["jre_dir"] = str(prof_data["jre_dir"])
        return payload


    def save_to_json(self, path: Path = DEFAULT_CONFIG_PATH) -> Path:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.to_dict(), indent=4), encoding="utf-8")
        except OSError as exc:
            raise ConfigurationError(f"Failed to save config to '{path}': {exc}") from exc
        return path


    @classmethod
    def load_from_json(cls, path: Path = DEFAULT_CONFIG_PATH) -> "ServerConfig":
        if not path.exists():
            cfg = cls()
            cfg.save_to_json(path)
            return cfg
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in data.items() if k in known} 
        profiles = data.get("profiles", {})
        data["profiles"] = {
            name: ProfileConfig(**profile_data) if profile_data is not None else None
            for name, profile_data in profiles.items()
        }
        cfg = cls(**data)
        return cfg


    def validate(self):
        if not self.api_url or not str(self.api_url):
            raise ConfigurationError("API URL cannot be empty")
        if not str(self.data_path).strip():
            raise ConfigurationError("data_path cannot be empty")
        if self.lease_ttl <= 0:
            raise ConfigurationError("lease_ttl must be greater than 0")
        if self.lease_heartbeat <= 0:
            raise ConfigurationError("lease_heartbeat must be greater than 0")
        if self.lease_heartbeat >= self.lease_ttl:
            raise ConfigurationError("lease_heartbeat must be less than lease_ttl")
        if self.startup_timeout_s <= 0:
            raise ConfigurationError("startup_timeout_s must be greater than 0")
        if self.save_timeout_s <= 0:
            raise ConfigurationError("save_timeout_s must be greater than 0")
        if self.stop_timeout_s <= 0:
            raise ConfigurationError("stop_timeout_s must be greater than 0")
        if self.profile is not None:
            if not isinstance(self.profile, str) or not self.profile.strip():
                raise ConfigurationError("profile must be a non-empty string when set")
            if self.profile not in self.profiles:
                raise ConfigurationError(f"Selected profile '{self.profile}' does not exist")
            active = self.profiles[self.profile]
            if active is not None:
                active.validate()

        
