"""Offline supervisor tests. No RTSP, rclone, FFmpeg, or Windows tasks."""
from __future__ import annotations

import json
import os
import sys
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import supervisor


class SupervisorTests(unittest.TestCase):
    def test_no_recent_recording_missing_folder(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(supervisor.has_recent_recording(Path(root) / "missing"))

    def test_detect_fresh_video(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "today" / "test.mkv"
            file.parent.mkdir()
            file.write_bytes(b"sample")
            self.assertTrue(supervisor.has_recent_recording(Path(root)))

    def test_reject_old_video(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "old.mkv"
            file.write_bytes(b"sample")
            old = time.time() - 3600
            os.utime(file, (old, old))
            self.assertFalse(supervisor.has_recent_recording(Path(root)))

    def test_recording_usage_excludes_non_media(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "a.mkv").write_bytes(b"one")
            (folder / "b.mp4").write_bytes(b"two")
            (folder / "other.txt").write_bytes(b"ignore")
            self.assertEqual(supervisor.recording_usage_bytes(folder), 6)

    def test_disk_policy_respects_recordings_cap(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "video.mkv").write_bytes(b"a")
            safe, values = supervisor.disk_safe(
                folder, min_free_gib=0, max_recordings_gib=0
            )
            self.assertFalse(safe)
            self.assertIn("recordings_gib", values)

    def test_status_written_atomically(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "logs").mkdir()
            supervisor.write_status(folder, {"pid": 42, "disk_safe": True})
            saved = json.loads((folder / "logs" / "status.json").read_text())
            self.assertEqual(saved["pid"], 42)
            self.assertTrue(saved["disk_safe"])

    def test_configuration_requires_correct_camera(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "config").mkdir()
            path = folder / "config" / "config-garage.json"
            path.write_text(json.dumps({
                "camera": {"name": "Living"},
                "local_base_dir": str(folder / "recordings"),
            }))
            with self.assertRaisesRegex(ValueError, "camera.name"):
                supervisor.load_configs(folder)

    def test_configuration_rejects_recordings_outside_root(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            config = folder / "config"
            config.mkdir()
            for name in ("garage", "living"):
                (config / f"config-{name}.json").write_text(json.dumps({
                    "camera": {"name": name.title()},
                    "local_base_dir": str(folder / "outside"),
                }))
            with self.assertRaisesRegex(ValueError, "local_base_dir"):
                supervisor.load_configs(folder)

    def test_refuse_production_upload_without_opt_in(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "config").mkdir()
            for name in ("garage", "living"):
                (folder / "config" / f"config-{name}.json").write_text(json.dumps({
                    "camera": {"name": name.title()},
                    "local_base_dir": str(folder / "recordings"),
                    "remote_base_dir": f"gdrive:CCTV/{name.title()}",
                }))
            with self.assertRaisesRegex(ValueError, "production upload"):
                supervisor.load_configs(folder)

    def test_testing_remote_is_allowed(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "config").mkdir()
            for name in ("garage", "living"):
                (folder / "config" / f"config-{name}.json").write_text(json.dumps({
                    "camera": {"name": name.title()},
                    "local_base_dir": str(folder / "recordings"),
                    "remote_base_dir": f"gdrive:CCTV-Test/{name.title()}",
                }))
            self.assertEqual(len(supervisor.load_configs(folder)), 2)

    def test_recorder_stop_file_allows_worker_to_exit(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "logs").mkdir()
            marker = supervisor.recorder_stop_file(folder, "garage")
            child = subprocess.Popen(
                [sys.executable, "-c",
                 "import pathlib,sys,time; p=pathlib.Path(sys.argv[1]); exec('while not p.exists(): time.sleep(0.05)')",
                 str(marker)],
            )
            try:
                supervisor.stop_child(child, marker)
                self.assertTrue(marker.exists())
                self.assertEqual(child.returncode, 0)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()

    def test_single_instance_lock(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            first = supervisor.acquire_single_instance(folder)
            try:
                with self.assertRaises(RuntimeError):
                    second = supervisor.acquire_single_instance(folder)
                    second.close()
            finally:
                first.close()


if __name__ == "__main__":
    unittest.main()
