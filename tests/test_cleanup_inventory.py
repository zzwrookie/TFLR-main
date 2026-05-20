import json
import tempfile
import unittest
from pathlib import Path

from scripts.tools.e3_cleanup_inventory import (
    archive_path_for,
    select_best_offline,
    select_best_online,
)


class CleanupInventoryTests(unittest.TestCase):
    def test_select_best_online_prefers_more_correct_then_fewer_false(self):
        entries = [
            {
                "dataset": "CLEARSCOPE_E3",
                "tag": "A",
                "metrics": {
                    "correct_event_alerts": 10,
                    "false_event_alerts": 100,
                    "correct_alert_ratio": 0.09,
                },
            },
            {
                "dataset": "CLEARSCOPE_E3",
                "tag": "B",
                "metrics": {
                    "correct_event_alerts": 10,
                    "false_event_alerts": 50,
                    "correct_alert_ratio": 0.16,
                },
            },
            {
                "dataset": "CLEARSCOPE_E3",
                "tag": "C",
                "metrics": {
                    "correct_event_alerts": 9,
                    "false_event_alerts": 1,
                    "correct_alert_ratio": 0.90,
                },
            },
        ]
        best = select_best_online(entries)
        self.assertEqual(best["tag"], "B")

    def test_select_best_offline_prefers_tp_then_fp_then_precision(self):
        entries = [
            {
                "dataset": "THEIA_E3",
                "tag": "LOW_FP",
                "metrics": {"tp": 70, "fp": 20, "precision": 0.77},
            },
            {
                "dataset": "THEIA_E3",
                "tag": "HIGH_TP",
                "metrics": {"tp": 72, "fp": 200, "precision": 0.26},
            },
        ]
        best = select_best_offline(entries)
        self.assertEqual(best["tag"], "HIGH_TP")

    def test_archive_path_preserves_original_relative_path(self):
        archived = archive_path_for(
            "outputs/results/tflr_light/OLD/eval.json",
            cleanup_date="20260515",
        )
        self.assertEqual(
            archived,
            "archive/cleanup_20260515/outputs/results/tflr_light/OLD/eval.json",
        )

    def test_inventory_fixture_can_be_written_as_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            data = {
                "keep_result_dirs": ["outputs/results/tflr_light/KEEP"],
                "archive_candidates": [
                    {
                        "path": "outputs/results/tflr_light/OLD",
                        "action": "archive",
                        "reason": "not selected",
                    }
                ],
            }
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["archive_candidates"][0]["action"], "archive")


if __name__ == "__main__":
    unittest.main()
