from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from scripts.tflr_light.summarize_causal_semantics_slim_ablation import (
    main,
    parse_args,
    summarize,
)


class CausalSemanticsSlimAblationSummaryTest(unittest.TestCase):
    def test_summarize_writes_required_eval_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_dir = (
                root
                / "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_res_base_conf_BUDGET1000_1P2M"
            )
            result_dir.mkdir()
            payload = {
                "config": {
                    "dataset": "CLEARSCOPE_E3",
                    "out_tag": result_dir.name,
                    "event_score_mode": "sem_res",
                    "node_pool_score_mode": "base_conf",
                    "expected_event_alert_budget": 1000.0,
                    "expected_alert_horizon_events": 1200000,
                },
                "primary_online_metrics": {
                    "event_alerts": {
                        "count": 10,
                        "tp": 2,
                        "fp": 8,
                        "ratio": 0.2,
                    },
                    "confirmed_event_alerts": {
                        "count": 4,
                        "tp": 1,
                        "fp": 3,
                        "ratio": 0.25,
                    },
                    "node_pool_topk": {
                        "top100": {
                            "count": 100,
                            "tp": 3,
                            "fp": 97,
                            "precision": 0.03,
                        }
                    },
                },
                "runtime": {
                    "elapsed_seconds": 12.5,
                    "events_scored": 1000,
                    "throughput_events_per_second": 80.0,
                },
                "timing": {
                    "train_seconds": 1.0,
                    "validation_seconds": 2.0,
                    "test_scoring_seconds": 3.0,
                    "label_attach_seconds": 4.0,
                    "csv_write_seconds": 5.0,
                    "post_stream_output_seconds": 6.0,
                },
                "memory": {
                    "rss_after_test_cleanup_mb": 111.0,
                    "rss_test_peak_mb": 222.0,
                    "process_peak_rss_mb": 333.0,
                    "state_slots": 44,
                    "state_array_mb": 55.0,
                },
                "cache": {"hit": True},
                "db_stream_mode_requested": "auto",
                "db_stream_mode_actual": "temp_table",
                "db_stream_mode_fallback_reason": "",
                "split_source": "slim_split_override",
                "slim_split_override": True,
                "year_month": "2018-04",
                "train_days": [2, 3],
                "validation_days": [10],
                "test_days": [11, 12],
            }
            (result_dir / "eval_causal_semantics_slim.json").write_text(
                json.dumps(payload),
                encoding="utf-8",
            )
            out_csv = root / "summary.csv"

            result = summarize(root, out_csv)

            rows = self._read_rows(out_csv)

        self.assertEqual(result.rows_written, 1)
        self.assertEqual(result.skipped_invalid_json_count, 0)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["dataset"], "CLEARSCOPE_E3")
        self.assertEqual(row["out_tag"], result_dir.name)
        self.assertEqual(row["event_score_mode"], "sem_res")
        self.assertEqual(row["node_pool_score_mode"], "base_conf")
        self.assertEqual(row["expected_event_alert_budget"], "1000.0")
        self.assertEqual(row["expected_alert_horizon_events"], "1200000")
        self.assertEqual(row["test_events"], "1000")
        self.assertEqual(row["events_scored"], "1000")
        self.assertEqual(row["event_tp"], "2")
        self.assertEqual(row["event_fp"], "8")
        self.assertEqual(row["event_count"], "10")
        self.assertEqual(row["event_ratio"], "0.2")
        self.assertEqual(row["confirmed_event_tp"], "1")
        self.assertEqual(row["confirmed_event_fp"], "3")
        self.assertEqual(row["confirmed_event_count"], "4")
        self.assertEqual(row["confirmed_event_ratio"], "0.25")
        self.assertEqual(row["node_top100_tp"], "3")
        self.assertEqual(row["node_top100_fp"], "97")
        self.assertEqual(row["node_top100_count"], "100")
        self.assertEqual(row["node_top100_precision"], "0.03")
        self.assertEqual(row["runtime_elapsed_seconds"], "12.5")
        self.assertEqual(row["throughput_events_per_second"], "80.0")
        self.assertEqual(row["timing_train_seconds"], "1.0")
        self.assertEqual(row["timing_validation_seconds"], "2.0")
        self.assertEqual(row["timing_test_scoring_seconds"], "3.0")
        self.assertEqual(row["timing_label_attach_seconds"], "4.0")
        self.assertEqual(row["timing_csv_write_seconds"], "5.0")
        self.assertEqual(row["timing_post_stream_output_seconds"], "6.0")
        self.assertEqual(row["rss_after_test_cleanup_mb"], "111.0")
        self.assertEqual(row["rss_test_peak_mb"], "222.0")
        self.assertEqual(row["process_peak_rss_mb"], "333.0")
        self.assertEqual(row["state_slots"], "44")
        self.assertEqual(row["state_array_mb"], "55.0")
        self.assertEqual(row["db_stream_mode_requested"], "auto")
        self.assertEqual(row["db_stream_mode_actual"], "temp_table")
        self.assertEqual(row["db_stream_mode_fallback_reason"], "")
        self.assertEqual(row["split_source"], "slim_split_override")
        self.assertEqual(row["slim_split_override"], "True")
        self.assertEqual(row["year_month"], "2018-04")
        self.assertEqual(row["train_days"], "[2,3]")
        self.assertEqual(row["validation_days"], "[10]")
        self.assertEqual(row["test_days"], "[11,12]")
        self.assertEqual(row["cache_hit"], "True")

    def test_summarize_uses_empty_and_zero_defaults_for_missing_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_dir = root / "CADETS_E3_CAUSAL_SEMANTICS_SLIM_sem_only_base_BUDGET1000"
            result_dir.mkdir()
            (result_dir / "eval_causal_semantics_slim.json").write_text(
                "{}",
                encoding="utf-8",
            )
            out_csv = root / "summary.csv"

            result = summarize(root, out_csv)

            rows = self._read_rows(out_csv)

        self.assertEqual(result.rows_written, 1)
        row = rows[0]
        self.assertEqual(row["dataset"], "")
        self.assertEqual(row["out_tag"], result_dir.name)
        self.assertEqual(row["event_score_mode"], "")
        self.assertEqual(row["expected_event_alert_budget"], "0")
        self.assertEqual(row["event_tp"], "0")
        self.assertEqual(row["event_ratio"], "0")
        self.assertEqual(row["node_top100_tp"], "0")
        self.assertEqual(row["runtime_elapsed_seconds"], "0")
        self.assertEqual(row["db_stream_mode_requested"], "")
        self.assertEqual(row["train_days"], "[]")

    def test_summarize_warns_and_skips_invalid_json_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            valid_dir = root / "THEIA_E3_CAUSAL_SEMANTICS_SLIM_res_only_base_BUDGET1000"
            invalid_dir = root / "CADETS_E3_CAUSAL_SEMANTICS_SLIM_sem_res_base_BUDGET1000"
            valid_dir.mkdir()
            invalid_dir.mkdir()
            (valid_dir / "eval_causal_semantics_slim.json").write_text(
                json.dumps({"config": {"dataset": "THEIA_E3"}}),
                encoding="utf-8",
            )
            (invalid_dir / "eval_causal_semantics_slim.json").write_text(
                "{truncated",
                encoding="utf-8",
            )
            out_csv = root / "summary.csv"

            with self.assertLogs(
                "scripts.tflr_light.summarize_causal_semantics_slim_ablation",
                level="WARNING",
            ) as logs:
                result = summarize(root, out_csv)

            rows = self._read_rows(out_csv)

        self.assertEqual(result.rows_written, 1)
        self.assertEqual(result.skipped_invalid_json_count, 1)
        self.assertIn("Skipping invalid eval JSON", "\n".join(logs.output))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["dataset"], "THEIA_E3")

    def test_summarize_can_fail_on_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_dir = root / "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_res_base_BUDGET1000"
            result_dir.mkdir()
            (result_dir / "eval_causal_semantics_slim.json").write_text(
                "{truncated",
                encoding="utf-8",
            )

            with self.assertRaises(ValueError):
                summarize(root, root / "summary.csv", strict_json=True)

    def test_parse_args_accepts_glob_and_strict_json(self) -> None:
        args = parse_args(
            [
                "--result_root",
                "/tmp/results",
                "--glob",
                "custom/*/eval_causal_semantics_slim.json",
                "--output_csv",
                "/tmp/summary.csv",
                "--strict_json",
            ]
        )

        self.assertEqual(args.result_root, "/tmp/results")
        self.assertEqual(args.glob, "custom/*/eval_causal_semantics_slim.json")
        self.assertEqual(args.output_csv, "/tmp/summary.csv")
        self.assertTrue(args.strict_json)

    def test_main_defaults_output_csv_to_result_root_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_dir = root / "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_res_base_BUDGET1000"
            result_dir.mkdir()
            (result_dir / "eval_causal_semantics_slim.json").write_text(
                json.dumps({"config": {"dataset": "CLEARSCOPE_E3"}}),
                encoding="utf-8",
            )
            out_csv = root / "ablation_summary.csv"

            status = main(["--result_root", str(root)])

            rows = self._read_rows(out_csv)

        self.assertEqual(status, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["dataset"], "CLEARSCOPE_E3")

    def test_broad_glob_excludes_existing_output_csv_even_in_strict_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_dir = root / "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_res_base_BUDGET1000"
            result_dir.mkdir()
            (result_dir / "eval_causal_semantics_slim.json").write_text(
                json.dumps({"config": {"dataset": "CLEARSCOPE_E3"}}),
                encoding="utf-8",
            )
            out_csv = root / "ablation_summary.csv"
            out_csv.write_text("old summary csv,not json\n", encoding="utf-8")

            result = summarize(
                root,
                out_csv,
                glob_pattern="**/*",
                strict_json=True,
            )

            rows = self._read_rows(out_csv)

        self.assertEqual(result.files_seen, 1)
        self.assertEqual(result.skipped_invalid_json_count, 0)
        self.assertEqual(result.rows_written, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["dataset"], "CLEARSCOPE_E3")

    def test_absolute_recursive_glob_finds_nested_eval_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_dir = (
                root
                / "nested"
                / "CADETS_E3_CAUSAL_SEMANTICS_SLIM_sem_only_base_BUDGET1000"
            )
            result_dir.mkdir(parents=True)
            (result_dir / "eval_causal_semantics_slim.json").write_text(
                json.dumps({"config": {"dataset": "CADETS_E3"}}),
                encoding="utf-8",
            )
            out_csv = root / "summary.csv"

            result = summarize(
                root,
                out_csv,
                glob_pattern=str(root / "**" / "eval_causal_semantics_slim.json"),
            )

            rows = self._read_rows(out_csv)

        self.assertEqual(result.files_seen, 1)
        self.assertEqual(result.rows_written, 1)
        self.assertEqual(rows[0]["dataset"], "CADETS_E3")

    def _read_rows(self, path: Path) -> list[dict[str, str]]:
        with path.open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))


if __name__ == "__main__":
    unittest.main()
