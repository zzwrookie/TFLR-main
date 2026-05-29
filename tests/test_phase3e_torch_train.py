from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from tflr_light.lowrank_slim import SSPMLowRankConfig, SSPMLowRankModel
from tflr_light.phase3e_event_index import EVENT_INDEX_DTYPE
from tflr_light.phase3e_torch_train import train_lowrank_head_torch


class Phase3ETorchTrainTest(unittest.TestCase):
    def _fixtures(
        self,
        rows: int = 8,
    ) -> tuple[
        np.ndarray,
        np.ndarray,
        np.ndarray,
        np.ndarray,
        SSPMLowRankModel,
    ]:
        rng = np.random.default_rng(3)
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=64,
                target_dim=64,
                state_dim=64,
                rank=16,
                context_mode="with_action",
                context_action_mode="raw_orthrus10",
                global_context_mode="no_global",
                seed=23,
            ),
        )
        x_context = rng.normal(size=(rows, model.context_dim)).astype(np.float32)
        event_index = np.zeros((rows,), dtype=EVENT_INDEX_DTYPE)
        event_index["event_id"] = np.arange(rows, dtype=np.int64)
        event_index["src_node_idx"] = np.arange(rows) % 4
        event_index["dst_node_idx"] = (np.arange(rows) + 1) % 4
        event_index["action_id"] = np.arange(rows) % 10
        node_embeddings = rng.normal(size=(4, 64)).astype(np.float32)
        action_embeddings = rng.normal(size=(10, 64)).astype(np.float32)
        return x_context, event_index, node_embeddings, action_embeddings, model

    def test_torch_train_cpu_updates_weights_and_exports_numpy_inference(self) -> None:
        x_context, event_index, node_embeddings, action_embeddings, model = self._fixtures()
        before_c1 = model.c1.copy()

        stats = train_lowrank_head_torch(
            model=model,
            x_context=x_context,
            event_index=event_index,
            node_embeddings=node_embeddings,
            action_embeddings=action_embeddings,
            epochs=2,
            batch_events=4,
            lr=0.001,
            weight_decay=0.0,
            device="cpu",
        )

        self.assertEqual(stats["sspm_train_backend"], "torch_cpu")
        self.assertEqual(stats["torch_device"], "cpu")
        self.assertEqual(stats["torch_batch_events"], 4)
        self.assertEqual(stats["torch_epochs_completed"], 2)
        self.assertIn("torch_train_loss_best", stats)
        self.assertIn("torch_early_stop_reason", stats)
        self.assertFalse(np.array_equal(model.c1, before_c1))
        pred = model.predict_from_context(x_context[:2])
        self.assertEqual(pred.shape, (2, 64))
        self.assertTrue(np.all(np.isfinite(pred)))

    def test_shape_mismatch_between_x_context_and_event_index_fails(self) -> None:
        x_context, event_index, node_embeddings, action_embeddings, model = self._fixtures()

        with self.assertRaisesRegex(ValueError, "row count mismatch"):
            train_lowrank_head_torch(
                model=model,
                x_context=x_context[:-1],
                event_index=event_index,
                node_embeddings=node_embeddings,
                action_embeddings=action_embeddings,
                epochs=1,
                batch_events=4,
                lr=0.001,
                weight_decay=0.0,
                device="cpu",
            )

    def test_node_and_action_embeddings_are_not_mutated(self) -> None:
        x_context, event_index, node_embeddings, action_embeddings, model = self._fixtures()
        node_before = node_embeddings.copy()
        action_before = action_embeddings.copy()

        train_lowrank_head_torch(
            model=model,
            x_context=x_context,
            event_index=event_index,
            node_embeddings=node_embeddings,
            action_embeddings=action_embeddings,
            epochs=1,
            batch_events=3,
            lr=0.001,
            weight_decay=0.0,
            device="cpu",
        )

        np.testing.assert_array_equal(node_embeddings, node_before)
        np.testing.assert_array_equal(action_embeddings, action_before)

    def test_cuda_requested_but_unavailable_fails_fast(self) -> None:
        x_context, event_index, node_embeddings, action_embeddings, model = self._fixtures()

        with mock.patch("torch.cuda.is_available", return_value=False):
            with self.assertRaisesRegex(ValueError, "CUDA is unavailable"):
                train_lowrank_head_torch(
                    model=model,
                    x_context=x_context,
                    event_index=event_index,
                    node_embeddings=node_embeddings,
                    action_embeddings=action_embeddings,
                    epochs=1,
                    batch_events=4,
                    lr=0.001,
                    weight_decay=0.0,
                    device="cuda",
                )

    def test_predict_from_context_and_set_lowrank_weights_validate_shapes(self) -> None:
        x_context, _, _, _, model = self._fixtures()
        pred_one = model.predict_from_context(x_context[0])

        self.assertEqual(pred_one.shape, (64,))
        with self.assertRaisesRegex(ValueError, "context must have shape"):
            model.predict_from_context(np.zeros((2, model.context_dim + 1), dtype=np.float32))
        with self.assertRaisesRegex(ValueError, "c1 shape mismatch"):
            model.set_lowrank_weights(
                np.zeros((model.context_dim + 1, model.rank), dtype=np.float32),
                model.c2,
                model.bias,
            )
        with self.assertRaisesRegex(ValueError, "c2 shape mismatch"):
            model.set_lowrank_weights(
                model.c1,
                np.zeros((model.rank, model.latent_dim + 1), dtype=np.float32),
                model.bias,
            )
        with self.assertRaisesRegex(ValueError, "bias shape mismatch"):
            model.set_lowrank_weights(
                model.c1,
                model.c2,
                np.zeros((model.latent_dim + 1,), dtype=np.float32),
            )

    def test_memmap_x_context_input_is_accepted(self) -> None:
        x_context, event_index, node_embeddings, action_embeddings, model = self._fixtures()

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "X_context.memmap"
            mapped = np.memmap(path, dtype=np.float32, mode="w+", shape=x_context.shape)
            mapped[:] = x_context[:]
            mapped.flush()
            reopened = np.memmap(path, dtype=np.float32, mode="r", shape=x_context.shape)
            stats = train_lowrank_head_torch(
                model=model,
                x_context=reopened,
                event_index=event_index,
                node_embeddings=node_embeddings,
                action_embeddings=action_embeddings,
                epochs=1,
                batch_events=4,
                lr=0.001,
                weight_decay=0.0,
                device="cpu",
            )
            del reopened
            del mapped

        self.assertEqual(stats["torch_epochs_completed"], 1)
        self.assertTrue(np.all(np.isfinite(model.predict_from_context(x_context[:1]))))


if __name__ == "__main__":
    unittest.main()
