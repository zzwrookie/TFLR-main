import json
import tempfile
import unittest
from pathlib import Path

from scripts.tools.archive_cleanup_candidates import archive_candidates


class ArchiveCleanupCandidatesTests(unittest.TestCase):
    def test_dry_run_does_not_move_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "outputs/results/tflr_light/OLD"
            old.mkdir(parents=True)
            (old / "eval.json").write_text("{}", encoding="utf-8")
            inventory = root / "inventory.json"
            inventory.write_text(
                json.dumps(
                    {
                        "archive_candidates": [
                            {
                                "path": "outputs/results/tflr_light/OLD",
                                "action": "archive",
                                "category": "result_dir",
                                "reason": "not selected",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            moved = archive_candidates(
                repo_root=root,
                inventory_path=inventory,
                cleanup_date="20260515",
                apply=False,
            )
            self.assertEqual(len(moved), 1)
            self.assertTrue(old.exists())

    def test_apply_moves_to_archive_preserving_relative_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "ground_truth/E5-CADETS"
            old.mkdir(parents=True)
            (old / "node.csv").write_text("node\n", encoding="utf-8")
            inventory = root / "inventory.json"
            inventory.write_text(
                json.dumps(
                    {
                        "archive_candidates": [
                            {
                                "path": "ground_truth/E5-CADETS",
                                "action": "archive",
                                "category": "e5_ground_truth",
                                "reason": "background only",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            moved = archive_candidates(
                repo_root=root,
                inventory_path=inventory,
                cleanup_date="20260515",
                apply=True,
            )
            archived = root / "archive/cleanup_20260515/ground_truth/E5-CADETS"
            self.assertEqual(len(moved), 1)
            self.assertFalse(old.exists())
            self.assertTrue((archived / "node.csv").exists())
            self.assertTrue((root / "archive/cleanup_20260515/MANIFEST.json").exists())


if __name__ == "__main__":
    unittest.main()
