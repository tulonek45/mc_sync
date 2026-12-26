import hashlib
import json
import os
import stat
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from config import ServerConfig


def _is_str(val) -> bool:
    return isinstance(val, str)


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    if not all(isinstance(key, str) for key in value):
        return {}
    return value


@dataclass
class InstallRecord:
    path: str
    revision: str
    sha256: str
    installed_at: str | None = None
    updated_at: str | None = None

    @classmethod
    def from_dict(cls, raw: object) -> "InstallRecord | None":
        fields = _mapping(raw)
        path = fields.get("path")
        revision = fields.get("revision")
        sha256 = fields.get("sha256")
        if not (_is_str(path) and _is_str(revision) and _is_str(sha256)):
            return None
        return cls(
            path=path,
            revision=revision,
            sha256=sha256,
            installed_at=fields.get("installed_at"),
            updated_at=fields.get("updated_at"),
        )


@dataclass
class WorldRecord(InstallRecord):
    phase: str | None = None
    files: list[str] | None = None

    @classmethod
    def from_dict(cls, raw: object) -> "WorldRecord | None":
        base = super().from_dict(raw)
        if not base:
            return None
        fields = _mapping(raw)
        files = fields.get("files")
        if not isinstance(files, list) or any(not _is_str(fname) for fname in files):
            files = None
        return cls(
            path=base.path,
            revision=base.revision,
            sha256=base.sha256,
            installed_at=base.installed_at,
            updated_at=base.updated_at,
            files=files,
            phase=fields.get("phase"),
        )


@dataclass
class Manifest:
    profiles: dict[str, dict[str, InstallRecord | WorldRecord]] = field(
        default_factory=dict
    )
    runtimes: dict[str, InstallRecord] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: object) -> "Manifest":
        document = _mapping(raw)
        profiles = {}
        for profile_name, raw_artifacts in _mapping(document.get("profiles")).items():
            artifacts = {}
            for key, value in _mapping(raw_artifacts).items():
                rtype = WorldRecord if key == "world" else InstallRecord
                artifacts[key] = rtype.from_dict(value)
            profiles[profile_name] = artifacts
        runtimes = {}
        for runtime_name, raw_record in _mapping(document.get("runtimes")).items():
            runtimes[runtime_name] = InstallRecord.from_dict(raw_record)
        return cls(profiles=profiles, runtimes=runtimes)

    @classmethod
    def load_from_json(cls, path: Path) -> "Manifest":
        if not path.is_file():
            return Manifest()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return Manifest()
        return Manifest.from_dict(raw)

    def save_to_json(self, path: Path) -> Path:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(asdict(self), indent=4), encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"Failed to save manifest to '{path}': {exc}") from exc
        return path


class InstallTracker:
    def __init__(self, config: ServerConfig):
        self.manifest_path = config.installed_manifest
        self.world_dir = config.world_dir
        self.server_dir = config.server_dir
        self.profile_name = config.profile
        self.manifest = Manifest.load_from_json(self.manifest_path)

    def _profile_artifacts(self) -> dict[str, InstallRecord | WorldRecord]:
        return self.manifest.profiles.setdefault(self.profile_name, {})

    def _world_record(self) -> WorldRecord | None:
        record = self._profile_artifacts().get("world")
        return record if isinstance(record, WorldRecord) else None

    def _runtimes(self) -> dict[str, InstallRecord]:
        return self.manifest.runtimes

    def _install_record(self, path: str | Path, revision: str) -> InstallRecord:
        target = Path(path)
        if target.is_file():
            sha256 = self._file_fingerprint(target)
        else:
            sha256 = self._directory_fingerprint(target)
        record = InstallRecord(
            path=str(path),
            revision=revision,
            sha256=sha256,
        )
        self._touch(record)
        return record

    def set_file_installed(self, path: str | Path, revision: str):
        self._profile_artifacts()[str(path)] = self._install_record(path, revision)
        self.save_manifest()

    def set_server_jar_installed(self, path: str | Path, revision: str):
        self._profile_artifacts()["server.jar"] = self._install_record(path, revision)
        self.save_manifest()

    def set_java_installed(self, path: str | Path, revision: str):
        self._runtimes()[f"java-{revision}"] = self._install_record(path, revision)
        self.save_manifest()

    def _set_world_installed(self, revision: str, phase: str):
        record = WorldRecord(
            path=str(self.world_dir),
            revision=revision,
            sha256=self._world_fingerprint(),
            files=self._world_files(),
            phase=phase,
        )
        self._touch(record)
        self._profile_artifacts()["world"] = record
        self.save_manifest()

    def set_world_downloaded(self, revision: str):
        self._set_world_installed(revision, "downloaded")

    def set_world_uploaded(self, revision: str):
        self._set_world_installed(revision, "uploaded")

    def _get_profile_record_installed(self, key: str, revision: str) -> bool:
        record = self._profile_artifacts().get(key)
        if record is None or record.revision != revision:
            return False
        target = Path(record.path)
        if target.is_file():
            return self._file_fingerprint(target) == record.sha256
        else:
            return self._directory_fingerprint(target) == record.sha256

    def get_file_installed(self, path: str | Path, revision: str) -> bool:
        return self._get_profile_record_installed(str(path), revision)

    def get_server_jar_installed(self, revision: str) -> bool:
        return self._get_profile_record_installed("server.jar", revision)

    def get_java_installed(self, revision: str) -> bool:
        record = self._runtimes().get(f"java-{revision}")
        if record is None or record.revision != revision:
            return False
        target = Path(record.path)
        return target.is_dir() and self._directory_fingerprint(target) == record.sha256

    def get_world_installed(self, revision: str) -> bool:
        record = self._world_record()
        if record is None or record.revision != revision:
            return False
        return self._world_fingerprint() == record.sha256

    def world_missing_files(self) -> bool:
        record = self._world_record()
        if record is None or record.files is None:
            return True
        current = set(self._world_files())
        return any(item not in current for item in record.files)

    @staticmethod
    def _update_digest(digest: hashlib.sha256, record: list[object]) -> None:
        encoded = json.dumps(record, separators=(",", ":"), ensure_ascii=True).encode(
            "ascii"
        )
        digest.update(encoded)
        digest.update(b"\0")

    def _all_world_files(self) -> list[tuple[str, Path]]:
        world_dir = self.world_dir
        server_dir = self.server_dir
        entries = []
        items = list(world_dir.rglob("*")) + list(server_dir.rglob("*.json"))
        for item in items:
            if item.name == "session.lock" or item.name.startswith("."):
                continue
            rel = item.relative_to(server_dir).as_posix()
            entries.append((rel, item))
        entries.sort(key=lambda pair: pair[0])
        return entries

    def _world_fingerprint(self) -> str:
        digest = hashlib.sha256()
        for label, item in self._all_world_files():
            info = item.lstat()
            record: list[object] = [
                label,
                stat.S_IFMT(info.st_mode),
                stat.S_IMODE(info.st_mode),
            ]
            if stat.S_ISLNK(info.st_mode):
                record.append(os.readlink(item))
            elif stat.S_ISREG(info.st_mode):
                record.append(self._file_fingerprint(item))
            self._update_digest(digest, record)
        return digest.hexdigest()

    def _world_files(self) -> list[str]:
        files = [label for label, _ in self._all_world_files()]
        return sorted(files)

    @staticmethod
    def _file_fingerprint(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @classmethod
    def _directory_fingerprint(cls, path: Path) -> str:
        digest = hashlib.sha256()
        items = sorted(path.rglob("*"), key=lambda p: p.relative_to(path).as_posix())
        for item in items:
            info = item.lstat()
            record: list[object] = [
                item.relative_to(path).as_posix(),
                stat.S_IFMT(info.st_mode),
                stat.S_IMODE(info.st_mode),
            ]
            if stat.S_ISLNK(info.st_mode):
                record.append(os.readlink(item))
            elif stat.S_ISREG(info.st_mode):
                record.append(cls._file_fingerprint(item))
            cls._update_digest(digest, record)
        return digest.hexdigest()

    @staticmethod
    def _touch(record: InstallRecord | WorldRecord):
        now = datetime.now(timezone.utc).isoformat()
        if record.installed_at is None:
            record.installed_at = now
        record.updated_at = now

    def save_manifest(self):
        self.manifest.save_to_json(self.manifest_path)
