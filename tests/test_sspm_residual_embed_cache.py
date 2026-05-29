import tempfile
import unittest
from pathlib import Path

import numpy as np

from tflr_light.sspm_residual_embed_cache import (
    ResidualEmbeddingSqliteCache,
    residual_embedding_cache_fingerprint,
    residual_token_sequence_key,
)


class CountingEmbedder:
    def __init__(self, z_dim=4):
        self.z_dim = int(z_dim)
        self.calls = 0

    def encode(self, tokens):
        self.calls += 1
        vector = np.zeros((self.z_dim,), dtype=np.float32)
        for index, token in enumerate(tokens):
            vector[index % self.z_dim] += np.float32(len(str(token)))
        return vector


class ResidualEmbeddingSqliteCacheTests(unittest.TestCase):
    def _fingerprint(self, suffix=""):
        return residual_embedding_cache_fingerprint(
            embedder_path=f"/tmp/embedder{suffix}.pkl",
            embedder_dim=4,
            word2vec_window=3,
            z_dim=4,
            embedder_state_hash=f"state{suffix}",
        )

    def test_same_token_sequence_gets_same_key_and_second_lookup_is_cache_hit(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "cache.sqlite"
            cache = ResidualEmbeddingSqliteCache(path, self._fingerprint(), z_dim=4)
            embedder = CountingEmbedder()
            tokens = ["process", "python", "send"]

            first_key = residual_token_sequence_key(tokens)
            second_key = residual_token_sequence_key(tuple(tokens))
            first = cache.get_or_compute(tokens, embedder)
            second = cache.get_or_compute(list(tokens), embedder)

            self.assertEqual(first_key, second_key)
            np.testing.assert_array_equal(first, second)
            self.assertEqual(embedder.calls, 1)
            self.assertEqual(cache.stats()["entries"], 1)
            self.assertEqual(cache.stats()["hits"], 1)
            cache.close()

    def test_cache_hit_equals_direct_embedder_encode(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "cache.sqlite"
            cache = ResidualEmbeddingSqliteCache(path, self._fingerprint(), z_dim=4)
            embedder = CountingEmbedder()
            tokens = ["alpha", "beta", "gamma"]

            cache.get_or_compute(tokens, embedder)
            cached = cache.get_or_compute(tokens, embedder)
            direct = embedder.encode(tokens).astype(np.float32)

            np.testing.assert_array_equal(cached, direct)
            cache.close()

    def test_fingerprint_mismatch_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "cache.sqlite"
            cache = ResidualEmbeddingSqliteCache(path, self._fingerprint(), z_dim=4)
            cache.close()

            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                ResidualEmbeddingSqliteCache(path, self._fingerprint("2"), z_dim=4)

    def test_reopening_cache_reports_entries_without_eager_loading(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "cache.sqlite"
            cache = ResidualEmbeddingSqliteCache(path, self._fingerprint(), z_dim=4)
            cache.get_or_compute(["one", "two"], CountingEmbedder())
            cache.close()

            reopened = ResidualEmbeddingSqliteCache(path, self._fingerprint(), z_dim=4)
            stats = reopened.stats()

            self.assertEqual(stats["entries"], 1)
            self.assertEqual(stats["eager_loaded_entries"], 0)
            reopened.close()


if __name__ == "__main__":
    unittest.main()
