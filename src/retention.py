#!/usr/bin/env python3
"""Delete only aged CCTV media under one explicitly configured camera folder."""
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

CONFIG_PATH = os.environ.get("HOMECCTV_CONFIG", "/etc/homecctv/config.json")


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def validate_remote_base(remote_base: str, camera_name: str) -> str:
    """Guard against accidentally deleting the whole Drive or another camera."""
    if not camera_name or "/" in camera_name or "\\" in camera_name:
        raise ValueError("camera.name must be a single directory name")
    if ":" not in remote_base:
        raise ValueError("remote_base_dir must be a named rclone remote")
    remote, path = remote_base.split(":", 1)
    parts = path.strip("/").split("/")
    if not remote or not path or len(parts) < 2:
        raise ValueError("remote_base_dir must name a scoped camera folder")
    if any(p in ("", ".", "..") or "\\" in p for p in parts):
        raise ValueError("remote_base_dir contains unsafe path elements")
    if remote != "gdrive" or len(parts) != 2 or parts[0] not in ("CCTV", "CCTV-Test"):
        raise ValueError("Retention is allowed only in gdrive:CCTV or gdrive:CCTV-Test")
    if parts[-1] != camera_name:
        raise ValueError("remote_base_dir must end with camera.name")
    return remote + ":" + "/".join(parts)


def build_delete_cmd(cfg: dict[str, Any], *, dry_run: bool = False) -> list[str]:
    camera_name = cfg["camera"]["name"]
    remote_base = validate_remote_base(
        str(cfg["remote_base_dir"]), str(camera_name)
    )
    retention_days = int(cfg.get("retention_days", 7))
    if retention_days < 2:
        raise ValueError("retention_days must be at least 2")
    cmd = [
        "rclone", "delete", remote_base,
        "--min-age", f"{retention_days}d",
        "--include", "*.mkv",
        "--include", "*.mp4",
        "--max-delete", "1000",
        "--retries", "3",
        "--low-level-retries", "10",
    ]
    if dry_run:
        cmd.append("--dry-run")
    return cmd


def run_command(cmd: list[str], timeout: int = 1200) -> int:
    try:
        result = subprocess.run(cmd, timeout=timeout, check=False)
        return result.returncode
    except (subprocess.TimeoutExpired, OSError) as exc:
        print(f"Retention command failed: {type(exc).__name__}: {exc}", flush=True)
        return 1


def main() -> int:
    cfg = load_json(CONFIG_PATH)
    dry_run = os.environ.get("HOMECCTV_RETENTION_DRY_RUN", "").lower() in {
        "1", "true", "yes",
    }
    cmd = build_delete_cmd(cfg, dry_run=dry_run)
    print(
        f"Retention {'DRY RUN ' if dry_run else ''}scope: {cmd[2]}, "
        f"media older than {cfg.get('retention_days', 7)} days",
        flush=True,
    )
    # Intentionally do not run rclone rmdirs: date directories may be needed
    # by a recorder, and removing them is not essential for retention.
    return run_command(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
