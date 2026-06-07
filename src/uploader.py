#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

CONFIG_PATH = os.environ.get("HOMECCTV_CONFIG", "/etc/homecctv/config.json")


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_command(cmd: list[str]) -> tuple[int, str, str]:
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


def is_valid_media(file_path: Path) -> bool:
    """Return True only when ffprobe can read the file as a completed media file."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(file_path),
    ]
    rc, out, err = run_command(cmd)
    if rc != 0:
        print(f"Skipping invalid media file: {file_path}: {err.strip()}")
        return False

    try:
        duration = float(out.strip())
    except ValueError:
        print(f"Skipping media file with unknown duration: {file_path}")
        return False

    if duration <= 0:
        print(f"Skipping zero-duration media file: {file_path}")
        return False

    return True


def upload_file(file_path: Path, remote_dir: str) -> bool:
    cmd = [
        "rclone",
        "copy",
        str(file_path),
        remote_dir,
        "--drive-chunk-size",
        "64M",
        "--retries",
        "3",
        "--low-level-retries",
        "10",
    ]

    rc, _, err = run_command(cmd)
    if rc != 0:
        print(f"Upload failed: {file_path}: {err}")
        return False

    return True


def list_ready_media_files(local_base: Path, min_age: int) -> list[Path]:
    find_cmd = [
        "find",
        str(local_base),
        "-type",
        "f",
        "(",
        "-iname",
        "*.mp4",
        "-o",
        "-iname",
        "*.mkv",
        ")",
        "-mmin",
        f"+{min_age}",
    ]

    rc, out, err = run_command(find_cmd)
    if rc != 0:
        raise RuntimeError(err.strip() or "find command failed")

    return sorted(Path(x.strip()) for x in out.splitlines() if x.strip())


def main() -> int:
    cfg = load_json(CONFIG_PATH)

    camera_name = cfg["camera"].get("name", "tapo-c220")
    local_base = Path(cfg.get("local_base_dir", "/recordings")) / camera_name
    remote_base = cfg.get("remote_base_dir", f"gdrive:CCTV/{camera_name}")
    min_age = int(cfg.get("upload_min_age_minutes", 6))

    try:
        files = list_ready_media_files(local_base, min_age)
    except RuntimeError as exc:
        print(str(exc))
        return 1

    for file_path in files:
        if not is_valid_media(file_path):
            continue

        relative_parent = file_path.parent.relative_to(local_base)
        remote_dir = f"{remote_base}/{relative_parent}"

        print(f"Uploading {file_path} -> {remote_dir}")

        if upload_file(file_path, remote_dir):
            file_path.unlink(missing_ok=True)
            print(f"Upload success; deleted local file: {file_path}")
        else:
            print(f"Keeping local file for retry: {file_path}")

    cleanup_cmd = [
        "find",
        str(local_base),
        "-type",
        "d",
        "-empty",
        "-delete",
    ]
    run_command(cleanup_cmd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
