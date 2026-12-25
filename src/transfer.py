import os
import shutil
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import urlparse
import patoolib
import requests
import zstandard


def _archive_suffix(url: str) -> str:
    name = Path(urlparse(url).path).name.lower()
    for ext in (".tar.zst", ".tar.gz", ".tar.xz", ".zip", ".7z", ".tar"):
        if name.endswith(ext):
            return ext
    return ".bin"


def _stream_download(url: str, dest: Path, timeout: float = 60.0) -> None:
    with requests.get(url, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                if chunk:
                    f.write(chunk)
            f.flush()
            os.fsync(f.fileno())


def _assert_safe_tree(root: Path) -> None:
    root_real = root.resolve()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Refusing symlink in archive: {path}")
        if not path.resolve().is_relative_to(root_real):
            raise ValueError(f"Archive path escapes staging root: {path}")


def download_file(url: str, target_file: Path) -> None:
    target_file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target_file.parent, suffix=".tmp")
    tmp_path = Path(tmp_name)
    os.close(fd)
    try:
        _stream_download(url, tmp_path)
        os.replace(tmp_path, target_file)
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
    work_dir = Path(tempfile.mkdtemp(prefix=f".extract_", dir=destination.parent))
    archive_path = work_dir / f"archive{_archive_suffix(url)}"
    staging = work_dir / "staging"
    staging.mkdir()
    backup = destination.parent / f".bak_{destination.name}"

    try:
        _stream_download(url, archive_path)
        patoolib.extract_archive(
            str(archive_path),
            outdir=str(staging),
            verbosity=-1,
            interactive=False,
        )
        payload = _unwrap_single_root(staging)
        _assert_safe_tree(payload)

        if destination.exists() or destination.is_symlink():
            os.replace(destination, backup)
        try:
            os.replace(payload, destination)
        except Exception:
            if backup.exists() or backup.is_symlink():
                os.replace(backup, destination)
            raise
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def additional_world_files(server_dir: Path) -> list[Path]:
    return sorted(
        file
        for file in server_dir.glob("*.json")
        if not file.name.startswith(".") and file.is_file()
    )


def download_world(url: str, server_dir: Path, prune_stale_json: bool = False) -> None:
    server_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=f".extract_", dir=server_dir))
    archive_path = work_dir / f"archive{_archive_suffix(url)}"
    staging = work_dir / "staging"
    staging.mkdir()
    backup_dir = server_dir / f".bak_"
    moved: list[tuple[Path, Path]] = []

    try:
        _stream_download(url, archive_path)
        patoolib.extract_archive(
            str(archive_path),
            outdir=str(staging),
            verbosity=-1,
            interactive=False,
        )

        payload = _unwrap_single_root(staging)
        _assert_safe_tree(payload)

        staged_world = payload / "world"
        staged_jsons = sorted(additional_world_files(payload))
        if not staged_world.exists():
            raise ValueError("Archive missing required 'world' entry.")

        candidate_names = {"world", *(p.name for p in staged_jsons)}
        if prune_stale_json:
            candidate_names.update(p.name for p in additional_world_files(server_dir))

        backup_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(candidate_names):
            target = server_dir / name
            if target.exists() or target.is_symlink():
                bak = backup_dir / name
                os.replace(target, bak)
                moved.append((bak, target))

        os.replace(staged_world, server_dir / "world")
        for src_json in staged_jsons:
            tmp_json = server_dir / f".tmp_{src_json.name}"
            shutil.copy2(src_json, tmp_json)
            os.replace(tmp_json, server_dir / src_json.name)

        shutil.rmtree(backup_dir, ignore_errors=True)
    except Exception:
        for _, target in moved:
            if target.exists() or target.is_symlink():
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target, ignore_errors=True)
                else:
                    target.unlink(missing_ok=True)
        for bak, target in reversed(moved):
            if bak.exists() or bak.is_symlink():
                os.replace(bak, target)
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def compress_world(server_dir: Path) -> Path:
    archive_path = server_dir.parent / "world_upload.tar.zst"
    world_dir = server_dir / "world"
    completed = False
    try:
        with archive_path.open("wb") as output:
            with zstandard.ZstdCompressor().stream_writer(
                output, closefd=False
            ) as compressed:
                with tarfile.open(
                    fileobj=compressed, mode="w|", dereference=True
                ) as archive:
                    archive.add(world_dir, arcname=world_dir.name, recursive=False)
                    for path in sorted(world_dir.rglob("*")):
                        if path.name.startswith(".") or path.name == "session.lock":
                            continue
                        if path.is_file() or path.is_dir():
                            archive.add(
                                path,
                                arcname=path.relative_to(world_dir.parent),
                                recursive=False,
                            )
                    for path in sorted(additional_world_files(server_dir)):
                        archive.add(
                            path,
                            arcname=path.relative_to(server_dir),
                            recursive=False,
                        )
        completed = True
    finally:
        if not completed:
            archive_path.unlink(missing_ok=True)
    return archive_path


def upload_world(url: str, archive_path: Path):
    with archive_path.open("rb") as file:
        response = requests.put(url, data=file)
        response.raise_for_status()
