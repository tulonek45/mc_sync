import os
import subprocess
import threading
import time

from config import ServerConfig
from errors import ConfigurationError, EulaError


class MinecraftServer:
    def __init__(self, config: ServerConfig, output_callback: callable = None):
        self.config = config
        self.output_callback = output_callback
        self.java = str(self.config.jre_path)
        self.process = None
        self.output_thread = None
        self.input_lock = threading.Lock()
        self.saved_event = threading.Event()
        self.ready_event = threading.Event()
        self.eula_error_detected = False

    def start(self):
        if not self.config.jar_path.is_file():
            raise ConfigurationError("Server jar file not found.")

        self.java = str(self.config.jre_path)
        command = [
            self.java,
            f"-Xms{self.config.min_ram}",
            f"-Xmx{self.config.max_ram}",
            *self.config.jvm_args,
            "-jar",
            self.config.jar_path,
            *self.config.server_args,
        ]

        environment = os.environ.copy()

        self.process = subprocess.Popen(
            command,
            cwd=self.config.server_dir,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        self.output_thread = threading.Thread(target=self._read_output, daemon=True)
        self.output_thread.start()

    def _report(self, line: str):
        print(line)
        if self.output_callback:
            self.output_callback(line)

    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _read_output(self):
        ready_marker = "done"
        save_marker = "saved the game"
        eula_marker = "agree to the eula"
        for line in self.process.stdout:
            line = line.strip("\n")
            self._report(line)
            lowered_line = line.lower()
            if save_marker in lowered_line:
                self.saved_event.set()
            if not self.ready_event.is_set() and ready_marker in lowered_line:
                self.ready_event.set()
            if not self.ready_event.is_set() and eula_marker in lowered_line:
                self.eula_error_detected = True

    def send_console(self, command: str) -> bool:
        if not self.is_running():
            return False
        if not self.ready_event.is_set():
            return False
        with self.input_lock:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        return True

    def flush_world(self):
        if not self.is_running():
            raise RuntimeError(
                "Cannot flush the world because Minecraft is not running."
            )
        self.saved_event.clear()
        if not self.send_console("save-all flush"):
            raise RuntimeError("Minecraft did not accept the save-all flush command.")
        if not self.saved_event.wait(timeout=self.config.save_timeout_s):
            raise TimeoutError(
                "Timed out waiting for Minecraft to flush the world save."
            )

    def wait_until_ready(self):
        timeout = self.config.startup_timeout_s
        deadline = time.monotonic() + timeout
        while not self.ready_event.is_set():
            if not self.is_running():
                if self.output_thread is not None:
                    self.output_thread.join()
                if self.eula_error_detected:
                    eula_path = self.config.server_dir / "eula.txt"
                    raise EulaError(eula_path.read_text(encoding="utf-8"))
                raise RuntimeError(f"Minecraft exited before becoming ready.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for Minecraft to become ready.")
            self.ready_event.wait(min(1.0, remaining))

    def _wait_for_exit(self):
        try:
            self.process.wait(timeout=self.config.stop_timeout_s)
        except subprocess.TimeoutExpired:
            try:
                self._report(
                    "WARNING: Minecraft did not stop gracefully; terminating it."
                )
                self.process.terminate()
                self.process.wait(timeout=self.config.stop_timeout_s)
            except subprocess.TimeoutExpired:
                self._report(
                    "WARNING: Minecraft did not terminate gracefully; killing it."
                )
                self.process.kill()
                self.process.wait()

    def _join_output_thread(self):
        if self.output_thread is not None:
            self.output_thread.join(timeout=self.config.stop_timeout_s)
            if self.output_thread.is_alive():
                self._report(
                    "WARNING: Minecraft output reader did not stop after the process exited."
                )

    def stop(self, flush: bool = True):
        if not self.is_running():
            self._join_output_thread()
            return

        if not flush or not self.ready_event.is_set():
            self.process.terminate()
            self._wait_for_exit()
            self._join_output_thread()
            return

        try:
            self.flush_world()
        except Exception as e:
            self._report(f"WARNING: World save flush failed: {e}")
            self.process.terminate()
            self._wait_for_exit()
            raise RuntimeError(
                f"World save flush failed; the world will not be uploaded: {e}"
            ) from e

        self.send_console("stop")
        self._wait_for_exit()
        self._join_output_thread()
