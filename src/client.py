import requests
import zipfile
import secrets
import threading
import shutil


class SyncClient:
    def __init__(self, token, config):
        self.config = config
        self.api = self.config.api_url
        self.profile = self.config.profile
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"
        self.s.headers["X-Session"] = secrets.token_urlsafe(12)
        self._hb = None
        self._stop = threading.Event()
        self.lock_acquired = False


    def acquire_lock(self):
        r = self.s.post(f"{self.api}/p/{self.profile}/lock", json={})
        if r.status_code == 409:
            raise RuntimeError(f"World is in use by {r.json().get('holder')}")
        r.raise_for_status()
        self._stop.clear()
        self._hb = threading.Thread(target=self._heartbeat, daemon=True)
        self._hb.start()
        self.lock_acquired = True


    def whoami(self):
        r = self.s.get(f"{self.api}/me", timeout=10)
        r.raise_for_status()
        return r.json()


    def _heartbeat(self):
        while not self._stop.wait(self.config.lease_heartbeat):
            try:
                self.s.post(f"{self.api}/heartbeat", timeout=10)
            except requests.RequestException:
                pass


    def release_lock(self):
        self._stop.set()
        self.s.post(f"{self.api}/p/{self.profile}/release")
        self.lock_acquired = False


    def download_world(self, world_dir):
        info = self.s.get(f"{self.api}/p/{self.profile}/latest").json()
        if not info.get("key"):
            return

        tmp = world_dir.parent / "world_download.zip"
        staging = world_dir.parent / "world_staging"
        old_world = world_dir.parent / "world_old"

        if staging.exists():
            shutil.rmtree(staging)
        if old_world.exists():
            shutil.rmtree(old_world)

        with requests.get(info["url"], stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)

        with zipfile.ZipFile(tmp) as z:
            z.extractall(staging)

        if world_dir.exists():
            world_dir.rename(old_world)
        staging.rename(world_dir)
        tmp.unlink()

    def upload_world(self, world_dir):
        zip_path = world_dir.parent / "world_upload.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for p in world_dir.rglob("*"):
                if p.is_file() and p.name != "session.lock":
                    z.write(p, p.relative_to(world_dir))
        up = self.s.get(f"{self.config.api_url}/p/{self.profile}/upload-url").json()
        with open(zip_path, "rb") as f:
            r = requests.put(up["url"], data=f, timeout=3600)
            r.raise_for_status()
        self.s.post(f"{self.api}/p/{self.profile}/commit", json={"key": up["key"]}).raise_for_status()
        zip_path.unlink()