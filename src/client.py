import requests
import zipfile
import time
import secrets
import threading

from pathlib import Path
from config import ServerConfig

class SyncClient:
    def __init__(self, token: str, config: ServerConfig):
        self.config = config
        self.profile = self.config.profile
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"
        self.s.headers["X-Session"] = secrets.token_urlsafe(12)
        self._hb = None
        self._stop = threading.Event()


    def acquire_lock(self):
        r = self.s.post(f"{self.config.api_url}/p/{self.profile}/lock", json={})
        if r.status_code == 409:
            raise RuntimeError(f"World is in use by {r.json().get('holder')}")
        r.raise_for_status()
        self._stop.clear()
        self._hb = threading.Thread(target=self._heartbeat, daemon=True)
        self._hb.start()


    def _heartbeat(self):
        while not self._stop.wait(self.config.lease_heartbeat):
            try:
                self.s.post(f"{self.config.api_url}/heartbeat", timeout=10)
            except requests.RequestException:
                pass


    def release_lock(self):
        self._stop.set()
        self.s.post(f"{self.config.api_url}/p/{self.profile}/release")


    def download_world(self, world_dir: Path):
        info = self.s.get(f"{self.config.api_url}/p/{self.profile}/latest").json()
        if not info.get("key"):
            print("No world in cloud yet.")
            return
        tmp = world_dir.parent / "world_download.zip"
        with requests.get(info["url"], stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        staging = world_dir.parent / "world_staging"
        with zipfile.ZipFile(tmp) as z:
            z.extractall(staging)
        if world_dir.exists():
            world_dir.rename(world_dir.parent / "world_old")
        staging.rename(world_dir)
        tmp.unlink()

    def upload_world(self, world_dir: Path):
        zip_path = world_dir.parent / "world_upload.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for p in world_dir.rglob("*"):
                if p.is_file() and p.name != "session.lock":
                    z.write(p, p.relative_to(world_dir))
        up = self.s.post(f"{self.config.api_url}/p/{self.profile}/upload-url").json()
        with open(zip_path, "rb") as f:
            r = requests.put(up["url"], data=f, timeout=3600)   # no auth header on presigned URL
            r.raise_for_status()
        self.s.post(f"{self.config.api_url}/commit", json={"key": up["key"]}).raise_for_status()
        zip_path.unlink()