"""Offline recorder regression tests: no cameras, tokens or Google Drive required."""
from __future__ import annotations

import sys
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import recorder


class RecorderTests(unittest.TestCase):
    def test_credentials_are_encoded(self):
        config = {"camera": {"host": "example.invalid", "port": 554, "path": "/stream1"}}
        url = recorder.build_rtsp_url(config, {
            "TAPO_RTSP_USER": "camera",
            "TAPO_RTSP_PASS": "a%b:c@d",
        })
        self.assertEqual(url, "rtsp://camera:a%25b%3Ac%40d@example.invalid:554/stream1")

    def test_command_copies_video_to_five_minute_mkv_segments(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = {
                "camera": {"name": "Garage"},
                "local_base_dir": folder,
                "recording_segment_format": "mkv",
                "segment_minutes": 5,
                "record_audio": True,
            }
            command = recorder.build_ffmpeg_cmd(cfg, "rtsp://example.invalid/stream1")
            self.assertEqual(command[command.index("-c:v") + 1], "copy")
            self.assertEqual(command[command.index("-segment_time") + 1], "300")
            self.assertEqual(command[command.index("-segment_format") + 1], "matroska")
            self.assertEqual(command[command.index("-strftime") + 1], "1")
            self.assertTrue(
                (Path(folder) / "Garage" / datetime.now().date().isoformat()).is_dir()
            )

    def test_date_directories_exist_for_three_days(self):
        with tempfile.TemporaryDirectory() as folder:
            recorder.ensure_recording_dirs(Path(folder), "Living")
            today = datetime.now().date()
            for offset in range(3):
                date_dir = (today + timedelta(days=offset)).isoformat()
                self.assertTrue((Path(folder) / "Living" / date_dir).is_dir())

    def test_windows_rejects_unsupported_timezone_without_changing_system(self):
        with patch.object(recorder.os, "name", "nt"):
            with self.assertRaisesRegex(RuntimeError, "Asia/Bangkok"):
                recorder.configure_timezone({"timezone": "Europe/London"})

    def test_stop_file_interrupts_wait_and_stdin_closes_child(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "stop"
            finished = Path(folder) / "finished"
            child = subprocess.Popen(
                [sys.executable, "-c",
                 "import sys,pathlib; assert sys.stdin.readline().strip() == 'q'; pathlib.Path(sys.argv[1]).write_text('closed')",
                 str(finished)],
                stdin=subprocess.PIPE,
            )
            recorder.STOP_EVENT.clear()
            try:
                with patch.object(recorder, "RUNNING_PROCESS", child):
                    marker.touch()
                    self.assertIsNone(recorder.wait_for_exit(child, marker))
                    recorder.stop_process()
                self.assertEqual(child.returncode, 0)
                self.assertEqual(finished.read_text(), "closed")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
                if child.stdin is not None:
                    child.stdin.close()
                recorder.STOP_EVENT.clear()

    def test_stop_without_running_ffmpeg_is_safe(self):
        with patch.object(recorder, "RUNNING_PROCESS", None):
            recorder.stop_process()
        recorder.STOP_EVENT.clear()


if __name__ == "__main__":
    unittest.main()
