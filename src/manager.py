import requests
import threading
import zipfile
from contextlib import ExitStack

from config import ServerConfig
from minecraft import MinecraftServer
from client import SyncClient
from credentials import get_token
from download_util import download_archive, download_file, platform_jre_key


class ServerManager:
    def __init__(self, config: ServerConfig, output_callback: callable = None, status_callback: callable = None, allow_downloads: bool = False):
        self.config = config
        self.world_dir = self.config.server_dir
        self.minecraft = MinecraftServer(self.config, output_callback)
        self.sync_client = SyncClient(token=get_token(), config=self.config)
        self.server_started = False
        self.status_callback = status_callback
        self.stop_requested = threading.Event()
        self.allow_downloads = allow_downloads
        self._profile_cache = None


    def _set_status(self, status: str):
        if self.status_callback:
            self.status_callback(status)


    def _wait_for_server(self):
        if not self.minecraft.process:
            raise RuntimeError("Minecraft server was not started.")
        while not self.stop_requested.is_set():
            if self.sync_client.lease_lost.is_set() and not self._acquire_lock():
                return
            if not self.minecraft.is_running():
                return
            self.sync_client.lease_lost.wait(timeout=1.0)


    def _shutdown(self):
        self._set_status("Stopping Minecraft...")
        was_ready = self.minecraft.ready_event.is_set()
        self.minecraft.stop(flush=was_ready)


    def _acquire_lock(self) -> bool:
        self._set_status("Acquiring server lock...")
        self.sync_client.acquire_lock()
        return self.sync_client.lock_acquired


    def _download_world(self):
        self._set_status("Downloading world...")
        download = self.sync_client.get_world_download()
        print(download)
        url = download.get("url")
        if url:
            download_archive(download["url"], self.config.world_dir)


    def _download_extra_files(self):
        profile = self._get_profile_data()
        files = profile.get("files")
        if len(files) == 0:
            return
        self._set_status("Downloading additional server files...")
        for file in files:
            path = self.config.server_dir / file["path"]
            download_file(file["url"], path)


    def _upload_world(self):
        world_dir = self.config.world_dir
        if not self.sync_client.lock_acquired:
            raise RuntimeError("The server lock was lost; the world will not be uploaded.")
        if not world_dir.exists() or not any(world_dir.iterdir()):
            raise RuntimeError("Cannot upload world because the world directory is empty or does not exist.")
        self._set_status("Uploading world...")
        zip_path = world_dir.parent / "world_upload.zip"
        try:
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
                for p in world_dir.rglob("*"):
                    if p.is_file() and p.name != "session.lock":
                        z.write(p, p.relative_to(world_dir))
            up = self.sync_client.get_world_upload()
            with open(zip_path, "rb") as f:
                r = requests.put(up["url"], data=f, timeout=3600)
                r.raise_for_status()
            self.sync_client.commit_world(up["key"])
        finally:
            zip_path.unlink(missing_ok=True)
            

    def _get_profile_data(self) -> dict:
        if self._profile_cache is None:
            self._profile_cache = self.sync_client.get_profile()
        return self._profile_cache


    def _ensure_java(self):
        jre_path = self.config.jre_path
        if jre_path and jre_path.is_file():
            return
        if not self.allow_downloads:
            raise RuntimeError("Java is missing.")
        self._download_java()


    def _download_java(self):
        self._set_status("Downloading Java...")
        profile_data = self._get_profile_data()
        jre_key = platform_jre_key()
        jre_url = profile_data.get("server", {}).get("jre_urls", {}).get(jre_key)
        if not jre_url:
            raise RuntimeError(f"Java download URL is not available for platform '{jre_key}'.")
        download_archive(jre_url, self.config.jre_install_dir)
        self.config.set_jre_path()


    def _ensure_server_jar(self):
        jar_path = self.config.jar_path
        if jar_path and jar_path.is_file():
            return
        if not self.allow_downloads:
            raise RuntimeError("The server JAR is missing; allow the download before starting the server.")
        self._download_server_jar()


    def _download_server_jar(self):
        self._set_status("Downloading server JAR...")
        profile_data = self._get_profile_data()
        url = profile_data.get("server", {}).get("server_url")
        if not url:
            raise RuntimeError("Server JAR download URL is not available in the profile.")
        download_file(url, self.config.jar_path)


    def _start_minecraft(self):
        self._set_status("Starting Minecraft...")
        self.minecraft.start()
        self._set_status("Waiting for Minecraft startup...")
        self.minecraft.wait_until_ready()
        self._set_status("Server running")


    def run(self) -> int:
        if self.stop_requested.is_set():
            return 0

        self._ensure_java()
        self._ensure_server_jar()

        with ExitStack() as stack:
            if self.stop_requested.is_set():
                return 0

            self._set_status("Acquiring server lock...")
            self.sync_client.acquire_lock()
            stack.callback(self.sync_client.release_lock)
            stack.callback(self._upload_world)
            stack.callback(self._shutdown)

            if self.stop_requested.is_set():
                return 0

            self._download_world()
            self._download_extra_files()

            if self.stop_requested.is_set():
                return 0

            self._start_minecraft()
            self._wait_for_server()

        return 0 if (self.minecraft.process and self.minecraft.process.returncode == 0) else 1


    def stop(self):
        self.stop_requested.set()
