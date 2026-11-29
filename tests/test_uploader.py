"""Offline uploader safety regression tests: never use a real Drive remote."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import uploader


class UploaderTests(unittest.TestCase):
    def test_missing_directory_is_empty(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(
                uploader.list_ready_media_files(Path(root) / "missing", 6), []
            )

    def test_age_filter_ignores_new_files_and_non_media(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            old = folder / "old.mkv"
            recent = folder / "current.mkv"
            note = folder / "note.txt"
            for file in [old, recent, note]:
                file.write_bytes(b"sample")
            old_time = time.time() - 600
            os.utime(old, (old_time, old_time))
            os.utime(note, (old_time, old_time))
            self.assertEqual(uploader.list_ready_media_files(folder, 6), [old])

    def test_remote_paths_are_posix_on_any_os(self):
        base = Path("recordings") / "Garage"
        file = base / "2026-11-29" / "Garage_2026-11-29_15-00-00_TH.mkv"
        self.assertEqual(
            uploader.remote_path_for_file("gdrive:CCTV-Test/Garage", base, file),
            "gdrive:CCTV-Test/Garage/2026-11-29/Garage_2026-11-29_15-00-00_TH.mkv",
        )

    def test_rclone_failure_never_verifies_success(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "video.mkv"
            file.write_bytes(b"data")
            with patch.object(uploader, "run_command", return_value=(1, "", "failure")):
                self.assertFalse(uploader.upload_file(file, "gdrive:CCTV-Test/video.mkv"))
            self.assertTrue(file.exists())

    def test_remote_size_mismatch_keeps_source(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "video.mkv"
            file.write_bytes(b"data")
            with patch.object(uploader, "run_command", return_value=(0, "", "")):
                with patch.object(uploader, "_remote_file_size", return_value=999):
                    self.assertFalse(uploader.upload_file(file, "gdrive:CCTV-Test/video.mkv"))
            self.assertTrue(file.exists())

    def test_correct_size_allows_verified_upload(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "video.mkv"
            file.write_bytes(b"data")
            with patch.object(uploader, "run_command", return_value=(0, "", "")):
                with patch.object(uploader, "_remote_file_size", return_value=4):
                    self.assertTrue(uploader.upload_file(file, "gdrive:CCTV-Test/video.mkv"))

    def test_file_must_be_stable(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root) / "video.mkv"
            file.write_bytes(b"data")
            old_time = time.time() - 600
            os.utime(file, (old_time, old_time))
            self.assertTrue(uploader.is_file_stable(file, 360, probe_delay=0))
            os.utime(file, None)
            self.assertFalse(uploader.is_file_stable(file, 360, probe_delay=0))

    def test_newest_segment_is_never_uploaded(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            date = base / "Garage" / "2026-11-29"
            date.mkdir(parents=True)
            newest = date / "latest.mkv"
            newest.write_bytes(b"data")
            old = time.time() - 3600
            os.utime(newest, (old, old))
            settings = base / "config.json"
            import json
            settings.write_text(json.dumps({
                "camera": {"name": "Garage"},
                "local_base_dir": str(base),
                "remote_base_dir": "gdrive:CCTV-Test/Garage",
                "upload_min_age_minutes": 6,
            }), encoding="utf-8")
            with patch.object(uploader, "CONFIG_PATH", str(settings)):
                with patch.object(uploader, "is_file_stable", return_value=True):
                    with patch.object(uploader, "is_valid_media", return_value=True):
                        with patch.object(uploader, "upload_file") as attempt:
                            self.assertEqual(uploader.main(), 0)
                            attempt.assert_not_called()
            self.assertTrue(newest.exists())

    def test_local_file_not_deleted_if_upload_unverified(self):
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            camera_dir = base / "Garage" / "2026-11-29"
            camera_dir.mkdir(parents=True)
            file = camera_dir / "test.mkv"
            file.write_bytes(b"data")
            old = time.time() - 600
            os.utime(file, (old, old))
            newest = camera_dir / "current.mkv"
            newest.write_bytes(b"currently open")
            settings = base / "config.json"
            settings.write_text(
                '{"camera":{"name":"Garage"},"local_base_dir":'
                + __import__("json").dumps(str(base))
                + ',"remote_base_dir":"gdrive:CCTV-Test/Garage","upload_min_age_minutes":6}',
                encoding="utf-8",
            )
            with patch.object(uploader, "CONFIG_PATH", str(settings)):
                with patch.object(uploader, "is_file_stable", return_value=True):
                    with patch.object(uploader, "is_valid_media", return_value=True):
                        with patch.object(uploader, "upload_file", return_value=False):
                            self.assertEqual(uploader.main(), 1)
            self.assertTrue(file.exists())


if __name__ == "__main__":
    unittest.main()
