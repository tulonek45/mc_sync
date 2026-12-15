import requests
import sys
import threading
from contextlib import ExitStack

from minecraft import MinecraftServer
from client import SyncClient
from credentials import get_token


class ServerManager:
    def __init__(self, config, output_callback=None, status_callback=None):
        self.config = config
        self.world_dir = self.config.server_path / self.config.world_name
        self.minecraft = MinecraftServer(self.config, output_callback)
        self.sync_client = SyncClient(token=get_token(), config=self.config)
        self.server_started = False
        self.status_callback = status_callback
        self.stop_requested = threading.Event()


    def _set_status(self, status):
        if self.status_callback:
            self.status_callback(status)


    def _wait_for_server(self):
        process = self.minecraft.process
        while not self.stop_requested.is_set():
            if self.sync_client.lease_lost.is_set() and not self.reacquire_lease():
                return

            if process.poll() is not None:
                return

            self.sync_client.lease_lost.wait(timeout=1.0)


    def _reacquire_lease(self):
        try:
            self._set_status("Lease lost. Attempting to reacquire...")
            self.sync_client.acquire_lock()
            self._set_status("Lease reacquired. Continuing...")
            return True
        except (requests.RequestException, RuntimeError) as e:
            print(f"Failed to reacquire lease; stopping server. World not uploaded: {e}", file=sys.stderr)
            return False


    def run(self):
        with ExitStack() as stack:
            self._set_status("Acquiring server lock...")
            self.sync_client.acquire_lock()
            stack.callback(self._set_status, "Stopped")
            stack.callback(self.sync_client.release_lock)

            self._set_status("Downloading world...")
            self.sync_client.download_world(self.world_dir)

            self._set_status("Starting Minecraft...")
            self.minecraft.start()
            stack.callback(self.sync_client.upload_world, self.world_dir)
            stack.callback(self._set_status, "Uploading world...")
            stack.callback(self.minecraft.stop)
            stack.callback(self._set_status, "Stopping Minecraft...")

            self._set_status("Server running")
            if self.minecraft.process:
                self._wait_for_server()

        return 0 if (self.minecraft.process and self.minecraft.process.returncode == 0) else 1


    def stop(self):
        self.stop_requested.set()
