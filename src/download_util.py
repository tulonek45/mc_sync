import platform
import shutil
import tempfile
import patoolib
import requests
from pathlib import Path
from config import ConfigurationError


def platform_jre_key() -> str:
    machine = platform.machine().lower()
    operating_system = platform.system().lower()
    if operating_system == "darwin":
        if machine == "arm64":
            return "mac-aarch64"
        return "mac-x64"
    elif operating_system == "windows":
        return "win-x64"
    raise ConfigurationError(f"Java downloads are not available for {operating_system}/{machine}.")


def download_file(url: str, target_file: Path) -> None:
  target_file.parent.mkdir(parents=True, exist_ok=True)
  with tempfile.NamedTemporaryFile(
      dir=target_file.parent, prefix=".dl_", suffix=".tmp", delete=False
  ) as tmp:
    tmp_path = Path(tmp.name)

  try:
    with requests.get(url, stream=True, timeout=60) as r:
      r.raise_for_status()
      with open(tmp_path, "wb") as f:
        for chunk in r.iter_content(1 << 20):
          if chunk:
            f.write(chunk)
    tmp_path.replace(target_file)
  except Exception:
    tmp_path.unlink(missing_ok=True)
    raise


def _unwrap_single_root(staging: Path) -> Path:
  entries = list(staging.iterdir())
  if len(entries) == 1 and entries[0].is_dir():
    return entries[0]
  return staging


def download_archive(url: str, destination: Path) -> None:
  destination.parent.mkdir(parents=True, exist_ok=True)
  work_dir = Path(tempfile.mkdtemp(prefix=".extract_", dir=destination.parent))
  archive_path = work_dir / "archive.bin"
  staging = work_dir / "staging"
  staging.mkdir()
  old = destination.parent / f".old_{destination.name}"

  if old.exists():
    shutil.rmtree(old)

  try:
    with requests.get(url, stream=True, timeout=60) as r:
      r.raise_for_status()
      with open(archive_path, "wb") as f:
        for chunk in r.iter_content(1 << 20):
          if chunk:
            f.write(chunk)

    patoolib.extract_archive(
        str(archive_path),
        outdir=str(staging),
        verbosity=-1,
        interactive=False,
    )

    payload = _unwrap_single_root(staging)
    payload.resolve()

    if destination.exists():
      destination.rename(old)
    payload.rename(destination)
    if old.exists():
      shutil.rmtree(old)
  finally:
    shutil.rmtree(work_dir, ignore_errors=True)