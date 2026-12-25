import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Iterable


class InstallTracker:

    def __init__(self, manifest_path: Path):
        self.manifest_path = manifest_path

    def set_file_installed(self, path: str | Path, revision: str):
        path = str(path)
        entry = {"path": path, "revision": revision}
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
        entry = {
            "path": str(path),
            "revision": revision,
            "additional_files": [str(file) for file in additional_files],
            "phase": phase,
        }
        self._set_entry("artifacts", "world", entry)

    def set_server_jar_installed(self, path: str | Path, revision: str):
        entry = {"path": str(path), "revision": revision}
        self._set_entry("artifacts", "server.jar", entry)

    def get_file_installed(self, path: str | Path, revision: str) -> bool:
        path = str(path)
        entry = self._get_entry("files", path)
        if entry.get("revision") != revision:
            return False
        target = Path(path)
        return target.is_file()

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
        afiles = entry.get("additional_files")
        if not afiles or any(not Path(file).is_file() for file in afiles):
            return False
        path = entry.get("path")
        if not path:
            return False
        path = Path(path)
        return path.is_dir() and any(path.iterdir())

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
