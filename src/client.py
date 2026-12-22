import requests
import secrets
import threading
from config import ServerConfig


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

    def whoami(self) -> dict:
        r = self.s.get(f"{self.api}/me", timeout=10)
        r.raise_for_status()
        return r.json()

    def list_profiles(self) -> list[dict]:
        r = self.s.get(f"{self.api}/profiles", timeout=10)
        r.raise_for_status()
        data = r.json()
        return data.get("profiles") or []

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

    def get_profile(self) -> dict:
        r = self.s.get(f"{self.api}/profiles/{self.profile}/profile", timeout=10)
        r.raise_for_status()
        return r.json()

    def get_world_download(self) -> dict:
        r = self.s.get(f"{self.api}/profiles/{self.profile}/latest")
        r.raise_for_status()
        return r.json()

    def get_world_upload(self) -> dict:
        r = self.s.get(f"{self.api}/profiles/{self.profile}/upload-url")
        r.raise_for_status()
        return r.json()

    def commit_world(self, key):
        self.s.post(
            f"{self.api}/profiles/{self.profile}/commit", json={"key": key}
        ).raise_for_status()
