#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import subprocess
from typing import Any

CONFIG_PATH = os.environ.get("HOMECCTV_CONFIG", "/etc/homecctv/config.json")


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_command(cmd: list[str]) -> int:
    result = subprocess.run(cmd)
    return result.returncode


def main() -> int:
    cfg = load_json(CONFIG_PATH)

    camera_name = cfg["camera"].get("name", "tapo-c220")
    retention_days = int(cfg.get("retention_days", 7))
    remote_base = cfg.get("remote_base_dir", f"gdrive:CCTV/{camera_name}")

    delete_cmd = [
        "rclone",
        "delete",
        remote_base,
        "--min-age",
        f"{retention_days}d",
        "--retries",
        "3",
        "--low-level-retries",
        "10",
    ]

    cleanup_cmd = [
        "rclone",
        "rmdirs",
        remote_base,
        "--leave-root",
    ]

    rc = run_command(delete_cmd)
    run_command(cleanup_cmd)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
