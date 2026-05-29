from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

from tflr_light.lowrank_slim import SSPMLowRankConfig, SSPMLowRankModel
from tflr_light.phase3e_event_index import EVENT_INDEX_DTYPE
from tflr_light.phase3e_x_context import build_x_context_memmap, x_context_fingerprint


class Phase3EXContextTest(unittest.TestCase):
    def _event_index(self) -> np.ndarray:
        event_index = np.zeros((2,), dtype=EVENT_INDEX_DTYPE)
        event_index[0]["event_id"] = 1
        event_index[0]["src_node_idx"] = 0
        event_index[0]["dst_node_idx"] = 1
        event_index[0]["action_id"] = 0
        event_index[0]["src_type_id"] = 0
        event_index[0]["dst_type_id"] = 1
        event_index[1] = event_index[0]
        event_index[1]["event_id"] = 2
        return event_index

    def _node_embeddings(self) -> np.ndarray:
        node_embeddings = np.zeros((2, 64), dtype=np.float32)
        node_embeddings[0, 0] = 1.0
        node_embeddings[1, 1] = 1.0
        return node_embeddings

    def _action_embeddings(self) -> np.ndarray:
        action_embeddings = np.zeros((10, 64), dtype=np.float32)
        action_embeddings[0, 2] = 1.0
        return action_embeddings

    def _model(self) -> SSPMLowRankModel:
        return SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=64,
                target_dim=64,
                state_dim=64,
                context_mode="with_action",
                context_action_mode="raw_orthrus10",
                global_context_mode="no_global",
                state_model="ema_fixed",
            ),
        )

    def _s4d_model(self) -> SSPMLowRankModel:
        return SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=64,
                target_dim=64,
                state_dim=64,
                context_mode="with_action",
                context_action_mode="raw_orthrus10",
                global_context_mode="no_global",
                state_model="s4d_complex_node",
            ),
        )

    def test_x_context_builder_uses_context_before_update(self) -> None:
        model = self._model()

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "X_context_ema_fixed.memmap"
            meta = build_x_context_memmap(
                path=path,
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=model,
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )
            x = np.memmap(path, dtype=np.float32, mode="r", shape=(2, model.context_dim))
            materialized = np.asarray(x).copy()
            del x

        self.assertEqual(materialized.shape, (2, model.context_dim))
        np.testing.assert_allclose(materialized[0, :64], np.zeros((64,), dtype=np.float32))
        self.assertGreater(float(np.linalg.norm(materialized[1, :64])), 0.0)
        self.assertEqual(meta["x_context_memmap_enabled"], True)
        self.assertIn("x_context_fingerprint", meta)

    def test_x_context_memmap_dtype_shape_and_metadata_fields(self) -> None:
        model = self._model()

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "X_context_ema_fixed.memmap"
            meta = build_x_context_memmap(
                path=path,
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=model,
                fingerprint_inputs={
                    "dataset": "SYNTHETIC",
                    "event_index_fingerprint": {"fingerprint_sha256": "abc"},
                },
            )
            x = np.memmap(path, dtype=np.float32, mode="r", shape=(2, model.context_dim))
            dtype = x.dtype
            shape = x.shape
            del x

        self.assertEqual(dtype, np.dtype(np.float32))
        self.assertEqual(shape, (2, model.context_dim))
        self.assertTrue(meta["x_context_memmap_enabled"])
        self.assertEqual(meta["x_context_memmap_path"], str(path))
        self.assertGreater(meta["x_context_memmap_size_mb"], 0.0)
        self.assertIsNone(meta["x_context_memmap_reused_by"])
        self.assertIn("x_context_fingerprint", meta)
        self.assertGreaterEqual(meta["x_context_build_rss_peak_mb"], 0.0)
        self.assertGreater(meta["x_context_build_events_per_sec"], 0.0)
        self.assertEqual(meta["state_model"], "ema_fixed")
        self.assertEqual(meta["context_dim"], model.context_dim)
        self.assertEqual(meta["target_dim"], model.target_dim)
        self.assertEqual(meta["state_dim"], model.state_dim)
        self.assertEqual(meta["row_count"], 2)

    def test_invalid_node_or_action_index_raises_from_target_computation(self) -> None:
        event_index = self._event_index()
        event_index[0]["src_node_idx"] = 99

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(IndexError, "src_node_idx out of bounds"):
                build_x_context_memmap(
                    path=Path(tmpdir) / "X_context_ema_fixed.memmap",
                    event_index=event_index,
                    node_embeddings=self._node_embeddings(),
                    action_embeddings=self._action_embeddings(),
                    model=self._model(),
                    fingerprint_inputs={"dataset": "SYNTHETIC"},
                )

        event_index = self._event_index()
        event_index[0]["action_id"] = 99

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(IndexError, "action_id out of bounds"):
                build_x_context_memmap(
                    path=Path(tmpdir) / "X_context_ema_fixed.memmap",
                    event_index=event_index,
                    node_embeddings=self._node_embeddings(),
                    action_embeddings=self._action_embeddings(),
                    model=self._model(),
                    fingerprint_inputs={"dataset": "SYNTHETIC"},
                )

    def test_x_context_fingerprint_is_stable_and_changes_with_inputs(self) -> None:
        first_meta: dict[str, object]
        second_meta: dict[str, object]
        changed_meta: dict[str, object]

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            common_inputs = {
                "dataset": "SYNTHETIC",
                "event_index_fingerprint": {"fingerprint_sha256": "abc"},
            }
            first_meta = build_x_context_memmap(
                path=tmp_path / "first.memmap",
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=self._model(),
                fingerprint_inputs=common_inputs,
            )
            second_meta = build_x_context_memmap(
                path=tmp_path / "second.memmap",
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=self._model(),
                fingerprint_inputs=common_inputs,
            )
            changed_meta = build_x_context_memmap(
                path=tmp_path / "changed.memmap",
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=self._model(),
                fingerprint_inputs={
                    "dataset": "SYNTHETIC",
                    "event_index_fingerprint": {"fingerprint_sha256": "changed"},
                },
            )

        self.assertEqual(
            first_meta["x_context_fingerprint"],
            second_meta["x_context_fingerprint"],
        )
        self.assertNotEqual(
            first_meta["x_context_fingerprint"],
            changed_meta["x_context_fingerprint"],
        )

    def test_fingerprint_changes_when_event_index_or_embeddings_change(self) -> None:
        base_event_index = self._event_index()
        changed_event_index = self._event_index()
        changed_event_index[1]["dst_node_idx"] = 0
        base_node_embeddings = self._node_embeddings()
        changed_node_embeddings = self._node_embeddings()
        changed_node_embeddings[0, 5] = 0.25
        base_action_embeddings = self._action_embeddings()
        changed_action_embeddings = self._action_embeddings()
        changed_action_embeddings[0, 6] = 0.5

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            base_meta = build_x_context_memmap(
                path=tmp_path / "base.memmap",
                event_index=base_event_index,
                node_embeddings=base_node_embeddings,
                action_embeddings=base_action_embeddings,
                model=self._model(),
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )
            changed_event_meta = build_x_context_memmap(
                path=tmp_path / "changed_event.memmap",
                event_index=changed_event_index,
                node_embeddings=base_node_embeddings,
                action_embeddings=base_action_embeddings,
                model=self._model(),
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )
            changed_node_meta = build_x_context_memmap(
                path=tmp_path / "changed_node.memmap",
                event_index=base_event_index,
                node_embeddings=changed_node_embeddings,
                action_embeddings=base_action_embeddings,
                model=self._model(),
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )
            changed_action_meta = build_x_context_memmap(
                path=tmp_path / "changed_action.memmap",
                event_index=base_event_index,
                node_embeddings=base_node_embeddings,
                action_embeddings=changed_action_embeddings,
                model=self._model(),
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )

        base_fingerprint = base_meta["x_context_fingerprint"]
        self.assertNotEqual(base_fingerprint, changed_event_meta["x_context_fingerprint"])
        self.assertNotEqual(base_fingerprint, changed_node_meta["x_context_fingerprint"])
        self.assertNotEqual(base_fingerprint, changed_action_meta["x_context_fingerprint"])

    def test_fingerprint_changes_when_full_model_config_changes(self) -> None:
        base_model = self._model()
        changed_model = self._model()
        changed_model.config.probationary_min_count = 7

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            base_meta = build_x_context_memmap(
                path=tmp_path / "base.memmap",
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=base_model,
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )
            changed_meta = build_x_context_memmap(
                path=tmp_path / "changed.memmap",
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=changed_model,
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )

        self.assertNotEqual(
            base_meta["x_context_fingerprint"],
            changed_meta["x_context_fingerprint"],
        )

    def test_builder_resets_model_state_on_exit_by_default(self) -> None:
        model = self._model()

        with tempfile.TemporaryDirectory() as tmpdir:
            build_x_context_memmap(
                path=Path(tmpdir) / "X_context_ema_fixed.memmap",
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=model,
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )

        fields = {
            "info_src": 0,
            "info_dst": 1,
            "info_src_type": 0,
            "info_dst_type": 1,
            "src_role": 0,
            "dst_role": 1,
            "raw_action": "EVENT_OPEN",
        }
        context = model.make_context(fields)

        np.testing.assert_allclose(context[:64], np.zeros((64,), dtype=np.float32))
        np.testing.assert_allclose(context[64:128], np.zeros((64,), dtype=np.float32))

    def test_builder_resets_model_state_on_exception_by_default(self) -> None:
        event_index = self._event_index()
        event_index[1]["src_node_idx"] = 99
        model = self._model()

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(IndexError, "src_node_idx out of bounds"):
                build_x_context_memmap(
                    path=Path(tmpdir) / "X_context_ema_fixed.memmap",
                    event_index=event_index,
                    node_embeddings=self._node_embeddings(),
                    action_embeddings=self._action_embeddings(),
                    model=model,
                    fingerprint_inputs={"dataset": "SYNTHETIC"},
                )

        fields = {
            "info_src": 0,
            "info_dst": 1,
            "info_src_type": 0,
            "info_dst_type": 1,
            "src_role": 0,
            "dst_role": 1,
            "raw_action": "EVENT_OPEN",
        }
        context = model.make_context(fields)

        np.testing.assert_allclose(context[:64], np.zeros((64,), dtype=np.float32))
        np.testing.assert_allclose(context[64:128], np.zeros((64,), dtype=np.float32))

    def test_fingerprint_rejects_non_finite_float_values(self) -> None:
        with self.assertRaisesRegex(ValueError, "finite"):
            x_context_fingerprint({"bad": float("nan")})

        with tempfile.TemporaryDirectory() as tmpdir:
            node_embeddings = self._node_embeddings()
            node_embeddings[0, 0] = np.nan
            with self.assertRaisesRegex(ValueError, "finite"):
                build_x_context_memmap(
                    path=Path(tmpdir) / "X_context_ema_fixed.memmap",
                    event_index=self._event_index(),
                    node_embeddings=node_embeddings,
                    action_embeddings=self._action_embeddings(),
                    model=self._model(),
                    fingerprint_inputs={"dataset": "SYNTHETIC"},
                )

    def test_s4d_complex_node_build_does_not_fail_fingerprinting(self) -> None:
        model = self._s4d_model()

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "X_context_s4d_complex_node.memmap"
            meta = build_x_context_memmap(
                path=path,
                event_index=self._event_index(),
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=model,
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )
            x = np.memmap(path, dtype=np.float32, mode="r", shape=(2, model.context_dim))
            shape = x.shape
            del x

        self.assertEqual(shape, (2, model.context_dim))
        self.assertEqual(meta["state_model"], "s4d_complex_node")
        self.assertIn("x_context_fingerprint", meta)

    def test_fingerprint_rejects_non_finite_complex_values(self) -> None:
        with self.assertRaisesRegex(ValueError, "finite"):
            x_context_fingerprint({"bad": complex(float("nan"), 0.0)})

        model = self._s4d_model()
        model.state_model.B_in[0, 0] = np.complex64(np.nan + 0.0j)

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaisesRegex(ValueError, "finite"):
                build_x_context_memmap(
                    path=Path(tmpdir) / "X_context_s4d_complex_node.memmap",
                    event_index=self._event_index(),
                    node_embeddings=self._node_embeddings(),
                    action_embeddings=self._action_embeddings(),
                    model=model,
                    fingerprint_inputs={"dataset": "SYNTHETIC"},
                )

    def test_fingerprint_normalizes_sets_deterministically(self) -> None:
        first = x_context_fingerprint({"splits": {"validation", "train", "test"}})
        second = x_context_fingerprint({"splits": {"test", "validation", "train"}})
        ordered = x_context_fingerprint({"splits": ["validation", "train", "test"]})

        self.assertEqual(first, second)
        self.assertNotEqual(first, ordered)

    def test_fingerprint_rejects_unsupported_objects(self) -> None:
        with self.assertRaisesRegex(TypeError, "not JSON-safe"):
            x_context_fingerprint({"unsupported": object()})

    def test_builder_does_not_mutate_caller_event_index_array(self) -> None:
        event_index = self._event_index()
        before = event_index.copy()

        with tempfile.TemporaryDirectory() as tmpdir:
            build_x_context_memmap(
                path=Path(tmpdir) / "X_context_ema_fixed.memmap",
                event_index=event_index,
                node_embeddings=self._node_embeddings(),
                action_embeddings=self._action_embeddings(),
                model=self._model(),
                fingerprint_inputs={"dataset": "SYNTHETIC"},
            )

        np.testing.assert_array_equal(event_index, before)


if __name__ == "__main__":
    unittest.main()
