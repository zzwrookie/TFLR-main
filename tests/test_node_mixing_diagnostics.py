from __future__ import annotations

import math
import unittest


class NodeMixingDiagnosticsTest(unittest.TestCase):
    def test_entropy_bits_handles_empty_and_repeated_counts(self) -> None:
        from scripts.tflr_light.diagnose_node_mixing import entropy_bits

        self.assertEqual(entropy_bits({}), 0.0)
        self.assertEqual(entropy_bits({"read": 10}), 0.0)
        self.assertAlmostEqual(entropy_bits({"read": 1, "write": 1}), 1.0, places=6)
        self.assertAlmostEqual(
            entropy_bits({"a": 2, "b": 1}),
            -(2 / 3) * math.log2(2 / 3) - (1 / 3) * math.log2(1 / 3),
            places=6,
        )

    def test_info_node_role_tracks_reversed_information_flow(self) -> None:
        from scripts.tflr_light.diagnose_node_mixing import _role_for_info_node

        row = {"src_idx": 10, "dst_idx": 20}
        fields = {
            "src_role": "process|proc",
            "dst_role": "file|path",
            "info_src": 20,
            "info_dst": 10,
        }

        self.assertEqual(_role_for_info_node(row, fields, 20), "file|path")
        self.assertEqual(_role_for_info_node(row, fields, 10), "process|proc")


if __name__ == "__main__":
    unittest.main()
