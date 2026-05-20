import unittest
import importlib.util

import numpy as np

from tflr_light.residual_embedding import (
    HashSketchResidualEmbedder,
    ResidualEmbeddingConfig,
    build_residual_embedder,
)


class ResidualEmbeddingTests(unittest.TestCase):
    def test_hash_sketch_matches_shape_and_normalizes(self):
        cfg = ResidualEmbeddingConfig(method="hash_sketch", latent_dim=16, max_tokens=16)
        embedder = build_residual_embedder(cfg)
        embedder.fit([["process", "python", "send", "netflow"]])
        vector = embedder.encode(["process", "python", "send", "netflow"])
        self.assertEqual(vector.shape, (16,))
        self.assertAlmostEqual(float(np.linalg.norm(vector)), 1.0, places=5)

    def test_hash_sketch_reports_vocab_stats(self):
        cfg = ResidualEmbeddingConfig(method="hash_sketch", latent_dim=8, max_tokens=16)
        embedder = HashSketchResidualEmbedder(cfg)
        embedder.fit([["a", "b"], ["b", "c"]])
        stats = embedder.stats()
        self.assertEqual(stats["train_vocab_size"], 3)
        self.assertEqual(stats["method"], "hash_sketch")

    @unittest.skipUnless(importlib.util.find_spec("gensim"), "gensim is not installed")
    def test_doc2vec_trains_restores_and_encodes(self):
        from tflr_light.residual_embedding import residual_embedder_from_state_dict

        cfg = ResidualEmbeddingConfig(
            method="doc2vec",
            latent_dim=8,
            max_tokens=16,
            doc2vec_epochs=2,
            doc2vec_workers=1,
            doc2vec_infer_epochs=2,
        )
        embedder = build_residual_embedder(cfg)
        embedder.fit(
            [
                ["process", "bash", "event_read", "file"],
                ["process", "sshd", "event_sendmsg", "netflow"],
            ],
        )

        vector = embedder.encode(["process", "bash", "event_read", "file"])
        restored = residual_embedder_from_state_dict(embedder.state_dict())
        restored_vector = restored.encode(["process", "bash", "event_read", "file"])

        self.assertEqual(vector.shape, (8,))
        self.assertEqual(restored_vector.shape, (8,))
        self.assertGreater(float(np.linalg.norm(vector)), 0.0)
        self.assertEqual(embedder.stats()["method"], "doc2vec")


if __name__ == "__main__":
    unittest.main()
