import requests
import sys

from minecraft import MinecraftServer
from client import SyncClient
from credentials import get_token


class ServerManager:
    def __init__(self, config):
        self.config = config
        self.world_dir = self.config.server_path / self.config.world_name
        self.minecraft = MinecraftServer(self.config)
        self.sync_client = SyncClient(token=get_token(), config=self.config)
        self.server_started = False


    def _wait_for_server(self):
        process = self.minecraft.process
        while True:
            if self.sync_client.lease_lost.is_set():
                try:
                    print("Lease lost. Attempting to reacquire...")
                    self.sync_client.acquire_lock()
                    print("Lease reacquired. Continuing...")
                except (requests.RequestException, RuntimeError) as exc:
                    print(f"Failed to reacquire lease; stopping server. World not uploaded: {exc}", file=sys.stderr)
                    return

            if process.poll() is not None and not self.sync_client.lease_lost.is_set():
                return

            self.sync_client.lease_lost.wait(timeout=1.0)


    def _start(self):
        self.sync_client.acquire_lock()
        self.sync_client.download_world(self.world_dir)
        self.minecraft.start()
        self.server_started = True
        if self.minecraft.process:
            self._wait_for_server()


    def _stop(self):
        if self.minecraft.process:
            self.minecraft.stop()
        if self.sync_client.lock_acquired:
            try:
                if self.server_started:
                    self.sync_client.upload_world(self.world_dir)
            finally:
                self.sync_client.release_lock()


    def run(self):
        try:
            self._start()
        finally:
            self._stop()

        return 0 if (self.minecraft.process and self.minecraft.process.returncode == 0) else 1