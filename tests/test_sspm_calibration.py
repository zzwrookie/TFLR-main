from __future__ import annotations

import unittest

import numpy as np

from tflr_light.sspm_calibration import ResidualCalibrationStats, UpdateGateCalibrator
from tflr_light.sspm_simple_gates import ORTHRUS10_RAW_ACTIONS


class SSPMCalibrationTest(unittest.TestCase):
    def test_action_diag_finalization_covers_all_raw_actions_with_fallbacks(self) -> None:
        stats = ResidualCalibrationStats(latent_dim=3, epsilon=1e-6, min_count=2)
        for index, action in enumerate(ORTHRUS10_RAW_ACTIONS):
            residual = np.asarray([index, index + 1, index + 2], dtype=np.float32)
            stats.update(action, residual)
        stats.update("EVENT_WRITE", np.asarray([9.0, 10.0, 11.0], dtype=np.float32))

        model = stats.finalize()
        summary = model.summary()

        self.assertEqual(set(summary["calibration_actions"]), set(ORTHRUS10_RAW_ACTIONS))
        self.assertEqual(summary["global_count"], 11)
        self.assertEqual(summary["actions"]["EVENT_WRITE"]["count"], 2)
        self.assertFalse(summary["actions"]["EVENT_WRITE"]["global_fallback"])
        self.assertTrue(summary["actions"]["EVENT_CLONE"]["global_fallback"])
        self.assertEqual(summary["fallback_actions_count"], 9)

    def test_action_diag_requires_at_least_two_global_residuals(self) -> None:
        stats = ResidualCalibrationStats(latent_dim=3, epsilon=1e-6, min_count=2)
        stats.update("EVENT_WRITE", np.asarray([1.0, 2.0, 3.0], dtype=np.float32))

        with self.assertRaisesRegex(ValueError, "global residual count"):
            stats.finalize()

    def test_var_calibrated_score_uses_action_or_global_variance(self) -> None:
        stats = ResidualCalibrationStats(latent_dim=2, epsilon=1e-6, min_count=2)
        stats.update("EVENT_WRITE", np.asarray([1.0, 1.0], dtype=np.float32))
        stats.update("EVENT_WRITE", np.asarray([3.0, 5.0], dtype=np.float32))
        stats.update("EVENT_READ", np.asarray([0.0, 2.0], dtype=np.float32))
        model = stats.finalize()

        score = model.score_var_calibrated(
            "EVENT_WRITE",
            z_hat=np.asarray([0.0, 0.0], dtype=np.float32),
            z_true=np.asarray([1.0, 1.0], dtype=np.float32),
            alpha_cos=0.0,
            beta_var=1.0,
        )

        self.assertTrue(np.isfinite(score))
        self.assertGreater(score, 0.0)

    def test_update_gate_quantile_fails_fast_without_validation_scores(self) -> None:
        gate = UpdateGateCalibrator(quantile=0.99, q_min=0.05, eta=1.0)

        with self.assertRaisesRegex(ValueError, "validation residual scores"):
            gate.fit([])

    def test_update_gate_returns_one_below_threshold_and_decay_above(self) -> None:
        gate = UpdateGateCalibrator(quantile=0.5, q_min=0.2, eta=1.0)
        gate.fit([1.0, 2.0, 3.0])

        self.assertEqual(gate.compute_q(2.0), 1.0)
        self.assertEqual(gate.compute_q(1.5), 1.0)
        self.assertGreaterEqual(gate.compute_q(10.0), 0.2)
        self.assertLess(gate.compute_q(3.0), 1.0)
        self.assertEqual(gate.summary()["threshold"], 2.0)

    def test_update_gate_validation_max_uses_max_score(self) -> None:
        gate = UpdateGateCalibrator(
            quantile=0.5,
            q_min=0.2,
            eta=1.0,
            threshold_mode="validation_max",
        )
        gate.fit([1.0, 2.0, 3.0])

        summary = gate.summary()
        self.assertEqual(summary["threshold_mode"], "validation_max")
        self.assertEqual(summary["quantile"], 0.5)
        self.assertEqual(summary["threshold"], 3.0)
        self.assertEqual(gate.compute_q(3.0), 1.0)
        self.assertLess(gate.compute_q(4.0), 1.0)


if __name__ == "__main__":
    unittest.main()
