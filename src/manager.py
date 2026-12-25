import threading
from contextlib import ExitStack

from config import ServerConfig, platform_jre_key
from minecraft import MinecraftServer
from client import SyncClient
from tracker import InstallTracker
from credentials import get_token
from transfer import (
    compress_world,
    download_archive,
    download_file,
    download_world,
    upload_world,
    additional_world_files,
)


class ServerManager:
    def __init__(
        self,
        config: ServerConfig,
        output_callback: callable = None,
        status_callback: callable = None,
    ):
        self.config = config
        self.world_dir = self.config.server_dir
        self.minecraft = MinecraftServer(self.config, output_callback)
        self.sync_client = SyncClient(get_token(), self.config)
        self.install_tracker = InstallTracker(config.installed_manifest)
        self.status_callback = status_callback
        self.stop_requested = threading.Event()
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
        if was_ready:
            self._upload_world()

    def _acquire_lock(self) -> bool:
        self._set_status("Acquiring server lock...")
        self.sync_client.acquire_lock()
        return self.sync_client.lock_acquired

    def _download_world(self):
        download = self.sync_client.get_world_download()
        if not (url := download.get("url")):
            return
        if not (key := download.get("key")):
            raise RuntimeError("World key missing.")
        if self.install_tracker.get_world_installed(revision=key):
            return
        self._set_status("Downloading world...")
        server_dir = self.config.server_dir
        download_world(url, server_dir, prune_stale_json=True)
        self.install_tracker.set_world_installed(
            self.config.world_dir,
            key,
            additional_world_files(server_dir),
            "downloaded",
        )

    def _download_extra_files(self):
        profile = self._get_profile_data()
        files = profile.get("files", [])
        self._set_status("Downloading additional server files...")
        for file in files:
            if not isinstance(file, dict):
                continue
            if (
                not (fp := str(file.get("path")))
                or not (hash := str(file.get("sha256")))
                or not (url := str(file.get("url")))
            ):
                continue
            path = self.config.server_dir / fp
            if not self.install_tracker.get_file_installed(path, hash):
                download_file(url, path)
                self.install_tracker.set_file_installed(path, hash)

    def _upload_world(self):
        if not self.sync_client.lock_acquired:
            raise RuntimeError(
                "The server lock was lost; the world will not be uploaded."
            )
        world_dir = self.config.world_dir
        if self.install_tracker.world_missing_files():
            raise RuntimeError(
                "World files were deleted while the server was running. "
                "The upload was blocked."
            )
        self._set_status("Uploading world...")
        server_dir = self.config.server_dir
        archive_path = compress_world(server_dir)
        try:
            upload = self.sync_client.get_world_upload()
            if not (url := upload.get("url")):
                raise RuntimeError("World upload url missing.")
            if not (key := upload.get("key")):
                raise RuntimeError("World upload key missing.")
            upload_world(url, archive_path)
            self.sync_client.commit_world(key)
            self.install_tracker.set_world_installed(
                world_dir,
                key,
                additional_world_files(server_dir),
                "uploaded",
            )
        finally:
            archive_path.unlink(missing_ok=True)

    def _get_profile_data(self) -> dict:
        if self._profile_cache is None:
            self._profile_cache = self.sync_client.get_profile()
        return self._profile_cache

    def _download_java(self):
        java_version = self.config.java_version
        if self.install_tracker.get_java_installed(java_version):
            return
        if jre_path := self.config.jre_path:
            self.install_tracker.set_java_installed(jre_path, java_version)
            return
        self._set_status("Downloading Java...")
        profile_data = self._get_profile_data()
        jre_key = platform_jre_key()
        jre_url = profile_data.get("server", {}).get("jre_urls", {}).get(jre_key)
        if not jre_url:
            raise RuntimeError("Java download URL is missing.")
        download_archive(jre_url, self.config.jre_install_dir)
        self.install_tracker.set_java_installed(self.config.jre_path, java_version)

    def _download_server_jar(self):
        profile_data = self._get_profile_data()
        url = profile_data.get("server", {}).get("server_url")
        if not url:
            raise RuntimeError("Server JAR download URL missing.")
        if self.install_tracker.get_server_jar_installed(revision=url):
            return
        self._set_status("Downloading server JAR...")
        download_file(url, self.config.jar_path)
        self.install_tracker.set_server_jar_installed(
            self.config.jar_path, revision=url
        )

    def _start_minecraft(self):
        self._set_status("Starting Minecraft...")
        self.minecraft.start()
        self._set_status("Waiting for Minecraft startup...")
        self.minecraft.wait_until_ready()
        self.install_tracker.set_world_inventory(self.config.world_dir)
        self._set_status("Server running")

    def run(self) -> int:
        self._download_java()
        self._download_server_jar()
        with ExitStack() as stack:
            if self.stop_requested.is_set():
                return 0
            self._set_status("Acquiring server lock...")
            self.sync_client.acquire_lock()
            stack.callback(self.sync_client.release_lock)
            stack.callback(self._shutdown)
            if self.stop_requested.is_set():
                return 0
            self._download_world()
            self._download_extra_files()
            if self.stop_requested.is_set():
                return 0
            self._start_minecraft()
            self._wait_for_server()
        return 0

    def stop(self):
        self.stop_requested.set()
