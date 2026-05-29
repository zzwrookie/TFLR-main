import csv
import tempfile
import unittest
from pathlib import Path

from scripts.tflr_light.causal_semantics_slim import SlimConfig, residual_text
from tflr_light.process_semantics import ProcessSemanticConfig
from tflr_light.semantic_slim import SemanticSketchSlim


class ExportResidualSemanticTraceTest(unittest.TestCase):
    def test_trace_row_uses_exact_semantic_sketch_tokens_without_labels(self) -> None:
        from scripts.tflr_light.export_residual_semantic_trace import build_trace_row

        row = {
            "event_index": 7,
            "timestamp_ns": 1523450000000000000,
            "src_idx": 101,
            "dst_idx": 202,
            "src_kind": "process",
            "dst_kind": "file",
            "object_type": "file",
            "action": "EVENT_READ",
            "src_summary": "process org.mozilla.fennec_firefox_dev",
            "dst_summary": "/data/data/org.mozilla.fennec_firefox_dev/cache/x",
            "dst_file_path": "/data/data/org.mozilla.fennec_firefox_dev/cache/x",
            "src_process_cmd": "org.mozilla.fennec_firefox_dev",
            "src_process_path": "",
            "dst_process_cmd": "",
            "dst_process_path": "",
            "label": 1,
        }
        config = SlimConfig(dataset="CLEARSCOPE_E3", latent_dim=8, max_tokens_per_node=8)
        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )
        sketch = SemanticSketchSlim(latent_dim=8, max_tokens=12)
        expected_text = residual_text(
            row,
            dataset=config.dataset,
            process_semantic_config=process_cfg,
            max_tokens_per_node=config.max_tokens_per_node,
        )
        expected_tokens = list(sketch._tokens(row["action"], row["object_type"], expected_text))

        trace_row = build_trace_row(row, config, process_cfg, sketch)

        self.assertEqual(trace_row["residual_text"], expected_text)
        self.assertEqual(trace_row["hash_tokens"].split(" "), expected_tokens)
        self.assertIn("org_mozilla", trace_row["hash_tokens"])
        self.assertIn("org_mozilla_cache", trace_row["hash_tokens"])
        self.assertNotIn("action:", trace_row["hash_tokens"])
        self.assertNotIn("object_type:", trace_row["hash_tokens"])
        self.assertNotIn("text:", trace_row["hash_tokens"])
        self.assertIn("=>", trace_row["token_projection"])
        self.assertIn(":", trace_row["nonzero_vector"])
        self.assertNotIn("label", trace_row)
        self.assertNotIn("is_correct_event_alert", trace_row)

    def test_write_trace_csv_preserves_header_for_manual_inspection(self) -> None:
        from scripts.tflr_light.export_residual_semantic_trace import (
            TRACE_FIELDS,
            write_trace_csv,
        )

        row = {field: "" for field in TRACE_FIELDS}
        row.update(
            {
                "event_index": 1,
                "action": "EVENT_READ",
                "residual_text": "process native_process system_server read file",
                "hash_tokens": "process native_process system_server read file",
            },
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "trace.csv"
            write_trace_csv(output_path, [row])
            with output_path.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))

        self.assertEqual(rows[0]["event_index"], "1")
        self.assertEqual(
            rows[0]["residual_text"],
            "process native_process system_server read file",
        )
        self.assertEqual(list(rows[0].keys()), list(TRACE_FIELDS))

    def test_theia_trace_defaults_to_fixed_netflow_policy(self) -> None:
        from scripts.tflr_light.export_residual_semantic_trace import build_trace_row

        row = {
            "event_index": 8,
            "timestamp_ns": 1,
            "src_idx": 10,
            "dst_idx": 20,
            "src_kind": "process",
            "dst_kind": "netflow",
            "object_type": "netflow",
            "action": "EVENT_CONNECT",
            "src_process_cmd": "firefox",
            "src_process_path": "/usr/bin/firefox",
            "dst_addr": "208.75.170.1",
            "dst_port": "80",
        }
        config = SlimConfig(dataset="THEIA_E3", latent_dim=8, max_tokens_per_node=8)
        sketch = SemanticSketchSlim(latent_dim=8, max_tokens=12)

        trace_row = build_trace_row(row, config, None, sketch)

        self.assertEqual(trace_row["dst_role"], "net|linux|netflow")
        self.assertEqual(
            trace_row["residual_text"],
            "process browser firefox event_connect netflow ip_public_or_external 208_75_170_1",
        )
        self.assertIn("ip_public_or_external", trace_row["residual_text"])
        self.assertIn("208_75_170_1", trace_row["residual_text"])
        self.assertNotIn("port_", trace_row["dst_role"])

    def test_write_trace_csv_with_fields_supports_malicious_pair_schema(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import MALICIOUS_PAIR_AUDIT_FIELDS
        from scripts.tflr_light.export_residual_semantic_trace import write_trace_csv_with_fields

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = Path(tmpdir) / "malicious_pairs.csv"
            write_trace_csv_with_fields(
                output_path,
                [
                    {
                        "dataset": "CADETS_E3",
                        "event_index": 1,
                        "event_label": "malicious",
                        "both_nodes_abnormal": True,
                        "residual_text": "process ssh_service sshd event_sendto netflow",
                    },
                ],
                MALICIOUS_PAIR_AUDIT_FIELDS,
            )
            with output_path.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))

        self.assertEqual(list(rows[0].keys()), list(MALICIOUS_PAIR_AUDIT_FIELDS))
        self.assertEqual(rows[0]["event_label"], "malicious")

    def test_balanced_trace_rows_keep_each_interaction_group(self) -> None:
        from scripts.tflr_light.export_residual_semantic_trace import collect_balanced_trace_rows

        rows = [
            {
                "event_index": 1,
                "timestamp_ns": 1,
                "src_idx": 1,
                "dst_idx": 2,
                "src_kind": "process",
                "dst_kind": "file",
                "object_type": "file",
                "action": "EVENT_READ",
                "src_process_cmd": "firefox",
                "dst_file_path": "/tmp/a",
                "label": "malicious",
            },
            {
                "event_index": 2,
                "timestamp_ns": 2,
                "src_idx": 1,
                "dst_idx": 3,
                "src_kind": "process",
                "dst_kind": "process",
                "object_type": "process",
                "action": "EVENT_FORK",
                "src_process_cmd": "cron",
                "dst_process_cmd": "sh",
            },
            {
                "event_index": 3,
                "timestamp_ns": 3,
                "src_idx": 1,
                "dst_idx": 4,
                "src_kind": "process",
                "dst_kind": "netflow",
                "object_type": "netflow",
                "action": "EVENT_SENDTO",
                "src_process_cmd": "nginx",
                "dst_addr": "81.49.200.166",
                "dst_port": "80",
            },
        ]
        config = SlimConfig(dataset="CADETS_E3", latent_dim=8, max_tokens_per_node=8)
        sketch = SemanticSketchSlim(latent_dim=8, max_tokens=12)

        output = list(
            collect_balanced_trace_rows(
                rows,
                config,
                None,
                sketch,
                "test",
                per_group=1,
                max_scan_events=100,
            ),
        )

        self.assertEqual([row["trace_group"] for row in output], [
            "process_file",
            "process_process",
            "process_netflow",
        ])
        self.assertNotIn("label", output[0])
        self.assertIn("netflow", output[2]["residual_text"])

    def test_balanced_trace_rows_respect_max_scan_events(self) -> None:
        from scripts.tflr_light.export_residual_semantic_trace import collect_balanced_trace_rows

        rows = [
            {
                "event_index": 1,
                "timestamp_ns": 1,
                "src_idx": 1,
                "dst_idx": 2,
                "src_kind": "process",
                "dst_kind": "file",
                "object_type": "file",
                "action": "EVENT_READ",
            },
            {
                "event_index": 2,
                "timestamp_ns": 2,
                "src_idx": 1,
                "dst_idx": 4,
                "src_kind": "process",
                "dst_kind": "netflow",
                "object_type": "netflow",
                "action": "EVENT_SENDTO",
            },
        ]
        config = SlimConfig(dataset="CADETS_E3", latent_dim=8, max_tokens_per_node=8)
        sketch = SemanticSketchSlim(latent_dim=8, max_tokens=12)

        output = list(
            collect_balanced_trace_rows(
                rows,
                config,
                None,
                sketch,
                "test",
                per_group=1,
                max_scan_events=1,
            ),
        )

        self.assertEqual(len(output), 1)
        self.assertEqual(output[0]["trace_group"], "process_file")


if __name__ == "__main__":
    unittest.main()
