#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

CONFIG_PATH = os.environ.get("HOMECCTV_CONFIG", "/etc/homecctv/config.json")
SECRETS_PATH = os.environ.get("HOMECCTV_SECRETS", "/etc/homecctv/secrets.env")
RUNNING_PROCESS: subprocess.Popen[bytes] | None = None
STOP_EVENT = threading.Event()


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_env(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    if not os.path.exists(path):
        return values
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def get_secret(secrets: dict[str, str], key: str) -> str:
    value = secrets.get(key) or os.environ.get(key)
    if not value:
        raise RuntimeError(f"Missing required secret: {key}")
    return value


def encode_rtsp_credential(value: str) -> str:
    return quote(value, safe="")


def build_rtsp_url(cfg: dict[str, Any], secrets: dict[str, str]) -> str:
    camera = cfg["camera"]
    username = encode_rtsp_credential(get_secret(secrets, camera.get("username_env", "TAPO_RTSP_USER")))
    password = encode_rtsp_credential(get_secret(secrets, camera.get("password_env", "TAPO_RTSP_PASS")))
    host = camera["host"]
    port = int(camera.get("port", 554))
    path = camera.get("path", "/stream1")
    if not path.startswith("/"):
        path = f"/{path}"
    return f"rtsp://{username}:{password}@{host}:{port}{path}"


def ensure_recording_dirs(base_dir: Path, camera_name: str, days_ahead: int = 2) -> None:
    camera_dir = base_dir / camera_name
    camera_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.now().date()
    for offset in range(days_ahead + 1):
        (camera_dir / (today + timedelta(days=offset)).isoformat()).mkdir(parents=True, exist_ok=True)


def configure_timezone(cfg: dict[str, Any]) -> None:
    timezone = str(cfg.get("timezone", "Asia/Bangkok"))
    if os.name == "nt":
        # FFmpeg uses the Windows system time zone for strftime filenames.
        if timezone != "Asia/Bangkok":
            raise RuntimeError("Windows deployment requires Asia/Bangkok timezone")
        offset = datetime.now().astimezone().utcoffset()
        if offset != timedelta(hours=7):
            raise RuntimeError("Set Windows time zone to (UTC+07:00) Bangkok")
    else:
        os.environ["TZ"] = timezone
        if hasattr(time, "tzset"):
            time.tzset()


def refresh_recording_dirs(
    base_dir: Path, camera_name: str, stop_event: threading.Event
) -> None:
    # FFmpeg strftime expands filenames but does not create every date directory.
    while not stop_event.wait(60):
        try:
            ensure_recording_dirs(base_dir, camera_name)
        except OSError as exc:
            print(f"[{camera_name}] directory refresh failed: {exc}", flush=True)


def build_ffmpeg_cmd(cfg: dict[str, Any], rtsp_url: str) -> list[str]:
    camera_name = cfg["camera"].get("name", "tapo-c220")
    base_dir = Path(cfg.get("local_base_dir", "/recordings"))
    ensure_recording_dirs(base_dir, camera_name)

    segment_seconds = int(cfg.get("segment_minutes", 5)) * 60
    audio_enabled = bool(cfg.get("record_audio", True))
    audio_bitrate = str(cfg.get("audio_bitrate", "32k"))
    loglevel = str(cfg.get("ffmpeg_loglevel", "error"))
    rtsp_timeout_microseconds = str(int(cfg.get("rtsp_rw_timeout_seconds", cfg.get("rtsp_timeout_seconds", 30))) * 1_000_000)
    segment_format = str(cfg.get("recording_segment_format", "mp4")).lower()
    extension = "mkv" if segment_format == "mkv" else "mp4"

    output_pattern = str(
        base_dir
        / camera_name
        / "%Y-%m-%d"
        / f"{camera_name}_%Y-%m-%d_%H-%M-%S_TH.{extension}"
    )

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        loglevel,
        "-nostdin",
        "-rtsp_transport",
        "tcp",
        "-timeout",
        rtsp_timeout_microseconds,
        "-use_wallclock_as_timestamps",
        "1",
        "-fflags",
        "+genpts",
        "-i",
        rtsp_url,
        "-map",
        "0:v:0",
    ]

    if audio_enabled:
        cmd.extend([
            "-map",
            "0:a:0?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            audio_bitrate,
            "-af",
            "aresample=async=1:first_pts=0",
        ])
    else:
        cmd.extend(["-an", "-c:v", "copy"])

    if segment_format == "mkv":
        cmd.extend([
            "-f",
            "segment",
            "-segment_format",
            "matroska",
            "-segment_time",
            str(segment_seconds),
            "-segment_atclocktime",
            "1",
            "-reset_timestamps",
            "1",
            "-strftime",
            "1",
            output_pattern,
        ])
    else:
        cmd.extend([
            "-movflags",
            "+faststart",
            "-f",
            "segment",
            "-segment_format",
            "mp4",
            "-segment_time",
            str(segment_seconds),
            "-segment_atclocktime",
            "1",
            "-reset_timestamps",
            "1",
            "-strftime",
            "1",
            output_pattern,
        ])

    return cmd


def stop_process() -> None:
    global RUNNING_PROCESS
    STOP_EVENT.set()
    if RUNNING_PROCESS and RUNNING_PROCESS.poll() is None:
        if RUNNING_PROCESS.stdin is not None:
            try:
                # A private stdin pipe works without a shared Windows console.
                RUNNING_PROCESS.stdin.write(b"q\n")
                RUNNING_PROCESS.stdin.flush()
                RUNNING_PROCESS.wait(timeout=15)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                if RUNNING_PROCESS.poll() is None:
                    RUNNING_PROCESS.terminate()
            finally:
                try:
                    RUNNING_PROCESS.stdin.close()
                except OSError:
                    pass
        else:
            RUNNING_PROCESS.terminate()
        try:
            RUNNING_PROCESS.wait(timeout=15)
        except subprocess.TimeoutExpired:
            RUNNING_PROCESS.kill()
            RUNNING_PROCESS.wait(timeout=5)
    RUNNING_PROCESS = None


def handle_signal(signum: int, frame: Any) -> None:
    STOP_EVENT.set()


def stop_requested(stop_file: Path | None) -> bool:
    return STOP_EVENT.is_set() or (stop_file is not None and stop_file.exists())


def wait_for_exit(process: subprocess.Popen[bytes], stop_file: Path | None) -> int | None:
    while not stop_requested(stop_file):
        rc = process.poll()
        if rc is not None:
            return rc
        STOP_EVENT.wait(0.25)
    return None


def main() -> int:
    global RUNNING_PROCESS
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, handle_signal)

    cfg = load_json(CONFIG_PATH)
    secrets = load_env(SECRETS_PATH)
    configure_timezone(cfg)

    camera_name = cfg["camera"].get("name", "tapo-c220")
    base_dir = Path(cfg.get("local_base_dir", "/recordings"))
    rtsp_url = build_rtsp_url(cfg, secrets)
    retry_seconds = int(cfg.get("reconnect_delay_seconds", 10))
    if retry_seconds < 1:
        raise ValueError("reconnect_delay_seconds must be >= 1")
    ensure_recording_dirs(base_dir, camera_name)
    threading.Thread(
        target=refresh_recording_dirs,
        args=(base_dir, camera_name, STOP_EVENT),
        daemon=True,
        name=f"{camera_name}-date-directories",
    ).start()

    stop_path = os.environ.get("HOMECCTV_STOP_FILE")
    stop_file = Path(stop_path) if stop_path else None
    try:
        while not stop_requested(stop_file):
            ensure_recording_dirs(base_dir, camera_name)
            cmd = build_ffmpeg_cmd(cfg, rtsp_url)
            print(f"[{camera_name}] starting recorder", flush=True)
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            stdin = None
            if os.name == "nt":
                cmd[cmd.index("-nostdin")] = "-stdin"
                stdin = subprocess.PIPE
            RUNNING_PROCESS = subprocess.Popen(cmd, creationflags=flags, stdin=stdin)
            rc = wait_for_exit(RUNNING_PROCESS, stop_file)
            if stop_requested(stop_file):
                break
            if RUNNING_PROCESS.stdin is not None:
                RUNNING_PROCESS.stdin.close()
            RUNNING_PROCESS = None
            print(f"[{camera_name}] recorder exited with code {rc}; reconnecting in {retry_seconds}s", flush=True)
            deadline = time.monotonic() + retry_seconds
            while time.monotonic() < deadline and not stop_requested(stop_file):
                STOP_EVENT.wait(min(0.25, max(0.0, deadline - time.monotonic())))
    finally:
        stop_process()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
