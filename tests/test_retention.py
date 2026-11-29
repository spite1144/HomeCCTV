"""Non-destructive checks for cloud retention boundaries."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import retention


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "camera": {"name": "Garage"},
            "remote_base_dir": "gdrive:CCTV/Garage",
            "retention_days": 7,
        }

    def test_scopes_to_one_camera(self):
        self.assertEqual(
            retention.validate_remote_base("gdrive:CCTV/Garage", "Garage"),
            "gdrive:CCTV/Garage",
        )

    def test_rejects_drive_root(self):
        with self.assertRaises(ValueError):
            retention.validate_remote_base("gdrive:", "Garage")

    def test_rejects_other_camera(self):
        with self.assertRaises(ValueError):
            retention.validate_remote_base("gdrive:CCTV/Living", "Garage")

    def test_rejects_parent_directory_traversal(self):
        with self.assertRaises(ValueError):
            retention.validate_remote_base("gdrive:CCTV/../Garage", "Garage")

    def test_rejects_emby_path(self):
        with self.assertRaises(ValueError):
            retention.validate_remote_base("gdrive:EMBY/Garage", "Garage")

    def test_rejects_broad_remote_path(self):
        with self.assertRaises(ValueError):
            retention.validate_remote_base("gdrive:Garage", "Garage")

    def test_refuses_one_day_retention(self):
        cfg = dict(self.cfg, retention_days=1)
        with self.assertRaises(ValueError):
            retention.build_delete_cmd(cfg)

    def test_deletes_only_old_media_with_upper_limit(self):
        cmd = retention.build_delete_cmd(self.cfg)
        self.assertEqual(cmd[:3], ["rclone", "delete", "gdrive:CCTV/Garage"])
        self.assertIn("7d", cmd)
        self.assertIn("*.mkv", cmd)
        self.assertIn("*.mp4", cmd)
        self.assertIn("--max-delete", cmd)
        self.assertNotIn("rmdirs", cmd)
        self.assertNotIn("--dry-run", cmd)

    def test_dry_run_has_explicit_switch(self):
        cmd = retention.build_delete_cmd(self.cfg, dry_run=True)
        self.assertIn("--dry-run", cmd)

    def test_main_dry_run_passes_safe_arguments_to_mock(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "config.json"
            p.write_text(
                '{"camera":{"name":"Garage"},'
                '"remote_base_dir":"gdrive:CCTV-Test/Garage",'
                '"retention_days":7}', encoding="utf-8",
            )
            with patch.object(retention, "CONFIG_PATH", str(p)):
                with patch.dict(retention.os.environ, {"HOMECCTV_RETENTION_DRY_RUN": "1"}):
                    with patch.object(retention, "run_command", return_value=0) as run:
                        self.assertEqual(retention.main(), 0)
                        cmd = run.call_args.args[0]
                        self.assertIn("--dry-run", cmd)
                        self.assertEqual(cmd[2], "gdrive:CCTV-Test/Garage")


if __name__ == "__main__":
    unittest.main()
