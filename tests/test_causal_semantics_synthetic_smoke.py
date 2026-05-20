import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CausalSemanticsSyntheticSmokeTests(unittest.TestCase):
    def test_synthetic_smoke_writes_core_outputs_without_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = [
                sys.executable,
                "scripts/tflr_light/causal_semantics.py",
                "--dataset",
                "SYNTHETIC_E3_SMOKE",
                "--out_tag",
                "SYNTHETIC_SMOKE",
                "--result_root",
                tmp,
                "--synthetic_smoke",
                "--max_test_events",
                "12",
                "--print_summary",
            ]
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            completed = subprocess.run(
                cmd,
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
            )
            self.assertIn("eval_causal_semantics.json", completed.stdout)
            result_dir = Path(tmp) / "SYNTHETIC_SMOKE"
            eval_path = result_dir / "eval_causal_semantics.json"
            event_alerts = result_dir / "online_event_alerts.csv"
            node_pool = result_dir / "final_node_pool_alerts.csv"
            ranked = result_dir / "causal_semantics_ranked.csv"
            self.assertTrue(eval_path.exists())
            self.assertTrue(event_alerts.exists())
            self.assertTrue(node_pool.exists())
            self.assertTrue(ranked.exists())
            data = json.loads(eval_path.read_text(encoding="utf-8"))
            self.assertEqual(data["dataset"], "SYNTHETIC_E3_SMOKE")
            self.assertEqual(data["method"], "causal_semantics_synthetic_smoke")
            self.assertFalse(data["leakage_check"]["test_labels_used_before_scoring"])
            with event_alerts.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertGreaterEqual(len(rows), 1)
            self.assertIn("event_score", rows[0])


if __name__ == "__main__":
    unittest.main()
