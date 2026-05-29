from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from tflr_light.residual_embedding import ResidualEmbeddingConfig, build_residual_embedder
from tflr_light.phase3e_semantic_tables import (
    ORTHRUS10_ACTION_NAMES,
    build_action_embedding_table,
    build_node_action_coverage_audit,
    build_node_embedding_table,
    compute_node_action_target,
    save_action_embedding_table,
    save_node_action_coverage_audit,
    save_node_embedding_table,
)
from tflr_light.phase3e_word2vec import (
    ResidualWord2VecTokenAdapter,
    word2vec_adapter_fingerprint,
)


@unittest.skipUnless(importlib.util.find_spec("gensim"), "gensim is not installed")
class Phase3ESemanticTableTest(unittest.TestCase):
    def _trained_embedder(self):
        config = ResidualEmbeddingConfig(
            method="word2vec",
            latent_dim=8,
            word2vec_window=2,
            word2vec_min_count=1,
            word2vec_epochs=2,
            word2vec_workers=1,
            word2vec_seed=3,
        )
        embedder = build_residual_embedder(config)
        embedder.fit(
            [
                ["process", "file", "event_read"],
                ["process", "netflow", "event_connect"],
                ["file", "path_tmp", "event_write"],
                ["event", "open"],
                ["event", "read"],
                ["event", "write"],
                ["event", "execute"],
                ["event", "connect"],
                ["event", "sendto"],
                ["event", "recvfrom"],
                ["event", "sendmsg"],
                ["event", "recvmsg"],
                ["event", "clone"],
            ],
        )
        return embedder

    def test_residual_word2vec_adapter_uses_zero_for_oov(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")

        known = adapter.encode_tokens(["process", "file"])
        oov = adapter.encode_tokens(["definitely_missing_token"])

        self.assertEqual(known.shape, (8,))
        self.assertTrue(np.all(np.isfinite(known)))
        self.assertGreater(float(np.linalg.norm(known)), 0.0)
        np.testing.assert_allclose(oov, np.zeros((8,), dtype=np.float32))
        self.assertEqual(adapter.coverage(["process", "definitely_missing_token"])["known"], 1)

    def test_word2vec_adapter_fingerprint_is_stable_and_json_safe(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")

        first = word2vec_adapter_fingerprint(adapter)
        second = word2vec_adapter_fingerprint(adapter)
        encoded = json.dumps({"fingerprint": first})

        self.assertEqual(first, second)
        self.assertIsInstance(first, str)
        self.assertEqual(len(first), 64)
        self.assertIn(first, encoded)
        self.assertEqual(adapter.dim, 8)

    def test_word2vec_adapter_fingerprint_ignores_model_path(self) -> None:
        embedder = self._trained_embedder()
        first = word2vec_adapter_fingerprint(
            ResidualWord2VecTokenAdapter(embedder, model_path="first.pkl"),
        )
        second = word2vec_adapter_fingerprint(
            ResidualWord2VecTokenAdapter(embedder, model_path="second.pkl"),
        )

        self.assertEqual(first, second)

    def test_build_node_embedding_table_covers_event_stream_nodes_only(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")
        node_tokens = {
            10: ["process"],
            20: ["file", "missing_token"],
            30: ["missing_token"],
            40: ["netflow"],
        }
        split_node_ids = {
            "train": {10, 20},
            "validation": {20, 30},
            "test": {10},
        }

        table = build_node_embedding_table(
            node_tokens_by_id=node_tokens,
            split_node_ids=split_node_ids,
            adapter=adapter,
            src_node_ids={10, 30},
            dst_node_ids={20, 30},
        )

        self.assertEqual(set(table.node_id_to_idx), {10, 20, 30})
        self.assertNotIn(40, table.node_id_to_idx)
        self.assertEqual(table.embeddings.shape, (3, 8))
        self.assertEqual(table.meta["node_universe_source"], "event_stream_splits")
        self.assertEqual(table.meta["covered_splits"], "train,validation,test")
        self.assertEqual(table.meta["covered_split_names"], ["train", "validation", "test"])
        self.assertTrue(table.meta["covers_only_event_referenced_nodes"])
        self.assertFalse(table.meta["covers_full_db_node_table"])
        self.assertEqual(table.meta["num_nodes_total_in_node_table"], 3)
        self.assertEqual(table.meta["num_train_nodes"], 2)
        self.assertEqual(table.meta["num_validation_nodes"], 2)
        self.assertEqual(table.meta["num_test_nodes"], 1)
        self.assertEqual(table.meta["num_src_nodes"], 2)
        self.assertEqual(table.meta["num_dst_nodes"], 2)
        self.assertEqual(table.coverage["num_nodes_total"], 3)
        self.assertEqual(table.coverage["num_nodes_all_oov"], 1)
        self.assertEqual(table.coverage["num_nodes_partial_oov"], 1)
        self.assertEqual(table.coverage["zero_node_count"], 1)
        self.assertEqual(table.coverage["fallback_count"], 1)
        self.assertGreater(table.coverage["train_node_token_coverage"], 0.0)
        self.assertGreater(table.coverage["validation_node_token_coverage"], 0.0)
        self.assertGreater(table.coverage["test_node_token_coverage"], 0.0)
        self.assertGreater(table.coverage["all_node_token_coverage"], 0.0)
        np.testing.assert_allclose(
            table.embeddings[table.node_id_to_idx[30]],
            np.zeros((8,), dtype=np.float32),
        )
        audit = build_node_action_coverage_audit(table, build_action_embedding_table(adapter))
        self.assertEqual(audit["num_src_nodes"], 2)
        self.assertEqual(audit["num_dst_nodes"], 2)

    def test_action_embedding_table_and_target_mean(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")
        node_table = build_node_embedding_table(
            node_tokens_by_id={10: ["process"], 20: ["file"]},
            split_node_ids={"train": {10, 20}, "validation": set(), "test": set()},
            adapter=adapter,
        )
        action_table = build_action_embedding_table(adapter)

        self.assertEqual(action_table.embeddings.shape, (10, 8))
        self.assertEqual(
            ORTHRUS10_ACTION_NAMES,
            (
                "EVENT_CLONE",
                "EVENT_CONNECT",
                "EVENT_EXECUTE",
                "EVENT_OPEN",
                "EVENT_READ",
                "EVENT_RECVFROM",
                "EVENT_RECVMSG",
                "EVENT_SENDMSG",
                "EVENT_SENDTO",
                "EVENT_WRITE",
            ),
        )
        self.assertEqual(action_table.action_id_to_name[0], ORTHRUS10_ACTION_NAMES[0])
        self.assertEqual(set(action_table.name_to_action_id), set(ORTHRUS10_ACTION_NAMES))
        self.assertEqual(action_table.meta["action_count"], 10)
        action_id = action_table.name_to_action_id["EVENT_READ"]
        target = compute_node_action_target(
            node_table.embeddings,
            action_table.embeddings,
            node_table.node_id_to_idx[10],
            node_table.node_id_to_idx[20],
            action_id,
        )
        expected = (
            node_table.embeddings[node_table.node_id_to_idx[10]]
            + node_table.embeddings[node_table.node_id_to_idx[20]]
            + action_table.embeddings[action_id]
        ) / np.float32(3.0)

        np.testing.assert_allclose(target, expected)

    def test_compute_node_action_target_rejects_negative_src_index(self) -> None:
        node_embeddings = np.zeros((2, 8), dtype=np.float32)
        action_embeddings = np.zeros((10, 8), dtype=np.float32)

        with self.assertRaisesRegex(IndexError, "src_node_idx"):
            compute_node_action_target(
                node_embeddings,
                action_embeddings,
                -1,
                1,
                0,
            )

    def test_compute_node_action_target_rejects_too_large_action_id(self) -> None:
        node_embeddings = np.zeros((2, 8), dtype=np.float32)
        action_embeddings = np.zeros((10, 8), dtype=np.float32)

        with self.assertRaisesRegex(IndexError, "action_id"):
            compute_node_action_target(
                node_embeddings,
                action_embeddings,
                0,
                1,
                10,
            )

    def test_save_helpers_write_json_safe_sidecars(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")
        node_table = build_node_embedding_table(
            node_tokens_by_id={10: ["process"], 20: ["file"]},
            split_node_ids={"train": {10}, "validation": {20}, "test": set()},
            adapter=adapter,
        )
        node_table.coverage["covered_split_names"] = ["mutated"]
        action_table = build_action_embedding_table(adapter)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            node_paths = save_node_embedding_table(node_table, root / "nodes")
            action_paths = save_action_embedding_table(action_table, root / "actions")

            self.assertTrue(Path(node_paths["node_embeddings"]).exists())
            self.assertTrue(Path(node_paths["node_id_to_idx"]).exists())
            node_meta = json.loads(Path(node_paths["node_embedding_meta"]).read_text())
            action_map = json.loads(Path(action_paths["action_id_to_name"]).read_text())
            action_meta = json.loads(Path(action_paths["action_embedding_meta"]).read_text())

        self.assertEqual(node_meta["num_nodes_total"], 2)
        self.assertEqual(node_meta["covered_split_names"], ["train", "validation", "test"])
        self.assertEqual(action_map["0"], "EVENT_CLONE")
        self.assertEqual(action_meta["action_count"], 10)

    def test_combined_coverage_audit_includes_node_and_action_fields(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")
        node_table = build_node_embedding_table(
            node_tokens_by_id={
                10: ["process"],
                20: ["file", "missing_token"],
                30: ["missing_token"],
            },
            split_node_ids={"train": {10, 20}, "validation": {30}, "test": {10}},
            adapter=adapter,
            src_node_ids={10, 30},
            dst_node_ids={20},
        )
        action_table = build_action_embedding_table(adapter)

        audit = build_node_action_coverage_audit(node_table, action_table)

        self.assertEqual(audit["node_universe_source"], "event_stream_splits")
        self.assertEqual(audit["covered_splits"], "train,validation,test")
        self.assertTrue(audit["covers_only_event_referenced_nodes"])
        self.assertFalse(audit["covers_full_db_node_table"])
        self.assertEqual(audit["num_nodes_total"], 3)
        self.assertEqual(audit["num_nodes_total_in_node_table"], 3)
        self.assertEqual(audit["num_train_nodes"], 2)
        self.assertEqual(audit["num_validation_nodes"], 1)
        self.assertEqual(audit["num_test_nodes"], 1)
        self.assertEqual(audit["num_src_nodes"], 2)
        self.assertEqual(audit["num_dst_nodes"], 1)
        self.assertEqual(audit["num_nodes_all_oov"], 1)
        self.assertEqual(audit["num_nodes_partial_oov"], 1)
        self.assertEqual(audit["zero_node_count"], 1)
        self.assertEqual(audit["fallback_count"], 1)
        self.assertIn("train_node_token_coverage", audit)
        self.assertIn("validation_node_token_coverage", audit)
        self.assertIn("test_node_token_coverage", audit)
        self.assertIn("all_node_token_coverage", audit)
        self.assertIn("action_token_coverage", audit)
        self.assertGreater(audit["action_token_coverage"], 0.0)
        self.assertEqual(audit["node_word2vec_source"], "residual_pretrained")
        self.assertEqual(audit["word2vec_fingerprint"], node_table.meta["word2vec_fingerprint"])

    def test_combined_coverage_audit_does_not_alias_or_overwrite_meta(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")
        node_table = build_node_embedding_table(
            node_tokens_by_id={10: ["process"], 20: ["file"]},
            split_node_ids={"train": {10}, "validation": {20}, "test": set()},
            adapter=adapter,
        )
        node_table.coverage["covered_split_names"] = ["mutated"]
        audit = build_node_action_coverage_audit(
            node_table,
            build_action_embedding_table(adapter),
        )

        self.assertEqual(audit["covered_split_names"], ["train", "validation", "test"])
        self.assertIsNot(audit["covered_split_names"], node_table.meta["covered_split_names"])
        node_table.meta["covered_split_names"].append("changed")
        self.assertEqual(audit["covered_split_names"], ["train", "validation", "test"])

    def test_save_combined_coverage_audit_uses_default_filename(self) -> None:
        adapter = ResidualWord2VecTokenAdapter(self._trained_embedder(), model_path="model.pkl")
        node_table = build_node_embedding_table(
            node_tokens_by_id={10: ["process"], 20: ["file"]},
            split_node_ids={"train": {10}, "validation": {20}, "test": set()},
            adapter=adapter,
        )
        audit = build_node_action_coverage_audit(
            node_table,
            build_action_embedding_table(adapter),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            audit_path = save_node_action_coverage_audit(audit, Path(tmpdir))
            loaded = json.loads(Path(audit_path).read_text())

        self.assertEqual(
            Path(audit_path).name,
            "phase3e_residual_word2vec_node_action_coverage_audit.json",
        )
        self.assertEqual(loaded["num_nodes_total"], 2)
        self.assertIn("action_token_coverage", loaded)


if __name__ == "__main__":
    unittest.main()
