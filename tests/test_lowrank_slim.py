from __future__ import annotations

import unittest

import numpy as np

from tflr_light.common import ENTITY_TYPES, RELATIONS
from tflr_light.lowrank_slim import SSPMLowRankConfig, SSPMLowRankModel, normalize_vector


def _row(
    src: int = 10,
    dst: int = 20,
    relation: int | None = None,
    src_type: int | None = None,
    dst_type: int | None = None,
    src_role: str = "process|test|src",
    dst_role: str = "file|test|dst",
) -> dict[str, int]:
    return {
        "info_src": int(src),
        "info_dst": int(dst),
        "relation_id": int(RELATIONS["write"] if relation is None else relation),
        "info_src_type": int(ENTITY_TYPES["process"] if src_type is None else src_type),
        "info_dst_type": int(ENTITY_TYPES["file"] if dst_type is None else dst_type),
        "src_role": src_role,
        "dst_role": dst_role,
    }


class SSPMLowRankSlimTest(unittest.TestCase):
    def test_context_dim_is_expected_for_default_slim_features(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))

        self.assertEqual(model.context_dim, 115)

    def test_make_context_shape_and_empty_state_slice_before_updates(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))

        context = model.make_context(_row())

        self.assertEqual(context.shape, (115,))
        np.testing.assert_array_equal(context[: 3 * model.config.latent_dim], np.zeros((96,)))

    def test_update_states_allocates_compact_slots_and_updates_state_array(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        z = normalize_vector(np.arange(1, 33, dtype=np.float32))

        model.update_states(_row(src=10, dst=20), z)

        self.assertEqual(model.state_slots, 2)
        self.assertEqual(model.node_to_slot, {10: 0, 20: 1})
        self.assertEqual(model.state_array.shape, (2, 32))
        self.assertGreater(float(np.linalg.norm(model.state_array[0])), 0.0)
        self.assertGreater(float(np.linalg.norm(model.state_array[1])), 0.0)
        slot_values = model.node_to_slot.values()

        self.assertFalse(any(isinstance(value, np.ndarray) for value in slot_values))

    def test_state_array_grows_by_capacity_not_per_slot_concatenate(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        z = normalize_vector(np.arange(1, 33, dtype=np.float32))

        for node in range(80):
            model.update_states(_row(src=node * 2, dst=node * 2 + 1), z)

        self.assertEqual(model.state_slots, 160)
        self.assertEqual(model.state_array.shape, (160, 32))
        self.assertGreaterEqual(model._state_array.shape[0], 160)
        self.assertLessEqual(model._state_array.shape[0], 256)

    def test_src_and_global_updates_use_raw_z_not_normalized_z(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        z = np.full((32,), 2.0, dtype=np.float32)

        model.update_states(_row(src=1, dst=2), z)

        np.testing.assert_allclose(model.state_array[0], model.g * z, rtol=1e-6)
        np.testing.assert_allclose(model.global_state, model.g * z, rtol=1e-6)

    def test_self_loop_open_uses_one_slot_and_updates_nonzero_state(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        row = _row(
            src=7,
            dst=7,
            relation=RELATIONS["open"],
            src_type=ENTITY_TYPES["process"],
            dst_type=ENTITY_TYPES["process"],
        )
        z = normalize_vector(np.linspace(0.1, 3.2, 32, dtype=np.float32))

        model.update_states(row, z)

        self.assertEqual(model.state_slots, 1)
        self.assertEqual(model.node_to_slot, {7: 0})
        self.assertGreater(float(np.linalg.norm(model.get_state(7))), 0.0)

    def test_residual_score_is_near_zero_for_identical_normalized_direction(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        z = normalize_vector(np.arange(1, 33, dtype=np.float32))

        score = model.residual_score(z, z)

        self.assertLessEqual(score, 1e-6)

    def test_predict_returns_latent_vector(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))

        pred = model.predict(_row())

        self.assertEqual(pred.shape, (32,))
        self.assertEqual(pred.dtype, np.float32)
        self.assertTrue(np.all(np.isfinite(pred)))

    def test_residual_score_rejects_bad_shape_and_non_finite_values(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        z = np.ones((32,), dtype=np.float32)

        with self.assertRaisesRegex(ValueError, "pred must have shape"):
            model.residual_score(np.ones((31,), dtype=np.float32), z)
        with self.assertRaisesRegex(ValueError, "z must contain only finite values"):
            bad = z.copy()
            bad[0] = np.nan
            model.residual_score(z, bad)

    def test_update_states_rejects_non_finite_z(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        z = np.ones((32,), dtype=np.float32)
        z[3] = np.inf

        with self.assertRaisesRegex(ValueError, "z must contain only finite values"):
            model.update_states(_row(), z)

    def test_invalid_config_is_rejected(self) -> None:
        invalid_configs = [
            SSPMLowRankConfig(l2=-0.1),
            SSPMLowRankConfig(lambda_mse=-0.1),
            SSPMLowRankConfig(epochs=0),
        ]

        for config in invalid_configs:
            with self.subTest(config=config):
                with self.assertRaises(ValueError):
                    SSPMLowRankModel(config)

    def test_public_state_and_context_do_not_expose_time_or_rarity_fields(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        model.update_states(_row(), normalize_vector(np.ones((32,), dtype=np.float32)))

        public_keys = set(model.__dict__) | set(model.state_dict())
        blocked = {"last_seen", "last_edge_seen", "edge_rarity", "src_rarity", "dst_rarity"}

        self.assertTrue(blocked.isdisjoint(public_keys))
        self.assertEqual(model.make_context(_row()).shape, (115,))

    def test_train_batch_reports_epoch_losses(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=4, rank=2, epochs=3))
        contexts = np.zeros((4, model.context_dim), dtype=np.float32)
        targets = np.ones((4, 4), dtype=np.float32)

        stats = model.train_batch(contexts, targets, log_prefix="[TEST]")

        self.assertEqual(stats["epochs"], 3)
        self.assertEqual(len(stats["loss_by_epoch"]), 3)
        self.assertIn("final_loss", stats)

    def test_train_batch_keeps_parameters_finite_for_long_training(self) -> None:
        config = SSPMLowRankConfig(
            latent_dim=8,
            rank=4,
            batch_size=16,
            learning_rate=1.0,
            epochs=60,
            context_mode="with_action",
            action_count=10,
            seed=3,
        )
        model = SSPMLowRankModel(config)
        rng = np.random.default_rng(7)
        contexts = rng.normal(0.0, 5.0, size=(96, model.context_dim)).astype(np.float32)
        targets = np.stack(
            [
                normalize_vector(rng.normal(0.0, 1.0, size=(model.latent_dim,)).astype(np.float32))
                for _ in range(96)
            ],
        )

        stats = model.train_batch(contexts, targets)

        self.assertTrue(np.all(np.isfinite(model.c1)))
        self.assertTrue(np.all(np.isfinite(model.c2)))
        self.assertTrue(np.all(np.isfinite(model.bias)))
        self.assertTrue(np.all(np.isfinite(np.asarray(stats["loss_by_epoch"], dtype=np.float32))))
        self.assertIn("stopped_early", stats)

    def test_train_batch_stops_when_loss_no_longer_improves(self) -> None:
        config = SSPMLowRankConfig(
            latent_dim=4,
            rank=2,
            batch_size=8,
            learning_rate=0.01,
            epochs=100,
            early_stop_min_delta=1e-4,
            early_stop_patience=3,
            seed=11,
        )
        model = SSPMLowRankModel(config)
        contexts = np.zeros((32, model.context_dim), dtype=np.float32)
        targets = np.ones((32, model.latent_dim), dtype=np.float32)

        stats = model.train_batch(contexts, targets)

        self.assertTrue(stats["stopped_early"])
        self.assertEqual(stats["stop_reason"], "loss_plateau")
        self.assertLess(stats["epochs_completed"], 100)
        self.assertEqual(len(stats["loss_by_epoch"]), stats["epochs_completed"])

    def test_with_action_context_dim(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(latent_dim=4, rank=2, context_mode="with_action", action_count=10),
        )

        self.assertEqual(model.context_dim, 3 * 4 + 10 + 2 * len(ENTITY_TYPES))

    def test_no_action_context_dim(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(latent_dim=4, rank=2, context_mode="no_action", action_count=10),
        )

        self.assertEqual(model.context_dim, 3 * 4 + 2 * len(ENTITY_TYPES))

    def test_no_global_context_dim_removes_global_state(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                context_mode="no_action",
                global_context_mode="no_global",
            ),
        )

        self.assertEqual(model.context_dim, 2 * 4 + 2 * len(ENTITY_TYPES))

    def test_bounded_state_evicts_inactive_non_risk_slot(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                state_memory_mode="bounded",
                max_exact_states=2,
                min_inactive_events=0,
                prototype_count=8,
            ),
        )
        z = normalize_vector(np.arange(1, 5, dtype=np.float32))

        model.update_states(_row(src=1, dst=2), z)
        self.assertEqual(model.state_slots, 2)
        model.update_states(_row(src=3, dst=4), z)

        self.assertEqual(model.state_slots, 2)
        self.assertGreaterEqual(model.state_memory_stats()["eviction_count"], 2)
        self.assertNotIn(1, model.node_to_slot)

    def test_bounded_state_protects_model_alerted_risk_nodes(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                state_memory_mode="bounded",
                max_exact_states=2,
                min_inactive_events=0,
                prototype_count=8,
            ),
        )
        z = normalize_vector(np.arange(1, 5, dtype=np.float32))

        model.update_states(_row(src=1, dst=2), z)
        model.mark_risk_node(1)
        model.mark_risk_node(2)
        model.update_states(_row(src=3, dst=4), z)

        self.assertGreater(model.state_slots, 2)
        self.assertGreater(model.state_memory_stats()["overflow_count"], 0)
        self.assertIn(1, model.node_to_slot)
        self.assertIn(2, model.node_to_slot)

    def test_state_dict_excludes_online_node_state(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                state_memory_mode="bounded",
                max_exact_states=2,
            ),
        )
        model.update_states(_row(src=1, dst=2), normalize_vector(np.ones((4,), dtype=np.float32)))

        state = model.state_dict()

        self.assertNotIn("node_to_slot", state)
        self.assertNotIn("_state_array", state)
        self.assertEqual(state["config"]["state_memory_mode"], "bounded")


if __name__ == "__main__":
    unittest.main()
