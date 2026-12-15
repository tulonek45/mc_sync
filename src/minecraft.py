import os
import subprocess
import sys
import threading
import time

from errors import ConfigurationError


class MinecraftServer:
    def __init__(self, config, output_callback=None):
        self.config = config
        self.output_callback = output_callback
        self.java = str(self.config.jre_path)
        self.process = None
        self.input_lock = threading.Lock()
        self.saved_event = threading.Event()
        self.ready_event = threading.Event()


    def start(self):
        jar = self.config.server_path / self.config.jar_name
        if not jar.is_file():
            raise ConfigurationError("Server jar file not found.")

        command = [
            self.java, 
            f"-Xms{self.config.min_ram}", 
            f"-Xmx{self.config.max_ram}",
            *self.config.jvm_args,
            "-jar",
            self.config.jar_name,
            *self.config.server_args
        ]

        environment = os.environ.copy()

        self.process = subprocess.Popen(
            command,
            cwd=self.config.server_path,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        threading.Thread(target=self._read_output, daemon=True).start()
        threading.Thread(target=self._forward_console_input, daemon=True).start()


    def _report(self, line):
        print(line, end="")
        if self.output_callback:
            self.output_callback(line)

    
    def is_running(self):
        return self.process is not None and self.process.poll() is None


    def _read_output(self):
        ready_marker = self.config.startup_ready_marker.strip().lower()
        save_marker = self.config.save_ready_marker.strip().lower()
        for line in self.process.stdout:
            self._report(line)
            lowered_line = line.lower()
            if save_marker and save_marker in lowered_line:
                self.saved_event.set()
            if ready_marker and ready_marker in lowered_line:
                self.ready_event.set()


    def _forward_console_input(self):
        for line in sys.stdin:
            if self.process and self.process.poll() is None:
                command = line.rstrip("\r\n")
                self.send_console(command)


    def send_console(self, command):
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
            raise RuntimeError("Cannot flush the world because Minecraft is not running.")
        self.saved_event.clear()
        if not self.send_console("save-all flush"):
            raise RuntimeError("Minecraft did not accept the save-all flush command.")
        if not self.saved_event.wait(timeout=self.config.save_timeout_s):
            raise RuntimeError("Timed out waiting for Minecraft to flush the world save.")


    def wait_until_ready(self):
        timeout = self.config.startup_timeout_s
        deadline = time.monotonic() + timeout
        while not self.ready_event.is_set():
            if not self.is_running():
                raise RuntimeError(f"Minecraft exited before becoming ready.")

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for Minecraft to become ready.")
            self.ready_event.wait(min(1.0, remaining))


    def _wait_for_exit(self):
        if not self.is_running():
            return True
        while self.process.poll() is None:
            try:
                self.process.wait(timeout=self.config.stop_timeout_s)
            except subprocess.TimeoutExpired:
                try:
                    self._report("WARNING: Minecraft did not stop gracefully; terminating it.")
                    self.process.terminate()
                    self.process.wait(timeout=self.config.stop_timeout_s)
                except subprocess.TimeoutExpired:
                    self._report("WARNING: Minecraft did not terminate gracefully; killing it.")
                    self.process.kill()

        return not self.is_running()


    def try_flush_world(self):
        try:
            self.flush_world()
            return None
        except Exception as e:
            return e


    def stop(self, flush=True):
        if not self.is_running():
            return True

        if not flush or not self.ready_event.is_set():
            self.process.terminate()
            return self._wait_for_exit()

        flush_error = self.try_flush_world()
        self.send_console("stop")
        stopped = self._wait_for_exit()

        if flush_error:
            raise RuntimeError(f"World save flush failed; the world will not be uploaded: {flush_error}") from flush_error

        return stopped

