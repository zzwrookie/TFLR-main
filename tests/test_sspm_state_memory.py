from __future__ import annotations

import unittest

import numpy as np

from tflr_light.sspm_online_state_merging import OnlineStateMergeConfig
from tflr_light.sspm_state_memory import ProbationaryLRUStateMemory
from tflr_light.sspm_state_models import build_state_model


class FakeIdentityStepModel:
    def step(self, state, message, q_t=1.0):
        return np.asarray(message, dtype=np.float32)


def make_ofsm_memory(mode: str = "online_fourier") -> ProbationaryLRUStateMemory:
    return ProbationaryLRUStateMemory(
        state_dim=64,
        active_max_nodes=100,
        probationary_max_nodes=100,
        probationary_min_count=1,
        state_merge_config=OnlineStateMergeConfig(mode=mode, state_dim=64),
    )


class SSPMStateMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state_model = build_state_model("ema_fixed", state_dim=4, target_dim=4, seed=1)
        self.z = np.ones((4,), dtype=np.float32)

    def test_process_enters_active_memory_immediately(self) -> None:
        memory = ProbationaryLRUStateMemory(
            state_dim=4,
            active_max_nodes=4,
            probationary_max_nodes=4,
            probationary_min_count=2,
        )

        state = memory.read_state(1, "process")
        memory.update_state(1, "process", self.z, self.state_model, q_t=1.0, protected=False)

        self.assertEqual(state.shape, (4,))
        self.assertIn(1, memory.node_to_slot)
        self.assertEqual(memory.active_count, 1)
        self.assertEqual(memory.probationary_count, 0)

    def test_file_promotes_after_second_update_and_score_before_update_reads_zero(self) -> None:
        memory = ProbationaryLRUStateMemory(
            state_dim=4,
            active_max_nodes=4,
            probationary_max_nodes=4,
            probationary_min_count=2,
        )

        before_first = memory.read_state(2, "file")
        memory.update_state(2, "file", self.z, self.state_model, q_t=1.0, protected=False)
        before_second = memory.read_state(2, "file")
        memory.update_state(2, "file", self.z, self.state_model, q_t=1.0, protected=False)

        np.testing.assert_array_equal(before_first, np.zeros((4,), dtype=np.float32))
        np.testing.assert_array_equal(before_second, np.zeros((4,), dtype=np.float32))
        self.assertIn(2, memory.node_to_slot)
        self.assertGreater(float(np.linalg.norm(memory.read_state(2, "file"))), 0.0)

    def test_active_lru_evicts_non_current_low_priority_nodes(self) -> None:
        memory = ProbationaryLRUStateMemory(
            state_dim=4,
            active_max_nodes=2,
            probationary_max_nodes=8,
            probationary_min_count=1,
        )

        memory.update_state(1, "process", self.z, self.state_model, q_t=1.0, protected=False)
        memory.update_state(2, "file", self.z, self.state_model, q_t=1.0, protected=False)
        memory.update_state(
            3,
            "netflow",
            self.z,
            self.state_model,
            q_t=1.0,
            protected=False,
            current_node_ids={3},
        )

        self.assertLessEqual(memory.active_count, 2)
        self.assertIn(3, memory.node_to_slot)
        self.assertGreater(memory.stats()["evicted_active_nodes_total"], 0)

    def test_stats_report_probationary_and_active_counts(self) -> None:
        memory = ProbationaryLRUStateMemory(
            state_dim=4,
            active_max_nodes=4,
            probationary_max_nodes=4,
            probationary_min_count=2,
        )
        memory.update_state(5, "file", self.z, self.state_model, q_t=1.0, protected=False)

        stats = memory.stats()

        self.assertEqual(stats["state_memory_policy"], "probationary_lru")
        self.assertEqual(stats["active_nodes"], 0)
        self.assertEqual(stats["probationary_nodes"], 1)

    def test_unseen_file_read_creates_lightweight_probationary_metadata(self) -> None:
        memory = ProbationaryLRUStateMemory(
            state_dim=4,
            active_max_nodes=4,
            probationary_max_nodes=4,
            probationary_min_count=2,
        )

        state = memory.read_state(9, "file")
        stats = memory.stats()

        np.testing.assert_array_equal(state, np.zeros((4,), dtype=np.float32))
        self.assertEqual(stats["active_nodes"], 0)
        self.assertEqual(stats["probationary_nodes"], 1)
        self.assertEqual(stats["probationary_event_count_total"], 0)

    def test_probationary_promotes_when_node_appears_as_information_source(self) -> None:
        memory = ProbationaryLRUStateMemory(
            state_dim=4,
            active_max_nodes=4,
            probationary_max_nodes=4,
            probationary_min_count=3,
        )

        memory.update_state(
            10,
            "netflow",
            self.z,
            self.state_model,
            q_t=1.0,
            protected=False,
            role="src",
        )

        self.assertIn(10, memory.node_to_slot)
        self.assertEqual(memory.stats()["promoted_nodes_total"], 1)

    def test_online_fourier_merges_same_type_singletons_and_reduces_slots(self) -> None:
        memory = make_ofsm_memory()
        state_model = FakeIdentityStepModel()
        message = np.ones((64,), dtype=np.float32)

        memory.update_state(1, "process", message, state_model, q_t=1.0, protected=False)
        memory.update_state(2, "process", message, state_model, q_t=1.0, protected=False)

        stats = memory.stats()
        self.assertEqual(stats["logical_node_count"], 2)
        self.assertEqual(stats["num_physical_states"], 1)
        self.assertEqual(stats["num_clusters"], 1)
        self.assertEqual(memory.active_count, 1)
        np.testing.assert_allclose(memory.read_state(1, "process"), memory.read_state(2, "process"))

    def test_same_type_restriction_blocks_cross_type_merge(self) -> None:
        memory = make_ofsm_memory()
        state_model = FakeIdentityStepModel()
        message = np.ones((64,), dtype=np.float32)

        memory.update_state(1, "process", message, state_model, q_t=1.0, protected=False)
        memory.update_state(2, "file", message, state_model, q_t=1.0, protected=False)

        stats = memory.stats()
        self.assertEqual(stats["num_clusters"], 0)
        self.assertEqual(stats["num_physical_states"], 2)

    def test_copy_on_write_peels_clustered_node_without_member_set_scan(self) -> None:
        memory = make_ofsm_memory()
        state_model = FakeIdentityStepModel()
        one = np.ones((64,), dtype=np.float32)
        two = np.concatenate(
            [np.ones((32,), dtype=np.float32), -np.ones((32,), dtype=np.float32)],
        )

        memory.update_state(1, "process", one, state_model, q_t=1.0, protected=False)
        memory.update_state(2, "process", one, state_model, q_t=1.0, protected=False)
        self.assertEqual(memory.stats()["num_clusters"], 1)

        memory.update_state(1, "process", two, state_model, q_t=1.0, protected=False)
        actions = memory.last_merge_actions

        self.assertTrue(any(action["action_type"] == "copy_on_write" for action in actions))
        self.assertGreaterEqual(memory.stats()["logical_node_count"], 2)
        self.assertIn(memory.stats()["num_physical_states"], {1, 2})

    def test_representative_unknown_cluster_does_not_raise(self) -> None:
        memory = make_ofsm_memory()
        state_model = FakeIdentityStepModel()
        one = np.ones((64,), dtype=np.float32)

        memory.update_state(1, "process", one, state_model, q_t=1.0, protected=False)
        memory.update_state(2, "process", one, state_model, q_t=1.0, protected=False)
        memory.update_state(1, "process", one, state_model, q_t=1.0, protected=False)

        stats = memory.stats()
        self.assertGreaterEqual(stats["logical_node_count"], 2)
        self.assertGreaterEqual(stats["num_physical_states"], 1)


if __name__ == "__main__":
    unittest.main()
