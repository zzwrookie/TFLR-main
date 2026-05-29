from __future__ import annotations

import unittest

import numpy as np


class RawEmbeddingPcaDiagnosticsTest(unittest.TestCase):
    def test_pca_2d_returns_coordinates_and_explained_variance(self) -> None:
        from scripts.tflr_light.diagnose_raw_embedding_pca import pca_2d

        matrix = np.asarray(
            [
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
                [0.0, 0.0, 1.0],
                [1.0, 1.0, 0.0],
            ],
            dtype=np.float32,
        )

        coords, ratios = pca_2d(matrix)

        self.assertEqual(coords.shape, (4, 2))
        self.assertEqual(ratios.shape, (2,))
        self.assertGreater(float(ratios[0]), 0.0)
        self.assertLessEqual(float(np.sum(ratios)), 1.0)

    def test_embedding_sample_collector_caps_benign_and_keeps_attack_rows(self) -> None:
        from scripts.tflr_light.diagnose_raw_embedding_pca import EmbeddingSampleCollector

        collector = EmbeddingSampleCollector(max_benign=2, seed=0)
        for index in range(10):
            collector.observe(
                {
                    "event_index": index,
                    "label_group": "benign",
                    "embedding": np.asarray([float(index), 0.0], dtype=np.float32),
                },
            )
        collector.observe(
            {
                "event_index": 100,
                "label_group": "suspicious",
                "embedding": np.asarray([1.0, 1.0], dtype=np.float32),
            },
        )
        collector.observe(
            {
                "event_index": 101,
                "label_group": "malicious",
                "embedding": np.asarray([2.0, 2.0], dtype=np.float32),
            },
        )

        rows = collector.rows()
        groups = [row["label_group"] for row in rows]

        self.assertEqual(groups.count("benign"), 2)
        self.assertEqual(groups.count("suspicious"), 1)
        self.assertEqual(groups.count("malicious"), 1)


if __name__ == "__main__":
    unittest.main()
