import requests
import secrets
import threading
from dataclasses import MISSING, dataclass, fields
from typing import Union, get_args, get_origin, get_type_hints
from config import ServerConfig


# Recursively check that values are the correct data type
def _coerce(value: object, hint: object, path: str) -> object:
    origin = get_origin(hint)

    if origin is Union:
        for arm in get_args(hint):
            try:
                return _coerce(value, arm, path)
            except ValueError:
                continue
        raise ValueError(f"{path}: expected {hint}, got {type(value).__name__}")

    if origin is list:
        if not isinstance(value, list):
            raise ValueError(f"{path}: expected list, got {type(value).__name__}")
        item_type = get_args(hint)[0]
        return [_coerce(v, item_type, f"{path}[{i}]") for i, v in enumerate(value)]

    if origin is dict:
        if not isinstance(value, dict):
            raise ValueError(f"{path}: expected dict, got {type(value).__name__}")
        key_type, val_type = get_args(hint)
        res = {}
        for k, v in value.items():
            key = _coerce(k, key_type, f"{path} key {k!r}")
            val = _coerce(v, val_type, f"{path}[{k!r}]")
            res[key] = val
        return res

    if isinstance(hint, type):
        if issubclass(hint, ApiResponse):
            return hint.from_response(value)
        if isinstance(value, hint):
            return value
        raise ValueError(
            f"{path}: expected {hint.__name__}, got {type(value).__name__}"
        )

    raise TypeError(f"{path}: unsupported type {hint!r}")


@dataclass(frozen=True)
class ApiResponse:
    @classmethod
    def from_response(cls, raw: object):
        if not isinstance(raw, dict):
            raise ValueError(f"{cls.__name__} response must be a JSON object")
        hints = get_type_hints(cls)
        kwargs = {}
        for f in fields(cls):
            if f.name not in raw:
                if f.default is MISSING and f.default_factory is MISSING:
                    raise ValueError(f"{cls.__name__}: missing field {f.name!r}")
                continue
            path = f"{cls.__name__}.{f.name}"
            kwargs[f.name] = _coerce(raw[f.name], hints[f.name], path)
        return cls(**kwargs)


@dataclass(frozen=True)
class Whoami(ApiResponse):
    id: str
    name: str
    session: str


@dataclass(frozen=True)
class ProfileSummary(ApiResponse):
    version: int
    name: str
    type: str
    mc_version: str
    java_version: str


@dataclass(frozen=True)
class Profiles(ApiResponse):
    profiles: list[ProfileSummary]


@dataclass(frozen=True)
class ProfileServer(ApiResponse):
    type: str
    mc_version: str
    java_version: str
    jre_urls: dict[str, str]
    server_url: str


@dataclass(frozen=True)
class ProfileFile(ApiResponse):
    path: str
    sha256: str
    url: str


@dataclass(frozen=True)
class Profile(ApiResponse):
    version: int
    server: ProfileServer
    files: list[ProfileFile]
    properties: dict[str, str]


@dataclass(frozen=True)
class WorldDownload(ApiResponse):
    key: str | None = None
    ts: int | None = None
    by: str | None = None
    url: str | None = None


@dataclass(frozen=True)
class WorldUpload(ApiResponse):
    key: str
    url: str


class SyncClient:
    def __init__(self, token: str, config: ServerConfig):
        self.config = config
        self.api = self.config.api_url
        self.profile = self.config.profile
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"
        self.s.headers["X-Session"] = secrets.token_urlsafe(12)
        self._hb = None
        self._stop = threading.Event()
        self.lease_lost = threading.Event()
        self.lock_acquired = False

    def acquire_lock(self):
        r = self.s.post(
            f"{self.api}/profiles/{self.profile}/lock",
            json={"ttl": self.config.lease_ttl},
        )
        if r.status_code == 409:
            raise RuntimeError(f"World is already hosted by {r.json().get('holder')}")
        r.raise_for_status()
        self._stop.clear()
        self.lease_lost.clear()
        self.lock_acquired = True
        self._hb = threading.Thread(target=self._heartbeat, daemon=True)
        self._hb.start()

    def whoami(self) -> Whoami:
        r = self.s.get(f"{self.api}/me", timeout=10)
        r.raise_for_status()
        return Whoami.from_response(r.json())

    def list_profiles(self) -> Profiles:
        r = self.s.get(f"{self.api}/profiles", timeout=10)
        r.raise_for_status()
        return Profiles.from_response(r.json())

    def _heartbeat(self):
        while not self._stop.wait(self.config.lease_heartbeat):
            try:
                r = self.s.post(
                    f"{self.api}/profiles/{self.profile}/heartbeat", timeout=10
                )
                r.raise_for_status()
            except requests.RequestException:
                self.lock_acquired = False
                self._stop.set()
                self.lease_lost.set()

    def release_lock(self):
        self._stop.set()
        if self._hb and self._hb is not threading.current_thread():
            self._hb.join()
        if self.lock_acquired:
            try:
                self.s.post(f"{self.api}/profiles/{self.profile}/release", timeout=10)
            finally:
                self.lock_acquired = False

    def get_profile(self) -> Profile:
        r = self.s.get(f"{self.api}/profiles/{self.profile}/profile", timeout=10)
        r.raise_for_status()
        return Profile.from_response(r.json())

    def get_world_download(self) -> WorldDownload:
        r = self.s.get(f"{self.api}/profiles/{self.profile}/latest")
        r.raise_for_status()
        return WorldDownload.from_response(r.json())

    def get_world_upload(self) -> WorldUpload:
        r = self.s.get(f"{self.api}/profiles/{self.profile}/upload-url")
        r.raise_for_status()
        return WorldUpload.from_response(r.json())

    def commit_world(self, key):
        self.s.post(
            f"{self.api}/profiles/{self.profile}/commit", json={"key": key}
        ).raise_for_status()
