from __future__ import annotations

import unittest

import numpy as np

from tflr_light.sspm_online_state_merging import (
    OnlineStateMergeConfig,
    OnlineStateMerger,
)


class OnlineStateMergerTest(unittest.TestCase):
    def test_fourier_signature_uses_fixed_low_bins(self) -> None:
        cfg = OnlineStateMergeConfig(mode="online_fourier", state_dim=64)
        merger = OnlineStateMerger(cfg)
        state = np.arange(64, dtype=np.float32)

        signature = merger.signature(state)

        self.assertEqual(merger.rfft_bins, 33)
        self.assertEqual(merger.low_bins, 17)
        self.assertEqual(signature.shape, (17,))
        self.assertAlmostEqual(float(np.linalg.norm(signature)), 1.0, places=5)

    def test_time_domain_signature_uses_raw_state_dim(self) -> None:
        cfg = OnlineStateMergeConfig(mode="online_time_domain", state_dim=64)
        merger = OnlineStateMerger(cfg)
        state = np.ones((64,), dtype=np.float32)

        signature = merger.signature(state)

        self.assertEqual(signature.shape, (64,))
        self.assertAlmostEqual(float(np.linalg.norm(signature)), 1.0, places=5)

    def test_random_mode_uses_seeded_rng(self) -> None:
        cfg = OnlineStateMergeConfig(mode="random", state_dim=64, random_seed=0)
        first = OnlineStateMerger(cfg).random_value()
        second = OnlineStateMerger(cfg).random_value()

        self.assertEqual(first, second)

    def test_register_singleton_and_cluster_stats(self) -> None:
        cfg = OnlineStateMergeConfig(mode="online_fourier", state_dim=64)
        merger = OnlineStateMerger(cfg)
        zero = np.zeros((64,), dtype=np.float32)

        merger.register_singleton(10, "process", slot=0, state=zero, event_idx=1)
        merger.register_singleton(11, "process", slot=1, state=zero, event_idx=1)
        cluster_id = merger.create_cluster_from_singletons(
            node_id=10,
            candidate_node_id=11,
            cluster_slot=0,
            centroid_state=zero,
            event_idx=2,
        )
        stats = merger.profile_stats()

        self.assertEqual(merger.cluster_id_for_node(10), cluster_id)
        self.assertEqual(merger.cluster_id_for_node(11), cluster_id)
        self.assertEqual(stats["logical_node_count"], 2)
        self.assertEqual(stats["num_clusters"], 1)
        self.assertEqual(stats["num_clustered_nodes"], 2)
        self.assertEqual(stats["num_singleton_states"], 0)
        self.assertEqual(stats["num_physical_states"], 1)
        self.assertEqual(stats["compression_ratio"], 2.0)

    def test_representative_unknown_when_representative_is_peeled(self) -> None:
        cfg = OnlineStateMergeConfig(mode="online_fourier", state_dim=64)
        merger = OnlineStateMerger(cfg)
        state = np.ones((64,), dtype=np.float32)

        merger.register_singleton(1, "file", slot=0, state=state, event_idx=1)
        merger.register_singleton(2, "file", slot=1, state=state, event_idx=1)
        cluster_id = merger.create_cluster_from_singletons(1, 2, 0, state, event_idx=2)
        cow = merger.peel_node_from_cluster(1, event_idx=3)

        self.assertEqual(cow.old_cluster_id, cluster_id)
        self.assertTrue(cow.copy_on_write)
        self.assertFalse(merger.cluster(cluster_id).representative_known)
        self.assertEqual(merger.cluster(cluster_id).member_count, 1)


if __name__ == "__main__":
    unittest.main()
