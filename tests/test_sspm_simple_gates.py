from __future__ import annotations

import unittest

import numpy as np

from tflr_light.sspm_simple_gates import (
    LAMBDA_ACTION,
    ORTHRUS10_RAW_ACTIONS,
    RAW_ACTION_IDS,
    RHO_ACTION,
    SRC_TYPE_SCALE,
    fixed_update_gate,
    lambda_rho_for_event,
    normalize_raw_action,
    raw_action_one_hot,
    validate_raw_action_tables,
)


class SSPMSimpleGatesTest(unittest.TestCase):
    def test_raw_action_tables_cover_exact_orthrus10_set(self) -> None:
        validate_raw_action_tables()

        expected = set(ORTHRUS10_RAW_ACTIONS)
        self.assertEqual(set(RAW_ACTION_IDS), expected)
        self.assertEqual(set(LAMBDA_ACTION), expected)
        self.assertEqual(set(RHO_ACTION), expected)
        self.assertEqual(len(RAW_ACTION_IDS), 10)

    def test_normalize_raw_action_accepts_upper_and_lower_event_tokens(self) -> None:
        self.assertEqual(normalize_raw_action("EVENT_READ"), "EVENT_READ")
        self.assertEqual(normalize_raw_action("event_read"), "EVENT_READ")

    def test_unknown_action_fails_fast_for_raw_context(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown raw ORTHRUS10 action"):
            raw_action_one_hot("EVENT_CLOSE")

    def test_raw_action_one_hot_is_ten_dimensional(self) -> None:
        vector = raw_action_one_hot("EVENT_CONNECT")

        self.assertEqual(vector.shape, (10,))
        self.assertEqual(vector.dtype, np.float32)
        self.assertEqual(float(vector.sum()), 1.0)
        self.assertEqual(float(vector[RAW_ACTION_IDS["EVENT_CONNECT"]]), 1.0)

    def test_lambda_rho_use_source_type_scale(self) -> None:
        lam, rho = lambda_rho_for_event("EVENT_SENDTO", "file")

        self.assertAlmostEqual(lam, LAMBDA_ACTION["EVENT_SENDTO"] * SRC_TYPE_SCALE["file"])
        self.assertAlmostEqual(rho, RHO_ACTION["EVENT_SENDTO"] * SRC_TYPE_SCALE["file"])

    def test_default_update_gate_is_one(self) -> None:
        self.assertEqual(fixed_update_gate("none", residual_score=123.0), 1.0)


if __name__ == "__main__":
    unittest.main()
