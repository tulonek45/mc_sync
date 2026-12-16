import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from errors import ConfigurationError
import os
import sys


_RAM_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([MGmg])$")


def _parse_ram_to_mb(value, field_name) -> float:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"{field_name} must be a non-empty size string like '2G' or '512M'.")
    match = _RAM_RE.match(value.strip())
    if not match:
        raise ConfigurationError(f"{field_name} has invalid format {value!r}; expected something like '1024M' or '1G'.")
    amount = float(match.group(1))
    unit = match.group(2).upper()
    if amount <= 0:
        raise ConfigurationError(f"{field_name} must be greater than 0.")
    if unit == "M":
        return amount
    return amount * 1024.0


def default_data_dir():
    platform = sys.platform
    if platform == "win32":
        return Path.home() / "AppData" / "Local"
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path.home() / ".local" / "share"


def expand_path(value):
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
    jre_path: str
    world_name: str = "world"
    jar_name: str = "server.jar"
    min_ram: str = "1G"
    max_ram: str = "4G"
    jvm_args: list[str] = field(default_factory=list)
    server_args: list[str] = field(default_factory=lambda: ["nogui"])

    def __post_init__(self):
        self.jre_path = expand_path(self.jre_path)
        self.validate()


    def validate(self):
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
        min_mb = _parse_ram_to_mb(self.min_ram, "min_ram")
        max_mb = _parse_ram_to_mb(self.max_ram, "max_ram")
        if min_mb > max_mb:
            raise ConfigurationError(f"min_ram ({self.min_ram}) cannot exceed max_ram ({self.max_ram})")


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
    def api_url(self):
        return self.prod_api if self.prod_env else self.test_api


    @property
    def server_path(self):
        if not self.profile:
            raise ConfigurationError("No profile selected")
        return self.data_path / self.profile
    

    def __post_init__(self):
        self.data_path = expand_path(self.data_path)
        self.validate()


    def __getattr__(self, name):
        if name not in {profile_field.name for profile_field in fields(ProfileConfig)}:
            raise AttributeError(name)
        profile = self.__dict__.get("profile")
        profiles = self.__dict__.get("profiles", {})
        if not profile:
            raise ConfigurationError("No profile selected")
        if profile not in profiles:
            raise ConfigurationError(f"Selected profile '{profile}' does not exist")
        profile_config = profiles[profile]
        if profile_config is None:
            raise ConfigurationError(f"Profile '{profile}' has no local settings configured")
        return getattr(profile_config, name)


    def add_profile(self, name, profile):
        if name in self.profiles:
            return
        self.profiles[name] = profile
        if not self.profile:
            self.profile = name
        self.save_to_json()


    def switch_profile(self, name):
        if name not in self.profiles:
            raise ConfigurationError(f"Profile '{name}' does not exist")
        profile = self.profiles[name]
        if profile is not None:
            profile.validate()
        self.profile = name
        self.save_to_json()


    def to_dict(self) -> dict:
        payload = asdict(self)
        payload.pop("api_url", None)
        payload["data_path"] = str(self.data_path)
        for prof_data in payload.get("profiles", {}).values():
            if isinstance(prof_data, dict) and "jre_path" in prof_data:
                prof_data["jre_path"] = str(prof_data["jre_path"])
        return payload


    def save_to_json(self, path = DEFAULT_CONFIG_PATH):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self.to_dict(), indent=4), encoding="utf-8")
        except OSError as exc:
            raise ConfigurationError(f"Failed to save config to '{path}': {exc}") from exc
        return path


    @classmethod
    def load_from_json(cls, path = DEFAULT_CONFIG_PATH):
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

        
