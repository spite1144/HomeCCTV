#!/usr/bin/env python3
"""Upload closed CCTV segments, verify remote size, then delete local originals."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path, PurePosixPath
from typing import Any

CONFIG_PATH = os.environ.get("HOMECCTV_CONFIG", "/etc/homecctv/config.json")
MEDIA_SUFFIXES = {".mp4", ".mkv"}


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_command(cmd: list[str], timeout: int = 600) -> tuple[int, str, str]:
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return 1, "", f"{type(exc).__name__}: {exc}"
    return result.returncode, result.stdout, result.stderr


def is_valid_media(file_path: Path) -> bool:
    """Check readable container metadata; this alone does NOT mean file is closed."""
    cmd = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(file_path),
    ]
    rc, out, err = run_command(cmd, timeout=30)
    if rc:
        print(f"Skipping unreadable media: {file_path}: {err.strip()}", flush=True)
        return False
    try:
        return float(out.strip()) > 0
    except ValueError:
        return False


def is_file_stable(file_path: Path, age_seconds: float, probe_delay: float = 2.0) -> bool:
    """Require an old, unchanged size and mtime; do not trust duration alone."""
    try:
        before = file_path.stat()
        if before.st_size <= 0 or (time.time() - before.st_mtime) < age_seconds:
            return False
        time.sleep(probe_delay)
        after = file_path.stat()
        return (before.st_size == after.st_size and
                before.st_mtime_ns == after.st_mtime_ns and
                (time.time() - after.st_mtime) >= age_seconds)
    except OSError:
        return False


def list_ready_media_files(local_base: Path, min_age: int) -> list[Path]:
    if min_age < 1:
        raise ValueError("upload_min_age_minutes must be >= 1")
    if not local_base.is_dir():
        return []
    cutoff = time.time() - 60 * min_age
    result: list[Path] = []
    for path in local_base.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in MEDIA_SUFFIXES:
            continue
        try:
            if path.stat().st_mtime < cutoff:
                result.append(path)
        except OSError:
            continue
    return sorted(result)


def remote_path_for_file(remote_base: str, local_base: Path, path: Path) -> str:
    relative = path.relative_to(local_base)
    if not remote_base or ":" not in remote_base:
        raise ValueError("remote_base_dir must be an rclone remote, e.g. gdrive:CCTV-Test/Garage")
    remote_name, remote_prefix = remote_base.split(":", 1)
    if not remote_name or not remote_prefix.strip("/"):
        raise ValueError("remote_base_dir must be restricted to a camera-specific folder")
    return remote_base.rstrip("/") + "/" + PurePosixPath(*relative.parts).as_posix()


def _remote_file_size(remote_path: str) -> int | None:
    rc, out, err = run_command(
        ["rclone", "lsjson", remote_path, "--stat", "--files-only"],
        timeout=60,
    )
    if rc:
        print(f"Remote verification failed: {err.strip()}", flush=True)
        return None
    try:
        info = json.loads(out)
        return int(info["Size"]) if not info.get("IsDir", False) else None
    except (ValueError, KeyError, TypeError):
        return None


def upload_file(file_path: Path, remote_path: str) -> bool:
    """Use copyto for an exact destination; verify its object size afterward."""
    try:
        before = file_path.stat()
    except OSError:
        return False
    cmd = [
        "rclone", "copyto", str(file_path), remote_path,
        "--drive-chunk-size", "64M", "--retries", "3",
        "--low-level-retries", "10",
    ]
    rc, _, err = run_command(cmd, timeout=1200)
    if rc:
        print(f"Upload failed: {file_path}: {err.strip()}", flush=True)
        return False
    try:
        after = file_path.stat()
    except OSError:
        return False
    if (after.st_size != before.st_size or
            after.st_mtime_ns != before.st_mtime_ns):
        print(f"Local file changed during upload; keeping: {file_path}", flush=True)
        return False
    remote_size = _remote_file_size(remote_path)
    if remote_size != after.st_size:
        print(f"Remote size mismatch or unavailable; keeping: {file_path}", flush=True)
        return False
    return True


def main() -> int:
    cfg = load_json(CONFIG_PATH)
    camera_name = cfg["camera"].get("name", "tapo-c220")
    local_base = Path(cfg.get("local_base_dir", "/recordings")) / camera_name
    remote_base = cfg.get("remote_base_dir", f"gdrive:CCTV/{camera_name}")
    min_age = int(cfg.get("upload_min_age_minutes", 6))
    if min_age < 1:
        raise ValueError("upload_min_age_minutes must be >= 1")
    failed = False
    # Always leave the newest segment untouched: it may still be held open
    # by FFmpeg even if its size/mtime has stopped changing temporarily.
    all_media = []
    if local_base.is_dir():
        for candidate in local_base.rglob("*"):
            if candidate.is_file() and candidate.suffix.lower() in MEDIA_SUFFIXES:
                try:
                    all_media.append((candidate.stat().st_mtime_ns, candidate))
                except OSError:
                    continue
    newest = max(all_media)[1] if all_media else None
    for path in list_ready_media_files(local_base, min_age):
        if path == newest:
            continue
        if not is_file_stable(path, age_seconds=min_age * 60):
            continue
        if not is_valid_media(path):
            continue
        remote_path = remote_path_for_file(remote_base, local_base, path)
        print(f"Uploading {path} -> {remote_path}", flush=True)
        if upload_file(path, remote_path):
            try:
                path.unlink()
            except OSError as exc:
                print(f"Uploaded but unable to remove local file: {exc}", flush=True)
                failed = True
            else:
                print(f"Verified and deleted local file: {path}", flush=True)
        else:
            print(f"Keeping local file for retry: {path}", flush=True)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
