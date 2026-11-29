#!/usr/bin/env python3
"""Windows-native CCTV supervisor. Requires only the Python standard library."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CAMERAS = ("garage", "living")
GIB = 1024 ** 3
STOP = False


def acquire_single_instance(root: Path) -> Any:
    """Hold an OS-level lock until process exit to prevent duplicate recorders."""
    path = root / "logs" / "supervisor.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            if not handle.read(1):
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, ImportError):
        handle.close()
        raise RuntimeError("HomeCCTV supervisor is already running")
    return handle


def request_stop(*_args: Any) -> None:
    global STOP
    STOP = True


def load_configs(root: Path) -> dict[str, dict[str, Any]]:
    configs = {}
    for name in CAMERAS:
        path = root / "config" / f"config-{name}.json"
        with path.open(encoding="utf-8") as handle:
            cfg = json.load(handle)
        if cfg["camera"]["name"].lower() != name:
            raise ValueError(f"{path}: camera.name must be {name.title()}")
        local_base = Path(cfg["local_base_dir"])
        if not local_base.is_absolute():
            raise ValueError(f"{path}: local_base_dir must be absolute")
        if str(local_base.resolve()).lower() != str(
            (root / "recordings").resolve()
        ).lower():
            raise ValueError(f"{path}: local_base_dir must be {root / 'recordings'}")
        remote = str(cfg.get("remote_base_dir", ""))
        test_remote = f"gdrive:CCTV-Test/{name.title()}"
        live_remote = f"gdrive:CCTV/{name.title()}"
        if remote not in (test_remote, live_remote):
            raise ValueError(f"{path}: unexpected remote_base_dir {remote!r}")
        if remote == live_remote and not (root / "config" / "production.enabled").is_file():
            raise ValueError(
                f"{path}: production upload requires config/production.enabled"
            )
        configs[name] = cfg
    if configs["garage"]["local_base_dir"] != configs["living"]["local_base_dir"]:
        raise ValueError("Cameras must share a single recording root")
    return configs


def recording_usage_bytes(recordings: Path) -> int:
    total = 0
    if recordings.exists():
        for file in recordings.rglob("*"):
            if file.is_file() and file.suffix.lower() in (".mkv", ".mp4"):
                try:
                    total += file.stat().st_size
                except OSError:
                    continue
    return total


def has_recent_recording(folder: Path, freshness_seconds: int = 1200) -> bool:
    """A running FFmpeg process is not sufficient to prove video is flowing."""
    threshold = time.time() - freshness_seconds
    if not folder.exists():
        return False
    for file in folder.rglob("*"):
        if file.is_file() and file.suffix.lower() in (".mkv", ".mp4"):
            try:
                if file.stat().st_mtime >= threshold and file.stat().st_size > 0:
                    return True
            except OSError:
                pass
    return False


def disk_safe(recordings: Path, *, min_free_gib: int = 50,
              max_recordings_gib: int = 80) -> tuple[bool, dict[str, float]]:
    recordings.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(recordings).free
    used = recording_usage_bytes(recordings)
    safe = free >= min_free_gib * GIB and used < max_recordings_gib * GIB
    return safe, {
        "free_gib": round(free / GIB, 2),
        "recordings_gib": round(used / GIB, 2),
    }


def recorder_stop_file(root: Path, camera: str) -> Path:
    return root / "logs" / f"recorder-{camera}.stop"


def stop_child(child: subprocess.Popen[bytes] | None,
               stop_file: Path | None = None) -> None:
    if child is None:
        return
    if stop_file is not None:
        stop_file.touch()
    if child.poll() is not None:
        return
    try:
        if stop_file is not None:
            # Recorder owns FFmpeg and closes it before exiting.
            child.wait(timeout=45)
        elif os.name == "nt":
            child.send_signal(signal.CTRL_BREAK_EVENT)
            child.wait(timeout=25)
        else:
            child.terminate()
            child.wait(timeout=25)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        if child.poll() is None and os.name == "nt":
            # Scope emergency cleanup to this worker's process tree only.
            subprocess.run(
                ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=15, check=False,
            )
        if child.poll() is None:
            child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def spawn_child(root: Path, script: str, camera: str, log_path: Path
                ) -> tuple[subprocess.Popen[bytes], Any]:
    env = os.environ.copy()
    env["HOMECCTV_CONFIG"] = str(root / "config" / f"config-{camera}.json")
    env["HOMECCTV_SECRETS"] = str(root / "config" / "secrets.env")
    if script == "recorder.py":
        stop_file = recorder_stop_file(root, camera)
        stop_file.unlink(missing_ok=True)
        env["HOMECCTV_STOP_FILE"] = str(stop_file)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    stream = log_path.open("ab")
    try:
        process = subprocess.Popen(
            [sys.executable, "-u", str(root / "src" / script)],
            cwd=str(root), env=env, stdout=stream, stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        return process, stream
    except BaseException:
        stream.close()
        raise


def write_status(root: Path, status: dict[str, Any]) -> None:
    target = root / "logs" / "status.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(status, indent=2), encoding="utf-8")
    os.replace(temp, target)


def main(root: Path = ROOT) -> int:
    global STOP
    STOP = False
    single_instance = acquire_single_instance(root)
    try:
        return run_supervisor(root)
    finally:
        single_instance.close()


def run_supervisor(root: Path) -> int:
    configs = load_configs(root)
    if not (root / "config" / "secrets.env").is_file():
        raise FileNotFoundError("Missing local config/secrets.env")
    recordings = root / "recordings"
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    for name in CAMERAS:
        (recordings / name).mkdir(parents=True, exist_ok=True)

    # File-based stop command: avoids abruptly killing FFmpeg on Windows.
    stop_request = logs / "stop.request"
    stop_request.unlink(missing_ok=True)
    if os.name == "nt":
        signal.signal(signal.SIGBREAK, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    recorders: dict[str, subprocess.Popen[bytes]] = {}
    uploader: dict[str, subprocess.Popen[bytes]] = {}
    handles: dict[str, Any] = {}
    started: dict[str, float] = {}
    uploader_started: dict[str, float] = {}
    next_upload: dict[str, float] = {name: 0 for name in CAMERAS}
    try:
        while not STOP and not stop_request.exists():
            safe, disk = disk_safe(recordings)
            now = time.time()
            for name in CAMERAS:
                proc = recorders.get(name)
                stale = (
                    proc is not None and proc.poll() is None
                    and now - started.get(name, now) >= 1200
                    and not has_recent_recording(recordings / name)
                )
                if proc and (not safe or proc.poll() is not None or stale):
                    if stale:
                        print(f"[{name}] no recent video; restarting", flush=True)
                    stop_child(proc, recorder_stop_file(root, name))
                    recorders.pop(name, None)
                    handle = handles.pop(f"recorder-{name}", None)
                    if handle:
                        handle.close()
                if safe and name not in recorders:
                    try:
                        proc, stream = spawn_child(
                            root, "recorder.py", name, logs / f"recorder-{name}.log"
                        )
                        recorders[name] = proc
                        handles[f"recorder-{name}"] = stream
                        started[name] = now
                    except OSError as exc:
                        print(f"[{name}] recorder start failed: {exc}", flush=True)

                upload_proc = uploader.get(name)
                if upload_proc is not None:
                    if upload_proc.poll() is not None:
                        uploader.pop(name, None)
                        handle = handles.pop(f"uploader-{name}", None)
                        if handle:
                            handle.close()
                        next_upload[name] = now + 60
                    elif now - uploader_started.get(name, now) > 3600:
                        print(f"[{name}] uploader exceeded one hour", flush=True)
                        stop_child(upload_proc)
                if name not in uploader and now >= next_upload[name]:
                    try:
                        proc, stream = spawn_child(
                            root, "uploader.py", name, logs / f"uploader-{name}.log"
                        )
                        uploader[name] = proc
                        handles[f"uploader-{name}"] = stream
                        uploader_started[name] = now
                        next_upload[name] = now + 60
                    except OSError as exc:
                        print(f"[{name}] uploader start failed: {exc}", flush=True)
                        next_upload[name] = now + 60

            write_status(root, {
                "updated_at": datetime.now().astimezone().isoformat(),
                "pid": os.getpid(), "disk_safe": safe, **disk,
                "recorders": {name: proc.poll() is None for name, proc in recorders.items()},
                "uploaders": {name: proc.poll() is None for name, proc in uploader.items()},
            })
            for _ in range(30):
                if STOP or stop_request.exists():
                    break
                time.sleep(1)
    finally:
        for name in recorders:
            recorder_stop_file(root, name).touch()
        for name, proc in recorders.items():
            stop_child(proc, recorder_stop_file(root, name))
        for proc in uploader.values():
            stop_child(proc)
        for handle in handles.values():
            handle.close()
        write_status(root, {
            "updated_at": datetime.now().astimezone().isoformat(),
            "pid": os.getpid(), "stopped": True,
        })
        stop_request.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
