from __future__ import annotations

import unittest

import numpy as np

from tflr_light.sspm_state_models import build_state_model


class SSPMStateModelsTest(unittest.TestCase):
    def _message(self, dim: int = 64) -> np.ndarray:
        return np.linspace(0.1, 1.0, dim, dtype=np.float32)

    def test_ema_fixed_step_and_read_have_expected_shape(self) -> None:
        model = build_state_model("ema_fixed", state_dim=64, target_dim=64, seed=11)
        state = np.zeros((64,), dtype=np.float32)

        updated = model.step(state, self._message(), q_t=1.0)
        read = model.read(updated)

        self.assertEqual(updated.shape, (64,))
        self.assertEqual(read.shape, (64,))
        self.assertTrue(np.all(np.isfinite(updated)))
        self.assertGreater(float(np.linalg.norm(read)), 0.0)

    def test_real_diag_learnable_serializes_gamma_theta_as_trainable_parameters(self) -> None:
        model = build_state_model("real_diag_learnable", state_dim=64, target_dim=64, seed=13)
        state = np.zeros((64,), dtype=np.float32)
        updated = model.step(state, self._message(), q_t=1.0)
        payload = model.state_dict()
        restored = build_state_model(
            "real_diag_learnable",
            state_dim=64,
            target_dim=64,
            seed=99,
            state=payload,
        )

        np.testing.assert_allclose(restored.gamma, model.gamma)
        np.testing.assert_allclose(restored.theta, model.theta)
        np.testing.assert_allclose(restored.step(state, self._message(), q_t=1.0), updated)
        self.assertTrue(bool(payload["trainable"]))

    def test_s4d_complex_node_has_fixed_complex_reservoir_and_round_trip(self) -> None:
        model = build_state_model("s4d_complex_node", state_dim=64, target_dim=64, seed=17)
        state = np.zeros((64,), dtype=np.float32)

        updated = model.step(state, self._message(), q_t=1.0)
        read = model.read(updated)
        payload = model.state_dict()
        restored = build_state_model(
            "s4d_complex_node",
            state_dim=64,
            target_dim=64,
            seed=5,
            state=payload,
        )

        self.assertEqual(updated.shape, (64,))
        self.assertEqual(read.shape, (64,))
        self.assertTrue(np.all(np.isfinite(updated)))
        self.assertTrue(np.all(np.isfinite(read)))
        np.testing.assert_allclose(restored.read(updated), read, rtol=1e-6, atol=1e-6)
        self.assertFalse(bool(payload["trainable"]))

    def test_s4d_complex_node_initialization_matches_first_version_spec(self) -> None:
        model = build_state_model("s4d_complex_node", state_dim=64, target_dim=64, seed=17)

        np.testing.assert_allclose(
            model.log_A_real,
            np.full((32,), np.log(0.5), dtype=np.float32),
        )
        np.testing.assert_allclose(
            model.A_imag,
            np.arange(32, dtype=np.float32) * np.float32(np.pi),
        )
        self.assertGreaterEqual(float(np.min(np.exp(model.log_dt))), 0.001)
        self.assertLessEqual(float(np.max(np.exp(model.log_dt))), 0.1)

    def test_invalid_state_model_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown SSPM state_model"):
            build_state_model("missing", state_dim=64, target_dim=64, seed=1)


if __name__ == "__main__":
    unittest.main()
