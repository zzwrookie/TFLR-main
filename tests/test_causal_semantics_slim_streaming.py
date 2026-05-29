from __future__ import annotations

import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import scripts.tflr_light.causal_semantics_slim as slim_module

from scripts.tflr_light.causal_semantics_slim import (
    CHECKPOINT_RAW_FIELDS,
    EVENT_RAW_FIELDS,
    NODE_RAW_FIELDS,
    SlimConfig,
    calibrate_from_stream,
    derive_event_calibration,
    load_sspm_checkpoint,
    run_synthetic_smoke,
    save_sspm_checkpoint,
    synthetic_rows,
    train_from_stream,
    train_stream_event_from_factory,
    _alert_event_indices,
    _write_outputs,
    _score_test_stream,
)
from tflr_light.lowrank_slim import SSPMLowRankConfig, SSPMLowRankModel
from tflr_light.phase3e_event_index import EVENT_INDEX_DTYPE
from tflr_light.residual_embedding import ResidualEmbeddingConfig, build_residual_embedder


MINIMAL_DEFAULT_OUTPUTS = {
    "eval_causal_semantics_slim.json",
    "online_event_alerts.raw.csv",
    "final_node_pool_alerts.raw.csv",
    "node_pool_checkpoints.raw.csv",
    "online_event_alerts.csv",
    "online_node_alerts.csv",
    "final_node_pool_alerts.csv",
    "node_pool_checkpoints.csv",
    "profiling.csv",
    "profiling_sspm.raw.csv",
    "metrics.json",
    "config_effective.yaml",
    "online_node_alerts_strict.csv",
    "online_node_alerts_relaxed.csv",
    "alert_feature_dump.csv",
    "fp_tp_categorical_lift.csv",
    "fp_tp_numeric_summary.csv",
    "ofsm_alert_merge_analysis.csv",
}


def _run_synthetic_smoke_quiet(config: SlimConfig) -> Path:
    with contextlib.redirect_stderr(io.StringIO()):
        return run_synthetic_smoke(config)


def _score_synthetic_stream(
    tmpdir: str,
    out_tag: str,
    compat_in_memory_outputs: bool,
) -> tuple[dict, Path]:
    config = SlimConfig(
        dataset="SYNTHETIC_E3_SMOKE",
        out_tag=out_tag,
        result_root=tmpdir,
        synthetic_smoke=True,
        progress_interval_events=0,
        compat_in_memory_outputs=compat_in_memory_outputs,
    )
    train_rows, validation_rows, test_rows = synthetic_rows()
    model, sketch, _train_count = train_from_stream(train_rows, config)
    residual_raw, _validation_count = calibrate_from_stream(
        validation_rows,
        config,
        model,
        sketch,
    )
    calibration = derive_event_calibration(
        residual_raw,
        config.event_score_mode,
        config.expected_event_alert_budget,
        config.expected_alert_horizon_events,
    )
    residual_scores = calibration.residual_sorted
    threshold = calibration.threshold
    output_dir = Path(tmpdir) / out_tag

    with contextlib.redirect_stderr(io.StringIO()):
        stream_outputs = _score_test_stream(
            config,
            sketch,
            model,
            test_rows,
            residual_scores,
            threshold,
            output_dir=output_dir,
        )

    return stream_outputs, output_dir


def _write_header_only_csv(path: Path, fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()


def _write_rows_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _minimal_eval_payload() -> dict:
    return {
        "timing": {},
        "config": {"node_pool_topk_values": "1,2"},
        "output_mode": {},
        "leakage_check": {},
        "primary_online_metrics": {},
    }


class CausalSemanticsSlimStreamingTest(unittest.TestCase):
    def _phase3e_event_index(self) -> np.ndarray:
        event_index = np.zeros((3,), dtype=EVENT_INDEX_DTYPE)
        event_index["event_id"] = [1, 2, 3]
        event_index["src_node_idx"] = [0, 0, 1]
        event_index["dst_node_idx"] = [1, 1, 0]
        event_index["action_id"] = [0, 4, 0]
        event_index["src_type_id"] = [0, 0, 1]
        event_index["dst_type_id"] = [1, 1, 0]
        return event_index

    def _phase3e_node_embeddings(self) -> np.ndarray:
        node_embeddings = np.zeros((2, 4), dtype=np.float32)
        node_embeddings[0, 0] = 1.0
        node_embeddings[1, 1] = 1.0
        return node_embeddings

    def _phase3e_action_embeddings(self) -> np.ndarray:
        action_embeddings = np.zeros((10, 4), dtype=np.float32)
        action_embeddings[0, 2] = 1.0
        action_embeddings[4, 3] = 1.0
        return action_embeddings

    def _phase3e_model(self, update_gate_mode: str = "none") -> SSPMLowRankModel:
        return SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                target_dim=4,
                state_dim=4,
                rank=2,
                context_mode="with_action",
                context_action_mode="raw_orthrus10",
                global_context_mode="no_global",
                state_memory_policy="legacy",
                update_gate_mode=update_gate_mode,
            ),
        )

    def test_phase3e_target_helper_matches_node_action_mean(self) -> None:
        event_index = self._phase3e_event_index()
        node_embeddings = self._phase3e_node_embeddings()
        action_embeddings = self._phase3e_action_embeddings()

        target = slim_module._phase3e_target_from_index_row(
            event_index[1],
            node_embeddings,
            action_embeddings,
        )

        expected = (
            node_embeddings[0]
            + node_embeddings[1]
            + action_embeddings[4]
        ) / np.float32(3.0)
        np.testing.assert_allclose(target, expected.astype(np.float32))

    def test_phase3e_fields_helper_maps_raw_action_and_rejects_invalid_action(self) -> None:
        event_index = self._phase3e_event_index()

        fields = slim_module._phase3e_fields_from_index_row(event_index[1])

        self.assertEqual(fields["info_src"], 0)
        self.assertEqual(fields["info_dst"], 1)
        self.assertEqual(fields["src_type"], 0)
        self.assertEqual(fields["dst_type"], 1)
        self.assertEqual(fields["info_src_type"], 0)
        self.assertEqual(fields["info_dst_type"], 1)
        self.assertEqual(fields["action_id"], 4)
        self.assertEqual(fields["raw_action"], "EVENT_READ")
        self.assertEqual(fields["action"], "EVENT_READ")
        self.assertIn(fields["raw_action"], slim_module.ORTHRUS10_EVENT_TYPES)
        self.assertNotIn("label", fields)

        event_index[0]["action_id"] = 10
        with self.assertRaisesRegex(ValueError, "invalid action_id"):
            slim_module._phase3e_fields_from_index_row(event_index[0])

    def test_phase3e_fields_helper_rejects_invalid_type_ids(self) -> None:
        event_index = self._phase3e_event_index()
        event_index[0]["src_type_id"] = 99

        with self.assertRaisesRegex(ValueError, "invalid src_type_id"):
            slim_module._phase3e_fields_from_index_row(event_index[0])

        event_index = self._phase3e_event_index()
        event_index[0]["dst_type_id"] = 99

        with self.assertRaisesRegex(ValueError, "invalid dst_type_id"):
            slim_module._phase3e_fields_from_index_row(event_index[0])

    def test_phase3e_fields_helper_rejects_wrong_structured_dtype(self) -> None:
        wrong_dtype = np.dtype(
            [
                ("event_id", "<i8"),
                ("src_node_idx", "<i8"),
                ("dst_node_idx", "<i4"),
                ("action_id", "<i2"),
                ("src_type_id", "i1"),
                ("dst_type_id", "i1"),
            ],
        )
        row = np.zeros((1,), dtype=wrong_dtype)[0]
        row["event_id"] = 1
        row["src_node_idx"] = 0
        row["dst_node_idx"] = 1
        row["action_id"] = 0
        row["src_type_id"] = 0
        row["dst_type_id"] = 1

        with self.assertRaisesRegex(TypeError, "EVENT_INDEX_DTYPE"):
            slim_module._phase3e_fields_from_index_row(row)

    def test_phase3e_event_index_rows_are_label_free(self) -> None:
        names = set(EVENT_INDEX_DTYPE.names or ())

        self.assertFalse(any("label" in name.lower() for name in names))
        self.assertFalse(any("attack" in name.lower() for name in names))
        self.assertFalse(any("ground_truth" in name.lower() for name in names))

    def test_phase3e_event_index_validation_scoring_smoke(self) -> None:
        event_index = self._phase3e_event_index()[:1].copy()
        node_embeddings = self._phase3e_node_embeddings()
        action_embeddings = self._phase3e_action_embeddings()
        model = self._phase3e_model(update_gate_mode="quantile")
        stale_fields = slim_module._phase3e_fields_from_index_row(event_index[0])
        stale_target = slim_module._phase3e_target_from_index_row(
            event_index[0],
            node_embeddings,
            action_embeddings,
        )
        model.update_states(stale_fields, stale_target)
        self.assertGreater(model.state_slots, 0)

        scores, count = slim_module._phase3e_score_event_index_stream(
            SlimConfig(dataset="SYNTHETIC_E3_SMOKE"),
            model,
            event_index,
            node_embeddings,
            action_embeddings,
            enable_update_gate=False,
        )

        self.assertEqual(count, 1)
        self.assertEqual(scores.shape, (1,))
        self.assertTrue(np.all(np.isfinite(scores)))
        self.assertEqual(model.last_q_t, 1.0)
        self.assertEqual(model.last_context_snapshot["src_state_norm"], 0.0)
        self.assertEqual(model.last_context_snapshot["dst_state_norm"], 0.0)
        self.assertEqual(model.state_slots, 0)

    def test_phase3e_event_index_scoring_uses_prior_stream_state_then_resets(self) -> None:
        event_index = self._phase3e_event_index()[:2].copy()
        node_embeddings = self._phase3e_node_embeddings()
        action_embeddings = self._phase3e_action_embeddings()
        model = self._phase3e_model()
        snapshots: list[dict[str, float]] = []
        original_residual_score = model.residual_score

        def capture_residual_score(pred, z, action=None):
            snapshots.append(dict(model.last_context_snapshot))
            return original_residual_score(pred, z, action=action)

        model.residual_score = capture_residual_score

        scores, count = slim_module._phase3e_score_event_index_stream(
            SlimConfig(dataset="SYNTHETIC_E3_SMOKE"),
            model,
            event_index,
            node_embeddings,
            action_embeddings,
            enable_update_gate=False,
        )

        self.assertEqual(count, 2)
        self.assertEqual(scores.shape, (2,))
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(snapshots[0]["src_state_norm"], 0.0)
        self.assertEqual(snapshots[0]["dst_state_norm"], 0.0)
        self.assertGreater(snapshots[1]["src_state_norm"], 0.0)
        self.assertGreater(snapshots[1]["dst_state_norm"], 0.0)
        self.assertEqual(model.state_slots, 0)
        self.assertEqual(model.last_context_snapshot["src_state_norm"], 0.0)
        self.assertEqual(model.last_context_snapshot["dst_state_norm"], 0.0)

    def test_phase3f_fast_path_gating_only_allows_e2_none_online_minimal(self) -> None:
        config = SlimConfig(
            dataset="SYNTHETIC_E3_SMOKE",
            sspm_train_mode="load_and_infer",
            sspm_target_mode="node_action_semantic_mean",
            sspm_state_model="ema_fixed",
            sspm_state_merge_mode="none",
            rss_profile_mode="online_minimal",
            sspm_infer_fast_path=True,
        )
        model = self._phase3e_model()

        self.assertTrue(slim_module._phase3f_fast_path_enabled(config, model))

        ofsm_config = SlimConfig(**{**config.__dict__, "sspm_state_merge_mode": "online_fourier"})
        self.assertFalse(slim_module._phase3f_fast_path_enabled(ofsm_config, model))

        analysis_config = SlimConfig(**{**config.__dict__, "rss_profile_mode": "analysis"})
        self.assertFalse(slim_module._phase3f_fast_path_enabled(analysis_config, model))

    def test_phase3f_fast_scores_match_exact_for_e2_none(self) -> None:
        event_index = np.concatenate(
            [self._phase3e_event_index(), self._phase3e_event_index()],
            axis=0,
        )
        event_index["event_id"] = np.arange(1, event_index.shape[0] + 1)
        node_embeddings = self._phase3e_node_embeddings()
        action_embeddings = self._phase3e_action_embeddings()
        config = SlimConfig(
            dataset="SYNTHETIC_E3_SMOKE",
            sspm_train_mode="load_and_infer",
            sspm_target_mode="node_action_semantic_mean",
            sspm_state_model="ema_fixed",
            sspm_state_merge_mode="none",
            rss_profile_mode="online_minimal",
            sspm_infer_fast_path=True,
            sspm_infer_chunk_events=2,
            progress_interval_events=0,
            sspm_state_memory_policy="legacy",
        )
        exact_model = self._phase3e_model()
        fast_model = self._phase3e_model()
        fast_model.set_lowrank_weights(exact_model.c1, exact_model.c2, exact_model.bias)

        exact_scores, _ = slim_module._phase3e_score_event_index_stream(
            config,
            exact_model,
            event_index,
            node_embeddings,
            action_embeddings,
            enable_update_gate=False,
        )
        fast_scores, fast_count = slim_module._phase3f_residual_scores_e2_none_fast(
            config,
            fast_model,
            event_index,
            node_embeddings,
            action_embeddings,
        )

        self.assertEqual(fast_count, int(event_index.shape[0]))
        np.testing.assert_allclose(fast_scores, exact_scores, rtol=1e-6, atol=1e-6)

    def test_phase3f_fast_stream_outputs_online_minimal_without_in_memory_alerts(self) -> None:
        event_index = np.concatenate(
            [self._phase3e_event_index(), self._phase3e_event_index()],
            axis=0,
        )
        event_index["event_id"] = np.arange(1, event_index.shape[0] + 1)
        node_embeddings = self._phase3e_node_embeddings()
        action_embeddings = self._phase3e_action_embeddings()
        model = self._phase3e_model()
        config = SlimConfig(
            dataset="SYNTHETIC_E3_SMOKE",
            out_tag="PHASE3F_FAST",
            sspm_train_mode="load_and_infer",
            sspm_target_mode="node_action_semantic_mean",
            sspm_state_model="ema_fixed",
            sspm_state_merge_mode="none",
            rss_profile_mode="online_minimal",
            sspm_infer_fast_path=True,
            sspm_infer_chunk_events=2,
            progress_interval_events=0,
            sspm_state_memory_policy="legacy",
        )
        residual_scores, _ = slim_module._phase3f_residual_scores_e2_none_fast(
            config,
            model,
            event_index,
            node_embeddings,
            action_embeddings,
        )
        threshold = 0.0

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "PHASE3F_FAST"
            outputs = slim_module._score_phase3e_event_index_stream(
                config,
                model,
                event_index,
                node_embeddings,
                action_embeddings,
                residual_scores,
                threshold,
                output_dir=output_dir,
            )
            event_alerts_path = output_dir / "online_event_alerts.csv"
            with event_alerts_path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))

        self.assertTrue(outputs["phase3f_fast_path_enabled"])
        self.assertTrue(outputs["online_minimal"])
        self.assertEqual(outputs["event_alert_count"], int(event_index.shape[0]))
        self.assertEqual(len(rows), int(event_index.shape[0]))
        self.assertNotIn("event_alerts_raw", outputs)
        self.assertIn("online_minimal_rss_peak_mb", outputs)
        self.assertEqual(
            outputs["test_score_summary"]["test_above_threshold_count"],
            int(event_index.shape[0]),
        )

    def test_stream_event_train_smoke_does_not_materialize_full_arrays(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="STREAM_EVENT_TRAIN",
                result_root=tmpdir,
                synthetic_smoke=True,
                semantic_embedding_method="hash_sketch",
                pretrained_residual_embedder_path="unused.pkl",
                sspm_train_data_mode="stream_event",
                sspm_epochs=2,
                sspm_train_batch_events=2,
                progress_interval_events=0,
            )
            embedder = build_residual_embedder(
                ResidualEmbeddingConfig(method="hash_sketch", latent_dim=64),
            )
            embedder.fit([["event_sendto", "netflow"]])
            train_rows, _, _ = synthetic_rows()

            model, _embedder, count = train_stream_event_from_factory(
                lambda: iter(train_rows),
                config,
                embedder=embedder,
            )

        self.assertEqual(count, len(train_rows))
        self.assertEqual(model.training_stats["train_data_mode"], "stream_event")
        self.assertEqual(model.training_stats["train_events_seen_total"], len(train_rows) * 2)
        self.assertEqual(model.training_stats["batch_events"], 2)

    def test_checkpoint_load_and_infer_synthetic_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            train_rows, validation_rows, test_rows = synthetic_rows()
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="CHECKPOINT_LOAD_INFER",
                result_root=tmpdir,
                synthetic_smoke=True,
                semantic_embedding_method="hash_sketch",
                sspm_train_mode="train_and_save",
                sspm_train_data_mode="stream_event",
                sspm_epochs=1,
                sspm_train_batch_events=2,
                progress_interval_events=0,
            )
            embedder = build_residual_embedder(
                ResidualEmbeddingConfig(method="hash_sketch", latent_dim=64),
            )
            embedder.fit([["event_sendto", "netflow"]])
            model, embedder, train_count = train_stream_event_from_factory(
                lambda: iter(train_rows),
                config,
                embedder=embedder,
            )
            checkpoint_path = Path(tmpdir) / "base.pkl"
            residual_raw, validation_count = calibrate_from_stream(
                validation_rows,
                config,
                model,
                embedder,
            )
            save_sspm_checkpoint(
                checkpoint_path,
                config=config,
                model=model,
                embedder=embedder,
                process_cfg=None,
                train_count=train_count,
                validation_count=validation_count,
            )

            infer_config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="CHECKPOINT_LOAD_INFER",
                result_root=tmpdir,
                synthetic_smoke=True,
                semantic_embedding_method="hash_sketch",
                sspm_train_mode="load_and_infer",
                sspm_checkpoint_path=str(checkpoint_path),
                progress_interval_events=0,
            )
            loaded_model, _payload = load_sspm_checkpoint(checkpoint_path, infer_config)
            infer_scores, infer_validation_count = calibrate_from_stream(
                validation_rows,
                infer_config,
                loaded_model,
                embedder,
            )
            calibration = derive_event_calibration(
                infer_scores,
                infer_config.event_score_mode,
                infer_config.expected_event_alert_budget,
                infer_config.expected_alert_horizon_events,
                threshold_mode="validation_max",
            )
            with contextlib.redirect_stderr(io.StringIO()):
                outputs = _score_test_stream(
                    infer_config,
                    embedder,
                    loaded_model,
                    test_rows,
                    calibration.residual_sorted,
                    calibration.threshold,
                    output_dir=Path(tmpdir) / "CHECKPOINT_LOAD_INFER",
                )

        self.assertEqual(infer_validation_count, len(validation_rows))
        self.assertEqual(outputs["test_count"], len(test_rows))
        self.assertEqual(residual_raw.shape[0], len(validation_rows))

    def test_pipeline_stage_logs_include_train_validation_and_test_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="STAGE_LOGS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
            )

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                train_rows, validation_rows, test_rows = synthetic_rows()
                model, sketch, _train_count = train_from_stream(train_rows, config)
                residual_raw, _validation_count = calibrate_from_stream(
                    validation_rows,
                    config,
                    model,
                    sketch,
                )
                calibration = derive_event_calibration(
                    residual_raw,
                    config.event_score_mode,
                    config.expected_event_alert_budget,
                    config.expected_alert_horizon_events,
                )
                output_dir = Path(tmpdir) / "STAGE_LOGS"
                _score_test_stream(
                    config,
                    sketch,
                    model,
                    test_rows,
                    calibration.residual_sorted,
                    calibration.threshold,
                    output_dir=output_dir,
                )

        logs = stderr.getvalue()
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] train_read_start", logs)
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] embedding_fit_start", logs)
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] train_encode_progress count=2", logs)
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] sspm_train_start", logs)
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] validation_encode_progress count=2", logs)
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] test_scoring_progress count=2", logs)
        self.assertIn("[PIPELINE][SYNTHETIC_E3_SMOKE] test_scoring_end", logs)

    def test_stream_checkpoints_are_computed_only_at_emit_boundaries(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        calls = []
        original_checkpoint = slim_module._node_checkpoint

        def counting_checkpoint(stream_pos, node_pool):
            calls.append(int(stream_pos))
            return original_checkpoint(stream_pos, node_pool)

        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="CHECKPOINT_LAZY",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=3,
            )

            slim_module._node_checkpoint = counting_checkpoint
            try:
                _run_synthetic_smoke_quiet(config)
            finally:
                slim_module._node_checkpoint = original_checkpoint

        self.assertEqual(calls, [0, 2, 3])

    def test_streaming_raw_outputs_are_label_free_and_eval_outputs_are_labeled(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="STREAMING_EQUIV",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                compat_in_memory_outputs=True,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent

            raw_path = output_dir / "online_event_alerts.raw.csv"
            eval_alert_path = output_dir / "online_event_alerts.csv"
            profile_path = output_dir / "profiling.csv"

            with raw_path.open(newline="", encoding="utf-8") as handle:
                raw_fields = csv.DictReader(handle).fieldnames or []
            with eval_alert_path.open(newline="", encoding="utf-8") as handle:
                eval_fields = csv.DictReader(handle).fieldnames or []

            self.assertNotIn("event_label", raw_fields)
            self.assertNotIn("is_correct_event_alert", raw_fields)
            self.assertNotIn("semantic_score", raw_fields)
            self.assertNotIn("semantic_tail", raw_fields)
            self.assertIn("residual_score", raw_fields)
            self.assertIn("residual_tail", raw_fields)
            self.assertIn("event_label", eval_fields)
            self.assertIn("is_correct_event_alert", eval_fields)
            self.assertTrue(profile_path.exists())

    def test_confirmed_event_artifacts_are_removed_from_mainline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            stream_outputs, output_dir = _score_synthetic_stream(
                tmpdir,
                "CONFIRMED_REMOVED",
                compat_in_memory_outputs=True,
            )

        self.assertGreater(stream_outputs["event_alert_count"], 0)
        self.assertNotIn("confirmed_alert_count", stream_outputs)
        self.assertNotIn("confirmed_raw", stream_outputs)
        self.assertFalse((output_dir / "online_confirmed_event_alerts.raw.csv").exists())
        for row in stream_outputs["final_nodes_raw"]:
            self.assertNotIn("confirmed_event_count", row)
            self.assertNotIn("confirmed_mass", row)

    def test_profiling_csv_contains_rows_and_key_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="PROFILE_CSV",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            profile_path = Path(eval_path).parent / "profiling.csv"

            with profile_path.open(newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                rows = list(reader)
                fieldnames = set(reader.fieldnames or [])

        required_fields = {
            "phase",
            "processed_events",
            "elapsed_seconds",
            "throughput_events_per_second",
            "current_rss_mb",
            "peak_rss_mb",
            "test_phase_peak_rss_mb",
            "event_alert_count",
            "node_pool_size",
            "state_slots",
            "state_array_mb",
        }
        self.assertTrue(rows)
        self.assertTrue(required_fields.issubset(fieldnames))
        self.assertEqual(rows[-1]["phase"], "test_scoring_end")
        self.assertEqual(rows[-1]["processed_events"], "4")
        for field in required_fields:
            with self.subTest(field=field):
                self.assertNotEqual(rows[-1][field], "")

    def test_eval_json_contains_timing_and_memory_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="PROFILE_FIELDS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))

        timing = payload["timing"]
        memory = payload["memory"]
        output_mode = payload["output_mode"]
        for key in (
            "node_map_seconds",
            "cache_read_seconds",
            "cache_write_seconds",
            "train_seconds",
            "validation_seconds",
            "test_scoring_seconds",
            "label_attach_seconds",
            "csv_write_seconds",
            "stream_csv_write_seconds",
            "post_stream_output_seconds",
        ):
            with self.subTest(timing_key=key):
                self.assertIn(key, timing)
        self.assertAlmostEqual(
            timing["csv_write_seconds"],
            timing["stream_csv_write_seconds"] + timing["post_stream_output_seconds"],
            places=9,
        )
        self.assertNotIn("post_stream_csv_write_seconds", timing)
        self.assertEqual(
            output_mode["csv_write_seconds_scope"],
            "stream_csv_write_seconds + post_stream_output_seconds",
        )
        for key in (
            "rss_after_node_map_mb",
            "rss_after_train_mb",
            "rss_after_validation_mb",
            "rss_before_test_cleanup_mb",
            "rss_after_test_cleanup_mb",
            "rss_test_peak_mb",
            "rss_after_label_attach_mb",
            "state_slots",
            "state_array_mb",
        ):
            with self.subTest(memory_key=key):
                self.assertIn(key, memory)
        self.assertTrue(memory["test_cleanup_applied"])
        self.assertIn("test_cleanup_released_payload", memory)
        self.assertEqual(memory["test_node_map_mode"], "synthetic_no_db_node_maps")

    def test_db_label_attach_rss_is_recorded_after_stream_output_labels(self) -> None:
        import inspect
        import scripts.tflr_light.causal_semantics_slim as slim_module

        source = inspect.getsource(slim_module.run_db)

        self.assertLess(
            source.index('stream_outputs["event_labels_by_event"]'),
            source.index('memory_profile["rss_after_label_attach_mb"]'),
        )
        self.assertLess(
            source.index('stream_outputs["node_labels_by_node"]'),
            source.index('memory_profile["rss_after_label_attach_mb"]'),
        )

    def test_test_peak_rss_uses_test_phase_current_rss_not_process_high_water(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        original_current = slim_module._current_rss_mb
        original_peak = slim_module._safe_peak_rss_mb
        slim_module._current_rss_mb = lambda: 42.0
        slim_module._safe_peak_rss_mb = lambda: 999.0
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                config = SlimConfig(
                    dataset="SYNTHETIC_E3_SMOKE",
                    out_tag="TEST_PHASE_RSS",
                    result_root=tmpdir,
                    synthetic_smoke=True,
                    progress_interval_events=1,
                )

                eval_path = _run_synthetic_smoke_quiet(config)
                payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))
        finally:
            slim_module._current_rss_mb = original_current
            slim_module._safe_peak_rss_mb = original_peak

        memory = payload["memory"]
        self.assertEqual(memory["rss_test_peak_mb"], 42.0)
        self.assertEqual(memory["process_peak_rss_mb"], 999.0)
        self.assertNotEqual(memory["rss_test_peak_mb"], memory["process_peak_rss_mb"])

    def test_progress_interval_zero_suppresses_progress_without_changing_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="PROFILE_DISABLED",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=0,
            )

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                eval_path = run_synthetic_smoke(config)
            output_dir = Path(eval_path).parent

            with (output_dir / "online_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                evaluated_rows = list(csv.DictReader(handle))
            profile_path = output_dir / "profiling.csv"
            eval_exists = Path(eval_path).exists()
            profile_exists = profile_path.exists()
            with profile_path.open(newline="", encoding="utf-8") as handle:
                profile_rows = list(csv.DictReader(handle))

        self.assertNotIn("test_scoring_progress", stderr.getvalue())
        self.assertTrue(eval_exists)
        self.assertTrue(evaluated_rows)
        self.assertTrue(profile_exists)
        self.assertTrue(profile_rows)
        self.assertEqual(profile_rows[-1]["phase"], "test_scoring_end")

    def test_default_synthetic_outputs_are_minimal_and_schema_lists_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="MINIMAL_OUTPUTS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=0,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            files = {path.name for path in output_dir.iterdir() if path.is_file()}
            legacy_alias_exists = (output_dir / "eval_causal_semantics.json").exists()
            old_profiling_exists = (output_dir / "profiling_events.csv").exists()
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))

        self.assertEqual(files, MINIMAL_DEFAULT_OUTPUTS)
        self.assertFalse(legacy_alias_exists)
        self.assertFalse(old_profiling_exists)

        self.assertEqual(
            payload["output_policy"],
            {
                "default_outputs_are_minimal": True,
                "raw_outputs_are_label_free": True,
                "evaluated_outputs_are_post_stream": True,
                "forensic_outputs_disabled_by_default": True,
                "debug_outputs_disabled_by_default": True,
            },
        )
        outputs = payload["outputs"]
        self.assertEqual(outputs["eval_json"], str(output_dir / "eval_causal_semantics_slim.json"))
        self.assertEqual(outputs["profiling_csv"], str(output_dir / "profiling.csv"))
        self.assertEqual(outputs["legacy_eval_alias_json"], "")
        self.assertEqual(outputs["debug_process_semantic_audit_json"], "")
        self.assertEqual(outputs["debug_process_semantic_audit_csv"], "")
        self.assertEqual(outputs["forensic_event_score_trace_csv"], "")

    def test_raw_csv_headers_exclude_label_ground_truth_correctness_and_attack(self) -> None:
        blocked_fragments = ("label", "gt", "ground_truth", "correct", "attack")

        for filename, fields in {
            "online_event_alerts.raw.csv": EVENT_RAW_FIELDS,
            "node_pool_checkpoints.raw.csv": CHECKPOINT_RAW_FIELDS,
            "final_node_pool_alerts.raw.csv": NODE_RAW_FIELDS,
        }.items():
            with self.subTest(filename=filename):
                lowered = [field.lower() for field in fields]
                for fragment in blocked_fragments:
                    self.assertFalse(
                        any(fragment in field for field in lowered),
                        f"{filename} contains raw header fragment {fragment!r}",
                    )

    def test_online_event_raw_fields_include_label_free_ofsm_snapshot(self) -> None:
        expected = {
            "src_cluster_id",
            "dst_cluster_id",
            "src_cluster_size",
            "dst_cluster_size",
            "src_merge_similarity",
            "dst_merge_similarity",
            "src_is_clustered",
            "dst_is_clustered",
            "src_copy_on_write",
            "dst_copy_on_write",
            "src_merge_mode",
            "dst_merge_mode",
            "src_physical_state_id",
            "dst_physical_state_id",
        }

        self.assertTrue(expected.issubset(set(EVENT_RAW_FIELDS)))

    def test_alert_feature_dump_contains_score_time_residual_state_and_count_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="OFSM_FEATURE_FIELDS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                sspm_state_merge_mode="online_fourier",
                sspm_probationary_min_count=1,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            with (output_dir / "alert_feature_dump.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                rows = list(csv.DictReader(handle))

            self.assertTrue(rows)
            for field in (
                "residual_l2",
                "residual_cos",
                "top_residual_dim_1",
                "top_residual_dim_2",
                "top_residual_dim_3",
                "src_state_norm",
                "dst_state_norm",
                "src_event_count",
                "dst_event_count",
                "src_as_src_count",
                "dst_as_dst_count",
            ):
                self.assertIn(field, rows[0])
                self.assertNotEqual(rows[0][field], "")
            for field in (
                "has_private_ip",
                "has_public_ip",
                "has_loopback_ip",
                "port_bucket",
            ):
                self.assertIn(field, rows[0])
                self.assertEqual(rows[0][field], "")

    def test_ofsm_smoke_writes_profile_and_label_free_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="OFSM_FOURIER",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                sspm_state_merge_mode="online_fourier",
                sspm_probationary_min_count=1,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            profile_path = output_dir / "state_merge_profile.csv"
            diagnostics_path = output_dir / "state_merge_diagnostics.csv"

            self.assertTrue(profile_path.exists())
            self.assertTrue(diagnostics_path.exists())
            with profile_path.open(newline="", encoding="utf-8") as handle:
                profile_rows = list(csv.DictReader(handle))
            with diagnostics_path.open(newline="", encoding="utf-8") as handle:
                diagnostic_fields = csv.DictReader(handle).fieldnames or []

            self.assertTrue(profile_rows)
            self.assertIn("num_physical_states", profile_rows[0])
            compression_fields = (
                "logical_node_count",
                "num_singleton_states",
                "num_clusters",
                "num_clustered_nodes",
                "num_physical_states",
                "compression_ratio",
                "state_dim",
                "state_dtype",
                "estimated_state_mb_no_merge",
                "estimated_state_mb_after_merge",
                "estimated_state_mb_saved",
                "rss_peak_mb",
                "rss_final_mb",
            )
            for field in compression_fields:
                self.assertIn(field, profile_rows[0])
            last_profile = profile_rows[-1]
            self.assertEqual(last_profile["state_dim"], "64")
            self.assertEqual(last_profile["state_dtype"], "float32")
            self.assertGreater(float(last_profile["estimated_state_mb_saved"]), 0.0)
            self.assertFalse(
                any(
                    fragment in field.lower()
                    for field in diagnostic_fields
                    for fragment in ("label", "gt", "ground_truth", "correct", "attack")
                ),
            )

    def test_state_merge_modes_smoke(self) -> None:
        for mode in ("online_fourier", "online_time_domain", "random"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmpdir:
                config = SlimConfig(
                    dataset="SYNTHETIC_E3_SMOKE",
                    out_tag=f"OFSM_{mode}",
                    result_root=tmpdir,
                    synthetic_smoke=True,
                    progress_interval_events=2,
                    sspm_state_merge_mode=mode,
                    sspm_probationary_min_count=1,
                )

                eval_path = _run_synthetic_smoke_quiet(config)
                output_dir = Path(eval_path).parent

                self.assertTrue((output_dir / "state_merge_profile.csv").exists())

    def test_none_mode_does_not_write_state_merge_profile_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="OFSM_NONE",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                sspm_state_merge_mode="none",
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent

            self.assertFalse((output_dir / "state_merge_profile.csv").exists())
            self.assertFalse((output_dir / "state_merge_diagnostics.csv").exists())

    def test_deploy_light_skips_raw_analysis_and_diagnostics_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="DEPLOY_LIGHT_OFSM",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                rss_profile_mode="deploy_light",
                sspm_state_merge_mode="online_fourier",
                sspm_probationary_min_count=1,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))
            metrics = json.loads((output_dir / "metrics.json").read_text(encoding="utf-8"))

            self.assertTrue((output_dir / "online_event_alerts.csv").exists())
            self.assertTrue((output_dir / "online_node_alerts.csv").exists())
            self.assertTrue((output_dir / "state_merge_profile.csv").exists())
            self.assertTrue((output_dir / "ofsm_deploy_rss_summary.csv").exists())
            for filename in (
                "online_event_alerts.raw.csv",
                "final_node_pool_alerts.raw.csv",
                "state_merge_diagnostics.csv",
                "alert_feature_dump.csv",
                "fp_tp_categorical_lift.csv",
                "fp_tp_numeric_summary.csv",
                "ofsm_alert_merge_analysis.csv",
            ):
                self.assertFalse((output_dir / filename).exists(), filename)
            self.assertEqual(payload["config"]["rss_profile_mode"], "deploy_light")
            self.assertFalse(payload["output_mode"]["raw_alerts_written"])
            self.assertFalse(payload["output_mode"]["analysis_outputs_written"])
            self.assertTrue(payload["memory"]["deploy_rss_valid"])
            self.assertTrue(metrics["ofsm_compression"]["deploy_rss_valid"])

    def test_default_post_stream_evaluation_reads_raw_csv_without_raw_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="POST_STREAM_EVAL",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))
            with (output_dir / "online_event_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                raw_event_fields = set(csv.DictReader(handle).fieldnames or [])
            with (output_dir / "online_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                evaluated_event_rows = list(csv.DictReader(handle))

            output_mode = payload["output_mode"]
            self.assertTrue(payload["raw_outputs_are_label_free"])
            self.assertTrue(payload["labels_attached_after_streaming"])
            self.assertTrue(output_mode["evaluated_outputs_are_disk_backed"])
            self.assertFalse(output_mode["compat_in_memory_outputs_active"])
            self.assertNotIn("event_label", raw_event_fields)
            self.assertTrue((output_dir / "online_event_alerts.csv").exists())
            self.assertFalse((output_dir / "online_confirmed_event_alerts.csv").exists())
            self.assertTrue(evaluated_event_rows)
            self.assertIn("event_label", evaluated_event_rows[0])

    def test_node_pool_outputs_attach_labels_after_stream_from_node_label_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "NODE_POOL_LABELS"
            _write_header_only_csv(output_dir / "online_event_alerts.raw.csv", EVENT_RAW_FIELDS)
            _write_rows_csv(
                output_dir / "node_pool_checkpoints.raw.csv",
                CHECKPOINT_RAW_FIELDS,
                [
                    {
                        "stream_pos": 7,
                        "node_id": 20,
                        "node_score": 8.0,
                        "pool_size": 2,
                    },
                ],
            )

            _write_outputs(
                output_dir,
                {
                    "raw_outputs_streamed": True,
                    "compat_in_memory_outputs_active": False,
                    "event_labels_by_event": {},
                    "node_labels_by_node": {20: "malicious"},
                    "final_nodes_raw": [
                        {
                            "node_id": 20,
                            "node_score": 8.0,
                            "candidate_mass": 8.0,
                            "residual_mass": 4.0,
                            "residual_max": 4.0,
                            "residual_mean": 4.0,
                            "association_support": 0,
                            "adaptive_memory_deviation": 0.0,
                            "compact_chain_support": 0.0,
                            "chain_diversity_pool": 1,
                            "repeated_consistency": 1.0,
                            "candidate_event_count": 1,
                        },
                        {
                            "node_id": 30,
                            "node_score": 7.0,
                            "candidate_mass": 7.0,
                            "residual_mass": 3.0,
                            "residual_max": 3.0,
                            "residual_mean": 3.0,
                            "association_support": 0,
                            "adaptive_memory_deviation": 0.0,
                            "compact_chain_support": 0.0,
                            "chain_diversity_pool": 1,
                            "repeated_consistency": 1.0,
                            "candidate_event_count": 1,
                        },
                    ],
                },
                _minimal_eval_payload(),
            )
            payload = json.loads(
                (output_dir / "eval_causal_semantics_slim.json").read_text(
                    encoding="utf-8",
                ),
            )

            with (output_dir / "node_pool_checkpoints.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                checkpoint_raw_fields = set(csv.DictReader(handle).fieldnames or [])
            with (output_dir / "final_node_pool_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                final_raw_fields = set(csv.DictReader(handle).fieldnames or [])
            with (output_dir / "node_pool_checkpoints.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                checkpoint_reader = csv.DictReader(handle)
                checkpoint_fields = set(checkpoint_reader.fieldnames or [])
                checkpoint_rows = list(checkpoint_reader)
            with (output_dir / "final_node_pool_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                final_reader = csv.DictReader(handle)
                final_fields = set(final_reader.fieldnames or [])
                final_rows = list(final_reader)

        self.assertTrue({"node_label", "is_correct_node_alert"}.isdisjoint(final_raw_fields))
        self.assertTrue(
            {"node_label", "is_correct_node_alert"}.isdisjoint(checkpoint_raw_fields),
        )
        self.assertTrue({"node_label", "is_correct_node_alert"}.issubset(final_fields))
        self.assertTrue({"node_label", "is_correct_node_alert"}.issubset(checkpoint_fields))
        self.assertEqual(final_rows[0]["node_label"], "malicious")
        self.assertEqual(final_rows[0]["is_correct_node_alert"], "True")
        self.assertEqual(final_rows[1]["node_label"], "benign")
        self.assertEqual(final_rows[1]["is_correct_node_alert"], "False")
        self.assertEqual(checkpoint_rows[0]["node_label"], "malicious")
        self.assertEqual(checkpoint_rows[0]["is_correct_node_alert"], "True")
        self.assertEqual(payload["primary_online_metrics"]["node_pool_topk"]["top1"]["tp"], 1)
        self.assertEqual(
            payload["primary_online_metrics"]["node_pool_topk"]["top2"]["fp"],
            1,
        )

    def test_synthetic_post_stream_node_labels_do_not_change_leakage_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="SYNTHETIC_NODE_LABELS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                node_pool_topk_values="1,3",
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))
            with (output_dir / "final_node_pool_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                final_rows = list(csv.DictReader(handle))

        self.assertTrue(final_rows)
        self.assertTrue(any(row["is_correct_node_alert"] == "True" for row in final_rows))
        self.assertIn("node_pool_topk", payload["primary_online_metrics"])
        self.assertIn("top1", payload["primary_online_metrics"]["node_pool_topk"])
        self.assertTrue(payload["leakage_check"]["test_labels_loaded_after_streaming_only"])
        self.assertTrue(payload["leakage_check"]["post_stream_evaluation_from_raw_csv"])

    def test_default_stream_outputs_do_not_retain_raw_alert_lists(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            stream_outputs, output_dir = _score_synthetic_stream(
                tmpdir,
                "DEFAULT_DISK_BACKED",
                compat_in_memory_outputs=False,
            )
            with (output_dir / "online_event_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                raw_event_rows = list(csv.DictReader(handle))

        self.assertFalse(stream_outputs["compat_in_memory_outputs_active"])
        self.assertEqual(stream_outputs.get("event_alerts_raw", []), [])
        self.assertEqual(stream_outputs.get("checkpoints_raw", []), [])
        self.assertTrue(raw_event_rows)
        self.assertEqual(len(raw_event_rows), stream_outputs["event_alert_count"])

    def test_compat_in_memory_outputs_retains_legacy_lists(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            stream_outputs, output_dir = _score_synthetic_stream(
                tmpdir,
                "COMPAT_LISTS",
                compat_in_memory_outputs=True,
            )
            with (output_dir / "online_event_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                raw_event_rows = list(csv.DictReader(handle))

        self.assertTrue(stream_outputs["compat_in_memory_outputs_active"])
        self.assertTrue(stream_outputs["event_alerts_raw"])
        self.assertEqual(len(stream_outputs["event_alerts_raw"]), len(raw_event_rows))

    def test_alert_event_indices_are_collected_from_raw_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            stream_outputs, output_dir = _score_synthetic_stream(
                tmpdir,
                "RAW_INDEX_COLLECTION",
                compat_in_memory_outputs=False,
            )
            expected_indices: set[int] = set()
            with (output_dir / "online_event_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                for row in csv.DictReader(handle):
                    expected_indices.add(int(row["event_index"]))

            self.assertTrue(expected_indices)
            self.assertEqual(_alert_event_indices(stream_outputs), expected_indices)

    def test_disk_backed_metrics_match_evaluated_synthetic_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="DISK_METRICS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))
            with (output_dir / "online_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                evaluated_rows = list(csv.DictReader(handle))

        expected_tp = sum(
            row["event_label"].strip().lower() in {"1", "2", "suspicious", "malicious", "true"}
            for row in evaluated_rows
        )
        expected_fp = len(evaluated_rows) - expected_tp
        event_metrics = payload["primary_online_metrics"]["event_alerts"]
        self.assertEqual(event_metrics["tp"], expected_tp)
        self.assertEqual(event_metrics["fp"], expected_fp)
        self.assertEqual(event_metrics["count"], len(evaluated_rows))

    def test_disk_backed_metrics_exclude_confirmed_event_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="NO_CONFIRMED_DISK_METRICS",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))

        self.assertFalse((output_dir / "online_confirmed_event_alerts.csv").exists())
        self.assertFalse((output_dir / "online_confirmed_event_alerts.raw.csv").exists())
        self.assertNotIn("confirmed_event_alerts", payload["primary_online_metrics"])

    def test_header_only_raw_csv_generates_header_only_eval_and_zero_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "HEADER_ONLY"
            _write_header_only_csv(output_dir / "online_event_alerts.raw.csv", EVENT_RAW_FIELDS)
            _write_header_only_csv(
                output_dir / "node_pool_checkpoints.raw.csv",
                CHECKPOINT_RAW_FIELDS,
            )

            _write_outputs(
                output_dir,
                {
                    "raw_outputs_streamed": True,
                    "compat_in_memory_outputs_active": False,
                    "event_labels_by_event": {},
                    "final_nodes_raw": [],
                },
                _minimal_eval_payload(),
            )
            payload = json.loads(
                (output_dir / "eval_causal_semantics_slim.json").read_text(
                    encoding="utf-8",
                ),
            )
            with (output_dir / "online_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                event_reader = csv.DictReader(handle)
                event_rows = list(event_reader)
                event_fields = event_reader.fieldnames or []

        self.assertEqual(event_rows, [])
        self.assertIn("event_label", event_fields)
        self.assertFalse((output_dir / "online_confirmed_event_alerts.csv").exists())
        self.assertEqual(payload["primary_online_metrics"]["event_alerts"]["count"], 0)
        self.assertNotIn("confirmed_event_alerts", payload["primary_online_metrics"])

    def test_missing_raw_csv_fails_disk_backed_evaluation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "MISSING_RAW"
            output_dir.mkdir(parents=True, exist_ok=True)
            _write_header_only_csv(
                output_dir / "node_pool_checkpoints.raw.csv",
                CHECKPOINT_RAW_FIELDS,
            )

            with self.assertRaisesRegex(FileNotFoundError, "online_event_alerts.raw.csv"):
                _write_outputs(
                    output_dir,
                    {
                        "raw_outputs_streamed": True,
                        "compat_in_memory_outputs_active": False,
                        "event_labels_by_event": {},
                        "final_nodes_raw": [],
                    },
                    _minimal_eval_payload(),
                )

    def test_compat_mode_raw_and_evaluated_event_content_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="COMPAT_CONTENT",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                compat_in_memory_outputs=True,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            output_dir = Path(eval_path).parent
            with (output_dir / "online_event_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                raw_rows = list(csv.DictReader(handle))
            with (output_dir / "online_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                evaluated_rows = list(csv.DictReader(handle))

        self.assertTrue(raw_rows)
        self.assertEqual(len(raw_rows), len(evaluated_rows))
        for raw_row, evaluated_row in zip(raw_rows, evaluated_rows, strict=True):
            with self.subTest(event_index=raw_row["event_index"]):
                for field in EVENT_RAW_FIELDS:
                    self.assertEqual(evaluated_row[field], raw_row[field])

    def test_compat_mode_marks_in_memory_evaluation_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="COMPAT_MEMORY_MODE",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=2,
                compat_in_memory_outputs=True,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))

        output_mode = payload["output_mode"]
        self.assertTrue(output_mode["compat_in_memory_outputs_active"])
        self.assertFalse(output_mode["evaluated_outputs_are_disk_backed"])

    def test_process_semantic_audit_writes_debug_files_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="PROCESS_AUDIT_DEBUG",
                result_root=tmpdir,
                synthetic_smoke=True,
                progress_interval_events=0,
                process_semantic_audit=True,
            )

            eval_path = _run_synthetic_smoke_quiet(config)
            result_dir = Path(eval_path).parent
            json_exists = (result_dir / "debug_process_semantic_audit.json").exists()
            csv_exists = (result_dir / "debug_process_semantic_audit.csv").exists()
            legacy_exists = (result_dir / "semantic_audit.json").exists()
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))

        self.assertTrue(json_exists)
        self.assertTrue(csv_exists)
        self.assertFalse(legacy_exists)
        self.assertEqual(
            payload["outputs"]["debug_process_semantic_audit_json"],
            str(result_dir / "debug_process_semantic_audit.json"),
        )
        self.assertEqual(
            payload["outputs"]["debug_process_semantic_audit_csv"],
            str(result_dir / "debug_process_semantic_audit.csv"),
        )


if __name__ == "__main__":
    unittest.main()
