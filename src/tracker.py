import hashlib
import json
import os
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Iterable


class InstallTracker:

    def __init__(self, manifest_path: Path):
        self.manifest_path = manifest_path

    def set_file_installed(self, path: str | Path, revision: str):
        target = Path(path)
        path = str(target)
        entry = {
            "path": path,
            "revision": revision,
            "sha256": self._file_fingerprint(target),
        }
        self._set_entry("files", path, entry)

    def set_java_installed(self, path: str | Path, revision: str):
        entry = {"path": str(path), "revision": revision}
        self._set_entry("artifacts", "java", entry)

    def set_world_installed(
        self,
        path: str | Path,
        revision: str,
        additional_files: Iterable[str | Path],
        phase: str,
    ):
        target = Path(path)
        path = str(target)
        entry = {
            "path": path,
            "revision": revision,
            "sha256": self._world_fingerprint(target),
            "inventory": self._world_inventory(target),
            "additional_files": [
                {"file": str(file), "sha256": self._file_fingerprint(Path(file))}
                for file in additional_files
            ],
            "phase": phase,
        }
        self._set_entry("artifacts", "world", entry)

    def set_world_inventory(self, path: str | Path):
        target = Path(path)
        path = str(target)
        entry = {"path": path, "inventory": self._world_inventory(target)}
        self._set_entry("artifacts", "world", entry)

    def set_server_jar_installed(self, path: str | Path, revision: str):
        entry = {"path": str(path), "revision": revision}
        self._set_entry("artifacts", "server.jar", entry)

    def get_file_installed(self, path: str | Path, revision: str) -> bool:
        path = str(path)
        entry = self._get_entry("files", path)
        if entry.get("revision") != revision:
            return False
        if self.get_file_tampered(path, revision):
            return False
        return True

    def get_file_tampered(self, path: str | Path, revision: str) -> bool:
        path = str(path)
        target = Path(path)
        entry = self._get_entry("files", path)
        if entry.get("revision") != revision:
            return False
        if not target.is_file():
            return True
        return self._file_fingerprint(target) != entry.get("sha256")

    def get_java_installed(self, revision: str) -> bool:
        entry = self._get_entry("artifacts", "java")
        if entry.get("revision") != revision:
            return False
        path = entry.get("path")
        if not path:
            return False
        return Path(path).is_file()

    def get_world_installed(self, revision: str) -> bool:
        entry = self._get_entry("artifacts", "world")
        if entry.get("revision") != revision:
            return False
        if self.get_world_tampered(revision):
            return False
        return True

    def get_world_tampered(self, revision: str) -> bool:
        entry = self._get_entry("artifacts", "world")
        path = entry.get("path")
        if not isinstance(path, str):
            return True
        path = Path(path)
        if revision != entry.get("revision"):
            return False
        if self._world_fingerprint(path) != entry.get("sha256"):
            return True
        additional_files = entry.get("additional_files")
        if not isinstance(additional_files, list):
            return True
        for afile in additional_files:
            if not isinstance(afile, dict):
                return True
            file = afile.get("file")
            if not isinstance(file, str):
                return True
            file = Path(file)
            if not file.is_file():
                return True
            expected = afile.get("sha256")
            if self._file_fingerprint(Path(file)) != expected:
                return True
        return False

    def world_missing_files(self) -> bool:
        entry = self._get_entry("artifacts", "world")
        path = entry.get("path")
        inventory = entry.get("inventory")
        if not isinstance(path, str) or not isinstance(inventory, list):
            return True
        world_dir = Path(path)
        current = set(self._world_inventory(world_dir))
        return any(item not in current for item in inventory)

    @staticmethod
    def _world_fingerprint(path: Path) -> str:
        digest = hashlib.sha256()
        if path.is_symlink():
            digest.update(b"symlink\0")
            digest.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
            return digest.hexdigest()
        if not path.is_dir():
            digest.update(b"missing-or-not-directory")
            return digest.hexdigest()

        items = sorted(path.rglob("*"), key=lambda p: p.relative_to(path).as_posix())
        for item in items:
            if item.name == "session.lock":
                continue
            info = item.lstat()
            record = [
                item.relative_to(path).as_posix(),
                stat.S_IFMT(info.st_mode),
                stat.S_IMODE(info.st_mode),
            ]
            if stat.S_ISLNK(info.st_mode):
                record.append(os.readlink(item))
            elif stat.S_ISREG(info.st_mode):
                file_digest = hashlib.sha256()
                with item.open("rb") as file:
                    for chunk in iter(lambda: file.read(1024 * 1024), b""):
                        file_digest.update(chunk)
                record.append(file_digest.hexdigest())
            digest.update(
                json.dumps(record, separators=(",", ":"), ensure_ascii=True).encode(
                    "ascii"
                )
            )
            digest.update(b"\0")
        return digest.hexdigest()

    @staticmethod
    def _world_inventory(path: Path) -> list[str]:
        if not path.is_dir() or path.is_symlink():
            return []
        return sorted(
            item.relative_to(path).as_posix()
            for item in path.rglob("*")
            if not item.name.startswith(".")
            if item.name != "session.lock"
        )

    @staticmethod
    def _file_fingerprint(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def get_server_jar_installed(self, revision: str) -> bool:
        entry = self._get_entry("artifacts", "server.jar")
        if entry.get("revision") != revision:
            return False
        path = entry.get("path")
        if not path:
            return False
        return Path(path).is_file()

    def _set_entry(self, section: str, target: str, values: dict[str, object]):
        data = self._load_manifest()
        data.setdefault(section, {})
        existing = data[section].get(target)
        entry = existing.copy() if isinstance(existing, dict) else {}
        entry.update(values)
        entry.setdefault("installed_at", datetime.now(timezone.utc).isoformat())
        entry["updated_at"] = datetime.now(timezone.utc).isoformat()
        if section == "files":
            entry["path"] = target
        data[section][target] = entry
        self._save_installed_manifest(data)

    def _get_entry(self, section: str, target: str) -> dict:
        data = self._load_manifest()
        entry = data.get(section, {}).get(target)
        return entry if isinstance(entry, dict) else {}

    def _load_manifest(self) -> dict[str, object]:
        empty = {"artifacts": {}, "files": {}}
        if not self.manifest_path.is_file():
            return empty
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return empty
        if not isinstance(data, dict):
            return empty
        data.setdefault("artifacts", {})
        data.setdefault("files", {})
        return data

    def _save_installed_manifest(self, data: dict[str, object]):
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=self.manifest_path.parent,
            prefix=f".{self.manifest_path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.manifest_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
