from __future__ import annotations

import unittest

import numpy as np

from tflr_light.common import ENTITY_TYPES, RELATIONS
from tflr_light.lowrank_slim import SSPMLowRankConfig, SSPMLowRankModel, normalize_vector
from tflr_light.sspm_calibration import ResidualCalibrationStats, UpdateGateCalibrator


def _row(
    src: int = 10,
    dst: int = 20,
    relation: int | None = None,
    src_type: int | None = None,
    dst_type: int | None = None,
    src_role: str = "process|test|src",
    dst_role: str = "file|test|dst",
    action: str = "EVENT_WRITE",
) -> dict[str, int | str]:
    return {
        "info_src": int(src),
        "info_dst": int(dst),
        "relation_id": int(RELATIONS["write"] if relation is None else relation),
        "action_id": int(RELATIONS["write"] if relation is None else relation),
        "action": action,
        "raw_action": action,
        "info_src_type": int(ENTITY_TYPES["process"] if src_type is None else src_type),
        "info_dst_type": int(ENTITY_TYPES["file"] if dst_type is None else dst_type),
        "src_role": src_role,
        "dst_role": dst_role,
        "src_type_name": "process",
        "dst_type_name": "file",
    }


class SSPMLowRankSlimTest(unittest.TestCase):
    def test_context_dim_is_expected_for_default_slim_features(self) -> None:
        model = SSPMLowRankModel()

        self.assertEqual(model.context_dim, 146)
        self.assertEqual(model.config.state_model, "ema_fixed")
        self.assertEqual(model.config.context_action_mode, "raw_orthrus10")

    def test_make_context_shape_and_empty_state_slice_before_updates(self) -> None:
        model = SSPMLowRankModel()

        context = model.make_context(_row(action="EVENT_WRITE"))

        self.assertEqual(context.shape, (146,))
        np.testing.assert_array_equal(context[: 2 * model.config.state_dim], np.zeros((128,)))

    def test_update_states_allocates_compact_slots_and_updates_state_array(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=32,
                rank=8,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
            ),
        )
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
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=32,
                rank=8,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
            ),
        )
        z = normalize_vector(np.arange(1, 33, dtype=np.float32))

        for node in range(80):
            model.update_states(_row(src=node * 2, dst=node * 2 + 1), z)

        self.assertEqual(model.state_slots, 160)
        self.assertEqual(model.state_array.shape, (160, 32))
        self.assertGreaterEqual(model._state_array.shape[0], 160)
        self.assertLessEqual(model._state_array.shape[0], 256)

    def test_src_and_global_updates_use_raw_z_not_normalized_z(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=32,
                rank=8,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
            ),
        )
        z = np.full((32,), 2.0, dtype=np.float32)

        model.update_states(_row(src=1, dst=2), z)

        np.testing.assert_allclose(model.state_array[0], model.g * z, rtol=1e-6)
        np.testing.assert_allclose(model.global_state, model.g * z, rtol=1e-6)

    def test_self_loop_open_uses_one_slot_and_updates_nonzero_state(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=32,
                rank=8,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
            ),
        )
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
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=32,
                rank=8,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
            ),
        )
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

    def test_train_batch_step_updates_parameters_and_reports_loss(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(latent_dim=4, rank=2, learning_rate=0.01, seed=29),
        )
        contexts = np.zeros((3, model.context_dim), dtype=np.float32)
        contexts[:, :4] = np.asarray(
            [
                [1.0, 0.0, 0.5, -0.5],
                [0.0, 1.0, -0.5, 0.5],
                [1.0, 1.0, 0.25, -0.25],
            ],
            dtype=np.float32,
        )
        targets = np.asarray(
            [
                [1.0, 0.0, 0.0, 0.0],
                [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0],
            ],
            dtype=np.float32,
        )
        initial_c1 = model.c1.copy()

        stats = model.train_batch_step(contexts, targets)

        self.assertTrue(np.isfinite(stats["loss"]))
        self.assertEqual(stats["batch_size"], 3)
        self.assertFalse(np.array_equal(model.c1, initial_c1))

    def test_stream_train_batches_does_not_require_full_context_array(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(latent_dim=4, rank=2, learning_rate=0.01, seed=31),
        )

        def rows(epoch: int):
            for index in range(5):
                context = np.zeros((model.context_dim,), dtype=np.float32)
                context[index % model.context_dim] = float(epoch + index + 1)
                target = np.zeros((model.latent_dim,), dtype=np.float32)
                target[index % model.latent_dim] = 1.0
                yield context, target

        stats = model.train_stream_batches(rows, epochs=2, batch_events=2)

        self.assertEqual(stats["train_data_mode"], "stream_event")
        self.assertEqual(stats["train_epochs_completed"], 2)
        self.assertEqual(stats["train_events_seen_total"], 10)
        self.assertEqual(stats["batch_events"], 2)

    def test_train_batch_does_not_move_exact_batch_fit(self) -> None:
        config = SSPMLowRankConfig(
            latent_dim=4,
            target_dim=4,
            state_dim=4,
            rank=2,
            batch_size=4,
            epochs=1,
            learning_rate=0.01,
            l2=0.0,
        )
        model = SSPMLowRankModel(config)
        target = normalize_vector(np.asarray([1.0, 2.0, 3.0, 4.0], dtype=np.float32))
        contexts = np.zeros((4, model.context_dim), dtype=np.float32)
        targets = np.tile(target, (4, 1)).astype(np.float32)
        model.c1[:] = 0.0
        model.c2[:] = 0.0
        model.bias[:] = target

        model.train_batch(contexts, targets)

        np.testing.assert_allclose(model.bias, target, atol=1e-7)
        self.assertLessEqual(model.residual_score(model.bias, target), 1e-8)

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
        targets = np.zeros((32, model.latent_dim), dtype=np.float32)

        stats = model.train_batch(contexts, targets)

        self.assertTrue(stats["stopped_early"])
        self.assertEqual(stats["stop_reason"], "loss_plateau")
        self.assertLess(stats["epochs_completed"], 100)
        self.assertEqual(len(stats["loss_by_epoch"]), stats["epochs_completed"])

    def test_with_action_context_dim(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                context_mode="with_action",
                context_action_mode="legacy",
                action_count=10,
                global_context_mode="with_global",
                state_memory_policy="legacy",
            ),
        )

        self.assertEqual(model.context_dim, 3 * 4 + 10 + 2 * len(ENTITY_TYPES))

    def test_no_action_context_dim(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                context_mode="no_action",
                action_count=10,
                global_context_mode="with_global",
                state_memory_policy="legacy",
            ),
        )

        self.assertEqual(model.context_dim, 3 * 4 + 2 * len(ENTITY_TYPES))

    def test_no_global_context_dim_removes_global_state(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                context_mode="no_action",
                global_context_mode="no_global",
                state_memory_policy="legacy",
            ),
        )

        self.assertEqual(model.context_dim, 2 * 4 + 2 * len(ENTITY_TYPES))

    def test_bounded_state_evicts_inactive_non_risk_slot(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="bounded",
                state_memory_policy="legacy",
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
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="bounded",
                state_memory_policy="legacy",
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
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="bounded",
                state_memory_policy="legacy",
                max_exact_states=2,
            ),
        )
        model.update_states(_row(src=1, dst=2), normalize_vector(np.ones((4,), dtype=np.float32)))

        state = model.state_dict()

        self.assertNotIn("node_to_slot", state)
        self.assertNotIn("_state_array", state)
        self.assertEqual(state["config"]["state_memory_mode"], "bounded")

    def test_legacy_context_configuration_remains_supported(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=32,
                state_dim=32,
                target_dim=32,
                rank=8,
                context_action_mode="legacy",
                action_count=11,
                global_context_mode="with_global",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
            ),
        )

        self.assertEqual(model.context_dim, 115)

    def test_e3_and_e4_state_models_predict_and_update_shapes(self) -> None:
        for state_model in ("real_diag_learnable", "s4d_complex_node"):
            with self.subTest(state_model=state_model):
                model = SSPMLowRankModel(
                    SSPMLowRankConfig(
                        latent_dim=64,
                        state_dim=64,
                        target_dim=64,
                        rank=32,
                        state_model=state_model,
                    ),
                )
                z = normalize_vector(np.arange(1, 65, dtype=np.float32))

                pred = model.predict(_row(action="EVENT_READ"))
                model.update_states(_row(action="EVENT_READ"), z)

                self.assertEqual(pred.shape, (64,))
                self.assertEqual(model.state_slots, 1)
                self.assertEqual(model.state_dict()["state_model"]["name"], state_model)

    def test_real_diag_gamma_stats_records_initial_values(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=8,
                target_dim=8,
                state_dim=8,
                rank=4,
                state_model="real_diag_learnable",
                real_diag_train_gamma=True,
            ),
        )

        stats = model.real_diag_gamma_stats()

        self.assertTrue(stats["real_diag_train_gamma"])
        self.assertTrue(stats["real_diag_gamma_active"])
        self.assertGreater(stats["gamma_initial_mean"], 0.0)
        self.assertEqual(stats["gamma_delta_l2"], 0.0)

    def test_real_diag_online_training_updates_gamma(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=8,
                target_dim=8,
                state_dim=8,
                rank=4,
                batch_size=2,
                epochs=5,
                state_model="real_diag_learnable",
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
                context_action_mode="legacy",
                action_count=13,
                real_diag_train_gamma=True,
                real_diag_gamma_lr=0.05,
                real_diag_gamma_grad_clip=10.0,
            ),
        )
        rows_and_targets = [
            (
                _row(src=1, dst=2, action="EVENT_WRITE"),
                normalize_vector(np.arange(1, 9, dtype=np.float32)),
            ),
            (
                _row(src=1, dst=2, action="EVENT_WRITE"),
                normalize_vector(np.arange(8, 0, -1, dtype=np.float32)),
            ),
            (
                _row(src=1, dst=2, action="EVENT_READ"),
                normalize_vector(np.asarray([1, 3, 5, 7, 2, 4, 6, 8], dtype=np.float32)),
            ),
        ]

        stats = model.train_real_diag_online(rows_and_targets)

        self.assertTrue(stats["real_diag_train_gamma"])
        self.assertEqual(stats["sensitivity_mode"], "online_stop_message")
        self.assertGreater(stats["gamma_delta_l2"], 0.0)
        self.assertGreater(stats["gamma_grad_norm_max"], 0.0)
        self.assertEqual(stats["train_events_actual"], 3)

    def test_probationary_update_uses_information_flow_source_type_for_lambda_rho(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=64,
                state_dim=64,
                target_dim=64,
                rank=32,
                state_memory_mode="bounded",
                state_memory_policy="probationary_lru",
            ),
        )
        z = normalize_vector(np.arange(1, 65, dtype=np.float32))
        row = _row(
            src=20,
            dst=10,
            relation=RELATIONS["read"],
            src_type=ENTITY_TYPES["file"],
            dst_type=ENTITY_TYPES["process"],
            action="EVENT_READ",
        )
        row["src_type_name"] = "file"
        row["dst_type_name"] = "process"

        model.update_states(row, z)

        self.assertAlmostEqual(model.last_lambda_t, 0.03, places=6)
        self.assertAlmostEqual(model.last_rho_t, 0.015, places=6)

    def test_raw_orthrus_action_context_rejects_unknown_action(self) -> None:
        model = SSPMLowRankModel()

        with self.assertRaisesRegex(ValueError, "unknown raw ORTHRUS10 action"):
            model.make_context(_row(action="EVENT_CLOSE"))

    def test_raw_mse_score_uses_raw_vectors_for_mse(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=2,
                rank=1,
                residual_score_mode="raw_mse",
                residual_alpha_cos=0.0,
                residual_beta_mse=1.0,
            ),
        )
        pred = np.asarray([2.0, 0.0], dtype=np.float32)
        true = np.asarray([1.0, 0.0], dtype=np.float32)

        score = model.residual_score(pred, true, action="EVENT_WRITE")

        self.assertAlmostEqual(score, 0.5, places=6)

    def test_var_calibrated_score_requires_fitted_calibration(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=2,
                rank=1,
                residual_score_mode="var_calibrated",
                residual_calibration="action_diag",
            ),
        )

        with self.assertRaisesRegex(ValueError, "residual calibration is not fitted"):
            model.residual_score(
                np.asarray([0.0, 0.0], dtype=np.float32),
                np.asarray([1.0, 1.0], dtype=np.float32),
                action="EVENT_WRITE",
            )

    def test_var_calibrated_score_uses_attached_calibration(self) -> None:
        stats = ResidualCalibrationStats(latent_dim=2, min_count=2)
        stats.update("EVENT_WRITE", np.asarray([1.0, 1.0], dtype=np.float32))
        stats.update("EVENT_WRITE", np.asarray([3.0, 5.0], dtype=np.float32))
        calibration = stats.finalize()
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=2,
                rank=1,
                residual_score_mode="var_calibrated",
                residual_calibration="action_diag",
                residual_alpha_cos=0.0,
                residual_beta_var=1.0,
            ),
        )
        model.set_residual_calibration(calibration)

        score = model.residual_score(
            np.asarray([0.0, 0.0], dtype=np.float32),
            np.asarray([1.0, 1.0], dtype=np.float32),
            action="EVENT_WRITE",
        )

        self.assertTrue(np.isfinite(score))
        self.assertGreater(score, 0.0)

    def test_quantile_gate_affects_state_update_not_event_score(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
                update_gate_mode="quantile",
                update_gate_q_min=0.25,
                update_gate_eta=1.0,
            ),
        )
        gate = UpdateGateCalibrator(quantile=0.5, q_min=0.25, eta=1.0).fit([1.0, 1.0, 1.0])
        model.set_update_gate_calibrator(gate)
        z = np.ones((4,), dtype=np.float32)

        event_score = model.residual_score(z, z, action="EVENT_WRITE")
        model.update_states(
            _row(src=1, dst=2),
            z,
            residual_score=10.0,
            enable_update_gate=True,
        )

        self.assertLess(model.last_q_t, 1.0)
        self.assertAlmostEqual(event_score, 0.0, places=6)

    def test_quantile_gate_can_be_disabled_for_validation_updates(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                latent_dim=4,
                rank=2,
                state_memory_mode="unbounded",
                state_memory_policy="legacy",
                update_gate_mode="quantile",
                update_gate_q_min=0.25,
            ),
        )
        gate = UpdateGateCalibrator(quantile=0.5, q_min=0.25, eta=1.0).fit([1.0, 1.0, 1.0])
        model.set_update_gate_calibrator(gate)

        model.update_states(
            _row(src=1, dst=2),
            np.ones((4,), dtype=np.float32),
            residual_score=10.0,
            enable_update_gate=False,
        )

        self.assertEqual(model.last_q_t, 1.0)

    def test_ofsm_requires_probationary_lru_memory(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "OFSM requires state_memory_mode=bounded and sspm_state_memory_policy=probationary_lru",
        ):
            SSPMLowRankModel(
                SSPMLowRankConfig(
                    state_memory_mode="bounded",
                    state_memory_policy="legacy",
                    state_merge_mode="online_fourier",
                ),
            )

    def test_lowrank_state_memory_stats_include_ofsm_defaults_when_disabled(self) -> None:
        model = SSPMLowRankModel(SSPMLowRankConfig())

        stats = model.state_memory_stats()

        self.assertEqual(stats["state_merge_mode"], "none")
        self.assertEqual(stats["num_clusters"], 0)
        self.assertEqual(stats["num_clustered_nodes"], 0)

    def test_lowrank_online_fourier_updates_last_merge_metadata(self) -> None:
        model = SSPMLowRankModel(
            SSPMLowRankConfig(
                state_merge_mode="online_fourier",
                state_memory_mode="bounded",
                state_memory_policy="probationary_lru",
                probationary_min_count=1,
            ),
        )
        row = _row(src=1, dst=2)
        row["src_type_name"] = "process"
        row["dst_type_name"] = "process"
        row["raw_action"] = "EVENT_READ"
        z = np.ones((64,), dtype=np.float32)

        model.update_states(row, z)

        self.assertEqual(model.last_state_merge_metadata["mode"], "online_fourier")
        self.assertEqual(model.state_memory_stats()["state_merge_mode"], "online_fourier")


if __name__ == "__main__":
    unittest.main()
