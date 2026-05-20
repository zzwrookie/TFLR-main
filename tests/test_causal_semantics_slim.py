from __future__ import annotations

import math
import csv
import json
import argparse
import os
import re
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path

import numpy as np

from scripts.tflr_light.causal_semantics_slim import (
    CACHE_SCHEMA_VERSION,
    METHOD_VERSION,
    NLL_FIELD_NAMES,
    SlimConfig,
    SlimSemanticNLL,
    action_family,
    build_cache_payload,
    cache_path,
    enrich_row_with_netflow,
    empirical_tail_score,
    event_threshold_from_budget,
    _ground_truth_indices_from_rows,
    _attach_event_labels,
    _event_metrics,
    _validation_event_scores_from_raw,
    derive_event_calibration,
    leakage_contract,
    model_fingerprint_payload,
    normalize_piece,
    parse_args,
    read_cache,
    row_fields,
    run_synthetic_smoke,
    role_head,
    split_summary_tokens,
    stable_json_hash,
    residual_text,
    validate_cache_payload,
    write_cache,
)
from tflr_light.lowrank_slim import SSPMLowRankConfig, SSPMLowRankModel
from tflr_light.process_semantics import ProcessSemanticConfig


def _clad_db_password_secret_violations(content: str) -> list[str]:
    """Return active runner lines that assign or default CLAD_DB_PASSWORD."""
    assignment_pattern = re.compile(r"^\s*(?:export\s+)?CLAD_DB_PASSWORD\s*=")
    violations = []
    for line_number, line in enumerate(content.splitlines(), start=1):
        if "CLAD_DB_PASSWORD:-" in line or assignment_pattern.search(line):
            violations.append(f"line {line_number}: {line}")
    return violations


def _real_db_password_pattern_violations(content: str) -> list[str]:
    """Return lines that expose a real CLAD_DB_PASSWORD example/default."""
    violations = []
    for line_number, line in enumerate(content.splitlines(), start=1):
        if "CLAD_DB_PASSWORD" in line and "123456" in line:
            violations.append(f"line {line_number}: {line}")
    return violations


class CausalSemanticsSlimHelpersTest(unittest.TestCase):
    def _run_runner_with_stub(
        self,
        runner: str,
        env_overrides: dict[str, str],
    ) -> list[str]:
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            capture_path = tmp_path / "argv.txt"
            stub_path = tmp_path / "python_stub.sh"
            stub_path.write_text(
                "\n".join(
                    [
                        "#!/usr/bin/env bash",
                        "set -euo pipefail",
                        ": \"${RUNNER_ARG_CAPTURE:?}\"",
                        "printf '%s\\n' \"$@\" > \"${RUNNER_ARG_CAPTURE}\"",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            stub_path.chmod(0o755)

            env = os.environ.copy()
            env.update(
                {
                    "PYTHON_BIN": str(stub_path),
                    "RUNNER_ARG_CAPTURE": str(capture_path),
                    "CLAD_DB_PASSWORD": "unit-test-password",
                    "DATASETS": "CLEARSCOPE_E3",
                    "RESULT_ROOT": str(tmp_path / "results"),
                    "LOG_DIR": str(tmp_path / "logs"),
                    "OUT_SUFFIX": "UNIT",
                    "STOP_ON_FAIL": "1",
                }
            )
            env.update(env_overrides)

            subprocess.run(
                ["bash", str(repo_root / runner)],
                cwd=repo_root,
                env=env,
                check=True,
                text=True,
                capture_output=True,
            )

            return capture_path.read_text(encoding="utf-8").splitlines()

    def _run_serial_runner_process_with_stub(
        self,
        runner: str,
        env_overrides: dict[str, str],
        log_path_dirs: tuple[str, ...] = (),
        stub_exit_code: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            result_root = tmp_path / "results"
            log_dir = tmp_path / "logs"
            capture_path = tmp_path / "argv.txt"
            stub_path = tmp_path / "python_stub.sh"
            stub_path.write_text(
                "\n".join(
                    [
                        "#!/usr/bin/env bash",
                        "set -euo pipefail",
                        ": \"${RUNNER_ARG_CAPTURE:?}\"",
                        "{",
                        "    printf '__CALL__\\n'",
                        "    printf '%s\\n' \"$@\"",
                        "} >> \"${RUNNER_ARG_CAPTURE}\"",
                        "exit \"${RUNNER_STUB_EXIT_CODE:-0}\"",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            stub_path.chmod(0o755)
            for out_tag in log_path_dirs:
                (log_dir / f"{out_tag}.log").mkdir(parents=True, exist_ok=True)

            env = os.environ.copy()
            env.update(
                {
                    "PYTHON_BIN": str(stub_path),
                    "RUNNER_ARG_CAPTURE": str(capture_path),
                    "RUNNER_STUB_EXIT_CODE": str(stub_exit_code),
                    "CLAD_DB_PASSWORD": "unit-test-password",
                    "DATASETS": "CLEARSCOPE_E3 CADETS_E3",
                    "RESULT_ROOT": str(result_root),
                    "LOG_DIR": str(log_dir),
                    "OUT_SUFFIX": "UNIT",
                    "STOP_ON_FAIL": "0",
                }
            )
            env.update(env_overrides)

            return subprocess.run(
                ["bash", str(repo_root / runner)],
                cwd=repo_root,
                env=env,
                text=True,
                capture_output=True,
            )

    def _run_ablation_runner_with_stub(
        self,
        env_overrides: dict[str, str],
        existing_tags: tuple[str, ...] = (),
        existing_eval_contents: dict[str, str] | None = None,
    ) -> list[list[str]]:
        process, calls = self._run_ablation_runner_process_with_stub(
            env_overrides,
            existing_tags=existing_tags,
            existing_eval_contents=existing_eval_contents,
        )
        if process.returncode != 0:
            raise subprocess.CalledProcessError(
                process.returncode,
                process.args,
                output=process.stdout,
                stderr=process.stderr,
            )
        return calls

    def _run_ablation_runner_process_with_stub(
        self,
        env_overrides: dict[str, str],
        existing_tags: tuple[str, ...] = (),
        existing_eval_contents: dict[str, str] | None = None,
        log_path_dirs: tuple[str, ...] = (),
        stub_exit_code: int = 0,
    ) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            result_root = tmp_path / "results"
            log_dir = tmp_path / "logs"
            capture_path = tmp_path / "argv.txt"
            stub_path = tmp_path / "python_stub.sh"
            stub_path.write_text(
                "\n".join(
                    [
                        "#!/usr/bin/env bash",
                        "set -euo pipefail",
                        ": \"${RUNNER_ARG_CAPTURE:?}\"",
                        "{",
                        "    printf '__CALL__\\n'",
                        "    printf '%s\\n' \"$@\"",
                        "} >> \"${RUNNER_ARG_CAPTURE}\"",
                        "exit \"${RUNNER_STUB_EXIT_CODE:-0}\"",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            stub_path.chmod(0o755)

            eval_contents = existing_eval_contents or {}
            for out_tag in (*existing_tags, *eval_contents):
                result_dir = result_root / out_tag
                result_dir.mkdir(parents=True, exist_ok=True)
                (result_dir / "eval_causal_semantics_slim.json").write_text(
                    eval_contents.get(out_tag, "{}\n"),
                    encoding="utf-8",
                )
            for out_tag in log_path_dirs:
                (log_dir / f"{out_tag}.log").mkdir(parents=True, exist_ok=True)

            env = os.environ.copy()
            env.update(
                {
                    "PYTHON_BIN": str(stub_path),
                    "RUNNER_ARG_CAPTURE": str(capture_path),
                    "RUNNER_STUB_EXIT_CODE": str(stub_exit_code),
                    "CLAD_DB_PASSWORD": "unit-test-password",
                    "RESULT_ROOT": str(result_root),
                    "LOG_DIR": str(log_dir),
                    "STOP_ON_FAIL": "1",
                }
            )
            env.update(env_overrides)

            process = subprocess.run(
                [
                    "bash",
                    str(
                        repo_root
                        / "scripts/run/run_causal_semantics_slim_ablation_e3_1p2m.sh"
                    ),
                ],
                cwd=repo_root,
                env=env,
                text=True,
                capture_output=True,
            )

            calls: list[list[str]] = []
            current: list[str] = []
            if capture_path.exists():
                for line in capture_path.read_text(encoding="utf-8").splitlines():
                    if line == "__CALL__":
                        if current:
                            calls.append(current)
                        current = []
                    else:
                        current.append(line)
            if current:
                calls.append(current)
            return process, calls

    def assertRunnerArg(self, args: list[str], flag: str, value: str) -> None:
        """Assert that a shell runner forwarded one CLI flag value pair."""
        self.assertIn(flag, args)
        self.assertEqual(args[args.index(flag) + 1], value)

    def mainRunnerCalls(self, calls: list[list[str]]) -> list[list[str]]:
        """Return stubbed invocations that launched causal_semantics_slim.py."""
        return [
            args
            for args in calls
            if args and args[0].endswith("scripts/tflr_light/causal_semantics_slim.py")
        ]

    def test_active_runner_scripts_do_not_hardcode_db_password(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        runner_paths = sorted((repo_root / "scripts" / "run").glob("*.sh"))

        self.assertTrue(runner_paths)
        for runner_path in runner_paths:
            content = runner_path.read_text(encoding="utf-8")
            with self.subTest(runner=runner_path.name):
                violations = _clad_db_password_secret_violations(content)
                self.assertEqual(violations, [])

    def test_active_deploy_paths_do_not_document_real_db_password(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        paths = [
            repo_root / "config/config.py",
            repo_root / "readme.md",
            repo_root / "docs/settings/environment-settings.md",
            repo_root / "docs/CAUSAL_SEMANTICS_SLIM_VALIDATION_PLAN.md",
            repo_root / "docs/CAUSAL_SEMANTICS_SLIM_PERFORMANCE_NOTES.md",
            repo_root / "docs/EXPERIMENT_LOG.md",
            repo_root
            / "docs/superpowers/plans/2026-05-16-causal-semantics-slim-sspm.md",
        ]
        paths.extend(sorted((repo_root / "scripts" / "run").glob("*.sh")))

        violations = {}
        for path in paths:
            content = path.read_text(encoding="utf-8")
            matches = _real_db_password_pattern_violations(content)
            if matches:
                violations[str(path.relative_to(repo_root))] = matches

        self.assertEqual(violations, {})

    def test_clad_db_password_secret_matcher_rejects_defaults_and_assignments(self) -> None:
        content = "\n".join(
            [
                ': "${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD in the environment.}"',
                "export CLAD_DB_PASSWORD",
                'export OTHER_VAR="${OTHER_VAR:-ok}"',
                'export CLAD_DB_PASSWORD="${CLAD_DB_PASSWORD:-secret}"',
                'CLAD_DB_PASSWORD="secret"',
                'export CLAD_DB_PASSWORD="secret"',
            ]
        )

        violations = _clad_db_password_secret_violations(content)

        self.assertEqual(
            violations,
            [
                'line 4: export CLAD_DB_PASSWORD="${CLAD_DB_PASSWORD:-secret}"',
                'line 5: CLAD_DB_PASSWORD="secret"',
                'line 6: export CLAD_DB_PASSWORD="secret"',
            ],
        )

    def test_constants_are_expected_slim_versions(self) -> None:
        self.assertEqual(CACHE_SCHEMA_VERSION, "causal_semantics_slim_cache_v1")
        self.assertEqual(
            METHOD_VERSION,
            "causal_semantics_slim_sspm_v5_cadets_natural_surface_residual",
        )
        self.assertEqual(
            NLL_FIELD_NAMES,
            ("action_given_src", "dst_given_src_action", "relation_given_roles"),
        )

    def test_module_import_is_side_effect_free_for_db_pipeline(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as module

        self.assertTrue(hasattr(module, "SlimSemanticNLL"))
        self.assertFalse(hasattr(module, "DB_CONNECTION"))

    def test_stable_json_hash_is_order_independent(self) -> None:
        left = stable_json_hash({"b": 2, "a": [1, "x"]})
        right = stable_json_hash({"a": [1, "x"], "b": 2})

        self.assertEqual(left, right)

    def test_normalize_action_and_summary_helpers(self) -> None:
        self.assertEqual(normalize_piece("  /Tmp/A Log  "), "/tmp/a_log")
        self.assertEqual(action_family("EVENT_RECVMSG"), "recv")
        self.assertEqual(
            split_summary_tokens("EXE_nginx DIR_sbin --flag", 2),
            ("exe_nginx", "dir_sbin"),
        )

    def test_raw_action_token_preserves_send_variants(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        self.assertEqual(slim.raw_action_token("EVENT_CONNECT"), "event_connect")
        self.assertEqual(slim.raw_action_token("EVENT_SENDMSG"), "event_sendmsg")
        self.assertEqual(slim.raw_action_token("EVENT_SENDTO"), "event_sendto")
        self.assertNotEqual(
            slim.raw_action_id("EVENT_CONNECT"),
            slim.raw_action_id("EVENT_SENDMSG"),
        )

    def test_slim_config_defaults_to_no_action_context(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import SlimConfig

        self.assertEqual(SlimConfig().sspm_context_mode, "no_action")
        self.assertEqual(SlimConfig().sspm_global_context_mode, "with_global")
        self.assertEqual(SlimConfig().state_memory_mode, "unbounded")

    def test_role_head_uses_kind_tokens_for_non_netflow(self) -> None:
        self.assertEqual(
            role_head("process", "EXE_nginx DIR_sbin", 2),
            "process|exe_nginx|dir_sbin",
        )
        self.assertEqual(
            role_head("netflow", "", 2, dst_addr="128.55.12.167", dst_port="80"),
            "netflow|ip_internal_env|port_system",
        )

    def test_empirical_tail_score_uses_ge_count_plus_one(self) -> None:
        score = empirical_tail_score(2.0, [1.0, 2.0, 3.0])

        self.assertAlmostEqual(score, -math.log(3.0 / 4.0), places=12)

    def test_empirical_tail_score_rejects_empty_validation_scores(self) -> None:
        with self.assertRaisesRegex(ValueError, "validation scores must not be empty"):
            empirical_tail_score(1.0, [])

    def test_cache_sorted_scores_returns_float32_array(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _compact_sorted_scores

        values = _compact_sorted_scores([0.3, 0.1, 0.2])

        self.assertEqual(values.dtype, np.float32)
        np.testing.assert_allclose(values, np.asarray([0.1, 0.2, 0.3], dtype=np.float32))

    def test_event_score_modes_preserve_expected_formulas(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _event_score_from_tails

        self.assertEqual(_event_score_from_tails(2.0, 4.0, "sem_only"), 2.0)
        self.assertEqual(_event_score_from_tails(2.0, 4.0, "res_only"), 4.0)
        self.assertEqual(_event_score_from_tails(2.0, 4.0, "sem_res"), 3.0)

    def test_validation_event_scores_respect_event_score_mode(self) -> None:
        semantic_scores = [1.0, 2.0, 3.0]
        residual_scores = [10.0, 10.0, 10.0]
        semantic_sorted = sorted(semantic_scores)
        residual_sorted = sorted(residual_scores)
        expected_semantic = sorted(
            empirical_tail_score(score, semantic_sorted) for score in semantic_scores
        )
        expected_residual = sorted(
            empirical_tail_score(score, residual_sorted) for score in residual_scores
        )
        expected_combined = sorted(
            0.5 * empirical_tail_score(semantic_scores[index], semantic_sorted)
            + 0.5 * empirical_tail_score(residual_scores[index], residual_sorted)
            for index in range(len(semantic_scores))
        )

        semantic_only = _validation_event_scores_from_raw(
            semantic_scores,
            residual_scores,
            "sem_only",
        )
        residual_only = _validation_event_scores_from_raw(
            semantic_scores,
            residual_scores,
            "res_only",
        )
        combined = _validation_event_scores_from_raw(
            semantic_scores,
            residual_scores,
            "sem_res",
        )

        self.assertEqual(semantic_only, expected_semantic)
        self.assertEqual(residual_only, expected_residual)
        self.assertEqual(combined, expected_combined)
        self.assertNotEqual(semantic_only, residual_only)

    def test_validation_event_scores_do_not_recheck_sorted_scores_per_event(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        def fail_if_called(_sorted_scores) -> list[float]:
            raise AssertionError("_checked_sorted_scores should not run in this hot path")

        original = slim_module._checked_sorted_scores
        slim_module._checked_sorted_scores = fail_if_called
        try:
            event_scores = _validation_event_scores_from_raw(
                [1.0, 2.0, 3.0],
                [10.0, 10.0, 10.0],
                "sem_res",
            )
        finally:
            slim_module._checked_sorted_scores = original

        self.assertEqual(len(event_scores), 3)

    def test_runtime_calibration_derives_modes_from_paired_raw_scores(self) -> None:
        semantic_raw = np.asarray([1.0, 2.0, 3.0], dtype=np.float32)
        residual_raw = np.asarray([30.0, 10.0, 20.0], dtype=np.float32)

        sem = derive_event_calibration(
            semantic_raw,
            residual_raw,
            event_score_mode="sem_only",
            expected_budget=1,
            horizon_events=3,
        )
        res = derive_event_calibration(
            semantic_raw,
            residual_raw,
            event_score_mode="res_only",
            expected_budget=1,
            horizon_events=3,
        )
        both = derive_event_calibration(
            semantic_raw,
            residual_raw,
            event_score_mode="sem_res",
            expected_budget=1,
            horizon_events=3,
        )

        self.assertNotEqual(sem.event_scores.tolist(), res.event_scores.tolist())
        self.assertEqual(len(both.event_scores), 3)
        self.assertAlmostEqual(
            both.event_scores[0],
            0.5 * sem.event_scores[0] + 0.5 * res.event_scores[0],
            places=7,
        )
        self.assertEqual(both.event_sorted.dtype, np.float32)
        self.assertEqual(both.summary["count"], 3)
        self.assertEqual(both.summary["threshold"], both.threshold)

    def test_runtime_calibration_supports_threshold_strategy_ablation(self) -> None:
        semantic_raw = np.asarray([1.0, 2.0, 3.0, 4.0], dtype=np.float32)
        residual_raw = np.asarray([4.0, 3.0, 2.0, 1.0], dtype=np.float32)

        budget = derive_event_calibration(
            semantic_raw,
            residual_raw,
            event_score_mode="sem_res",
            expected_budget=1,
            horizon_events=4,
            threshold_mode="budget",
        )
        quantile = derive_event_calibration(
            semantic_raw,
            residual_raw,
            event_score_mode="sem_res",
            expected_budget=1,
            horizon_events=4,
            threshold_mode="quantile",
            fixed_quantile=0.5,
        )
        max_mode = derive_event_calibration(
            semantic_raw,
            residual_raw,
            event_score_mode="sem_res",
            expected_budget=1,
            horizon_events=4,
            threshold_mode="max",
        )

        self.assertEqual(budget.summary["threshold_mode"], "budget")
        self.assertEqual(quantile.summary["threshold_mode"], "quantile")
        self.assertEqual(max_mode.summary["threshold_mode"], "max")
        self.assertLessEqual(quantile.threshold, max_mode.threshold)

    def test_runtime_calibration_reuses_cached_sorted_raw_scores(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        def fail_if_called(*_args, **_kwargs) -> list[float]:
            raise AssertionError("legacy validation event derivation should not run")

        original = slim_module._validation_event_scores_from_raw
        slim_module._validation_event_scores_from_raw = fail_if_called
        try:
            semantic_raw = np.asarray([2.0, 1.0, 3.0], dtype=np.float32)
            residual_raw = np.asarray([10.0, 30.0, 20.0], dtype=np.float32)

            calibration = derive_event_calibration(
                semantic_raw,
                residual_raw,
                event_score_mode="sem_res",
                expected_budget=1,
                horizon_events=3,
                semantic_sorted=np.asarray([1.0, 2.0, 3.0], dtype=np.float32),
                residual_sorted=np.asarray([10.0, 20.0, 30.0], dtype=np.float32),
            )
        finally:
            slim_module._validation_event_scores_from_raw = original

        self.assertEqual(len(calibration.event_scores), 3)

    def test_node_pool_score_modes_preserve_default_base_conf(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _node_pool_score

        state = {
            "candidate_mass": 10.0,
            "confirmed_mass": 4.0,
            "candidate_event_count": 8,
            "chains": {(1, 2), (2, 3)},
        }

        self.assertEqual(_node_pool_score(state, "base", 0.5), 10.0)
        self.assertEqual(_node_pool_score(state, "base_conf", 0.5), 12.0)
        self.assertGreater(_node_pool_score(state, "base_conf_repeat", 0.5), 12.0)
        self.assertGreater(_node_pool_score(state, "base_conf_chain", 0.5), 12.0)

    def test_node_pool_score_modes_include_historical_stage_ablation_terms(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _node_pool_score

        state = {
            "candidate_mass": 10.0,
            "confirmed_mass": 4.0,
            "candidate_event_count": 8,
            "residual_mass": 6.0,
            "chains": {(1, 2), (2, 3), (3, 4)},
            "action_peer_pairs": {("event_read", "file"), ("event_sendmsg", "netflow")},
        }

        base_conf = _node_pool_score(state, "base_conf", 0.5)
        self.assertGreater(_node_pool_score(state, "base_conf_residual", 0.5), base_conf)
        self.assertGreater(_node_pool_score(state, "base_conf_repeat_chain", 0.5), base_conf)
        self.assertGreater(
            _node_pool_score(state, "base_conf_residual_repeat_chain", 0.5),
            _node_pool_score(state, "base_conf_repeat_chain", 0.5),
        )
        self.assertEqual(_node_pool_score(state, "pool_base", 0.5), 10.0)
        self.assertGreater(_node_pool_score(state, "pool_base_adaptive", 0.5), 10.0)
        self.assertGreater(_node_pool_score(state, "pool_base_assoc", 0.5), 10.0)
        self.assertGreater(_node_pool_score(state, "pool_base_chain", 0.5), 10.0)
        self.assertGreater(
            _node_pool_score(state, "pool_base_adaptive_assoc_chain", 0.5),
            _node_pool_score(state, "pool_base_chain", 0.5),
        )

    def test_node_pool_topk_metrics_count_tp_fp(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _node_pool_topk_metrics

        rows = [
            {"node_id": "10", "node_score": "9.0"},
            {"node_id": "20", "node_score": "8.0"},
            {"node_id": "30", "node_score": "7.0"},
        ]
        labels = {10: "malicious", 30: "malicious"}

        metrics = _node_pool_topk_metrics(rows, labels, [1, 2, 3])

        self.assertEqual(metrics["top1"]["alert_count_at_k"], 1)
        self.assertEqual(metrics["top1"]["tp"], 1)
        self.assertEqual(metrics["top2"]["fp"], 1)
        self.assertEqual(metrics["top3"]["tp"], 2)
        self.assertEqual(metrics["top3"]["precision"], 2.0 / 3.0)
        self.assertEqual(metrics["top3"]["ratio"], 2.0 / 3.0)

    def test_budget_threshold_uses_validation_empirical_quantile(self) -> None:
        scores = [1.0, 2.0, 3.0, 4.0]

        threshold = event_threshold_from_budget(scores, expected_budget=1, horizon_events=4)

        self.assertEqual(threshold, 4.0)

    def test_slim_semantic_nll_field_keys_are_only_slim_conditionals(self) -> None:
        field_keys = SlimSemanticNLL.field_keys()

        self.assertEqual(field_keys, NLL_FIELD_NAMES)
        excluded = {
            "src_given_dst_action",
            "object_given_action",
            "dt_given_src",
            "edge_count",
            "trace",
            "burst",
            "episode",
            "rarity",
            "label",
        }
        self.assertTrue(excluded.isdisjoint(field_keys))

    def test_cache_safety_rejects_test_scores(self) -> None:
        with self.assertRaisesRegex(ValueError, "test_scores"):
            validate_cache_payload({"contains_test_scores": True})

    def test_cache_safety_rejects_all_forbidden_keys_even_when_false(self) -> None:
        forbidden_keys = [
            "test_scores",
            "test_labels",
            "test_rankings",
            "ground_truth",
            "labels",
            "rankings",
        ]

        for key in forbidden_keys:
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, key):
                    validate_cache_payload({key: []})

    def test_cache_safety_allows_false_contract_flags_and_rejects_true_flags(self) -> None:
        validate_cache_payload(
            {
                "leakage_contract": {
                    "contains_train_artifacts": True,
                    "contains_validation_unlabeled_calibration": True,
                    "contains_test_scores": False,
                    "contains_test_labels": False,
                    "contains_test_rankings": False,
                    "ground_truth_used": False,
                },
            },
        )
        forbidden_keys = [
            "contains_test_scores",
            "contains_test_labels",
            "contains_test_rankings",
            "ground_truth_used",
        ]

        for key in forbidden_keys:
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, key):
                    validate_cache_payload({key: True})

    def test_budget_test_and_output_options_do_not_change_base_cache_fingerprint(self) -> None:
        base = SlimConfig(dataset="CLEARSCOPE_E3")
        changed = SlimConfig(
            dataset="CLEARSCOPE_E3",
            out_tag="OTHER",
            result_root="/tmp/other",
            max_test_events=99,
            expected_event_alert_budget=3.0,
            expected_alert_horizon_events=500,
            confirmed_weight=0.25,
            synthetic_smoke=True,
            print_summary=True,
        )

        self.assertEqual(model_fingerprint_payload(base), model_fingerprint_payload(changed))

    def test_event_and_node_modes_do_not_change_base_cache_fingerprint(self) -> None:
        base = SlimConfig(dataset="CLEARSCOPE_E3", event_score_mode="sem_res")
        sem_only = SlimConfig(dataset="CLEARSCOPE_E3", event_score_mode="sem_only")
        res_only = SlimConfig(dataset="CLEARSCOPE_E3", event_score_mode="res_only")
        node_mode = SlimConfig(dataset="CLEARSCOPE_E3", node_pool_score_mode="base")

        self.assertEqual(model_fingerprint_payload(base), model_fingerprint_payload(sem_only))
        self.assertEqual(model_fingerprint_payload(base), model_fingerprint_payload(res_only))
        self.assertEqual(model_fingerprint_payload(base), model_fingerprint_payload(node_mode))

    def test_audit_options_do_not_change_base_cache_fingerprint(self) -> None:
        base = SlimConfig(dataset="CLEARSCOPE_E3", process_semantic_audit=False)
        changed = SlimConfig(dataset="CLEARSCOPE_E3", process_semantic_audit=True)

        self.assertEqual(model_fingerprint_payload(base), model_fingerprint_payload(changed))

    def test_train_validation_and_model_options_change_fingerprint(self) -> None:
        base = model_fingerprint_payload(SlimConfig(dataset="CLEARSCOPE_E3"))
        variants = [
            SlimConfig(dataset="THEIA_E3"),
            SlimConfig(max_train_events=1),
            SlimConfig(max_ref_events=1),
            SlimConfig(max_tokens_per_node=1),
            SlimConfig(latent_dim=16),
            SlimConfig(rank=4),
            SlimConfig(sspm_batch_size=2),
            SlimConfig(sspm_learning_rate=0.01),
            SlimConfig(sspm_l2=0.0),
            SlimConfig(sspm_epochs=2),
        ]

        for variant in variants:
            with self.subTest(variant=variant):
                self.assertNotEqual(base, model_fingerprint_payload(variant))

    def test_sspm_train_epochs_alias_changes_fingerprint(self) -> None:
        base = model_fingerprint_payload({"dataset": "CLEARSCOPE_E3"})
        changed = model_fingerprint_payload(
            {
                "dataset": "CLEARSCOPE_E3",
                "sspm_train_epochs": 2,
            },
        )

        self.assertNotEqual(base, changed)
        self.assertEqual(changed["sspm_epochs"], 2)

    def test_process_semantic_effective_config_changes_fingerprint(self) -> None:
        cfg_a = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
            path_parent_depth=1,
        )
        cfg_b = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
            path_parent_depth=2,
        )
        run_cfg = SlimConfig(dataset="THEIA_E3")

        self.assertNotEqual(
            model_fingerprint_payload(run_cfg, process_semantic_config=cfg_a),
            model_fingerprint_payload(run_cfg, process_semantic_config=cfg_b),
        )

    def test_model_fingerprint_accepts_argparse_namespace_and_has_expected_keys(self) -> None:
        namespace = argparse.Namespace(**SlimConfig().__dict__)

        payload = model_fingerprint_payload(namespace)

        self.assertEqual(
            set(payload),
            {
                "cache_schema_version",
                "cache_scope",
                "method_version",
                "dataset",
                "max_train_events",
                "max_ref_events",
                "max_tokens_per_node",
                "nll_fields",
                "network_semantic_rules_version",
                "latent_dim",
                "latent_dim_policy",
                "rank",
                "tau",
                "loss",
                "clearscope_semantic_rules_version",
                "theia_semantic_rules_version",
                "cadets_semantic_rules_version",
                "sspm_batch_size",
                "sspm_learning_rate",
                "sspm_l2",
                "sspm_epochs",
                "sspm_early_stop_min_delta",
                "sspm_early_stop_patience",
                "sspm_context_mode",
                "sspm_global_context_mode",
                "state_memory_mode",
                "max_exact_states",
                "min_inactive_events",
                "prototype_count",
                "prototype_update_alpha",
                "action_count",
                "semantic_embedding_method",
                "theia_netflow_policy",
                "word2vec_window",
                "word2vec_min_count",
                "word2vec_sg",
                "word2vec_negative",
                "word2vec_epochs",
                "word2vec_workers",
                "word2vec_seed",
                "word2vec_oov_policy",
                "doc2vec_window",
                "doc2vec_min_count",
                "doc2vec_dm",
                "doc2vec_negative",
                "doc2vec_epochs",
                "doc2vec_workers",
                "doc2vec_seed",
                "doc2vec_infer_epochs",
                "doc2vec_infer_alpha",
                "process_semantics",
                "tail_normalization",
                "split_source",
                "slim_split_override",
                "year_month",
                "train_days",
                "validation_days",
                "test_days",
            },
        )

    def test_auto_latent_dim_policy(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _latent_dim_from_vocab_size

        self.assertEqual(_latent_dim_from_vocab_size(20), 32)
        self.assertEqual(_latent_dim_from_vocab_size(129), 64)
        self.assertEqual(_latent_dim_from_vocab_size(513), 128)
        self.assertEqual(_latent_dim_from_vocab_size(2049), 256)

    def test_adaptive_rate_controller_raises_threshold_when_alert_rate_too_high(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import AdaptiveRateThresholdController

        controller = AdaptiveRateThresholdController(
            initial_threshold=10.0,
            target_rate=0.001,
            upper_tolerance=1.5,
            lower_tolerance=0.5,
            increase_factor=1.05,
            decrease_factor=0.95,
        )
        for _ in range(1000):
            controller.observe(alerted=True)

        self.assertGreater(controller.threshold, 10.0)

    def test_slim_split_override_applies_only_configured_datasets(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _slim_split_override_days

        clearscope = _slim_split_override_days("CLEARSCOPE_E3")
        cadets = _slim_split_override_days("CADETS_E3")
        theia = _slim_split_override_days("THEIA_E3")

        self.assertEqual(clearscope["train"], [2, 3, 4, 5, 7, 8, 9])
        self.assertEqual(clearscope["val"], [10])
        self.assertEqual(clearscope["test"], [11, 12])
        self.assertEqual(cadets["train"], [2, 3, 4, 5, 7, 8, 9])
        self.assertEqual(cadets["val"], [10])
        self.assertEqual(cadets["test"], [6, 11, 12, 13])
        self.assertIsNone(theia)

    def test_slim_split_metadata_uses_override_for_clearscope_and_cadets(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _resolve_slim_split_metadata

        clearscope = _resolve_slim_split_metadata(
            "CLEARSCOPE_E3",
            "2018-04",
            [3, 4, 5, 7, 8, 9, 10],
            [2],
            [11, 12],
            True,
        )
        cadets = _resolve_slim_split_metadata(
            "CADETS_E3",
            "2018-04",
            [2, 3, 4, 7, 8, 9],
            [5, 10],
            [6, 11, 12, 13],
            True,
        )

        self.assertEqual(clearscope["split_source"], "slim_split_override")
        self.assertTrue(clearscope["slim_split_override"])
        self.assertTrue(clearscope["slim_split_override_applied"])
        self.assertEqual(clearscope["year_month"], "2018-04")
        self.assertEqual(clearscope["train_days"], [2, 3, 4, 5, 7, 8, 9])
        self.assertEqual(clearscope["validation_days"], [10])
        self.assertEqual(clearscope["test_days"], [11, 12])
        self.assertEqual(cadets["train_days"], [2, 3, 4, 5, 7, 8, 9])
        self.assertEqual(cadets["validation_days"], [10])
        self.assertEqual(cadets["test_days"], [6, 11, 12, 13])

    def test_non_override_uses_config_split_metadata(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        class Dataset:
            year_month = "2018-04"
            train_splits = ["day_3", "day_4"]
            val_splits = ["day_5"]
            test_splits = ["day_6"]

        class Config:
            dataset = Dataset()

        calls = []
        original_get_dataset_splits = slim_module.get_dataset_splits

        def counting_get_dataset_splits(cfg, split_name):
            calls.append(split_name)
            return getattr(cfg.dataset, f"{split_name}_splits")

        slim_module.get_dataset_splits = counting_get_dataset_splits
        try:
            metadata = slim_module._resolve_db_split_metadata(
                SlimConfig(dataset="CLEARSCOPE_E3", slim_split_override=False),
                Config(),
            )
        finally:
            slim_module.get_dataset_splits = original_get_dataset_splits

        self.assertEqual(calls, ["train", "val", "test"])
        self.assertEqual(metadata["split_source"], "config")
        self.assertFalse(metadata["slim_split_override"])
        self.assertFalse(metadata["slim_split_override_applied"])
        self.assertEqual(metadata["year_month"], "2018-04")
        self.assertEqual(metadata["train_days"], [3, 4])
        self.assertEqual(metadata["validation_days"], [5])
        self.assertEqual(metadata["test_days"], [6])

    def test_theia_split_override_keeps_config_split_with_reason(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _resolve_slim_split_metadata

        metadata = _resolve_slim_split_metadata(
            "THEIA_E3",
            "2018-04",
            [2, 3, 4, 5, 6, 7, 8],
            [9],
            [10, 12, 13],
            True,
        )

        self.assertEqual(metadata["split_source"], "config")
        self.assertTrue(metadata["slim_split_override"])
        self.assertFalse(metadata["slim_split_override_applied"])
        self.assertEqual(metadata["split_override_reason"], "no_slim_split_override_for_dataset")
        self.assertEqual(metadata["year_month"], "2018-04")
        self.assertEqual(metadata["train_days"], [2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(metadata["validation_days"], [9])
        self.assertEqual(metadata["test_days"], [10, 12, 13])

    def test_fingerprint_changes_when_slim_split_override_changes(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _resolve_slim_split_metadata

        config_metadata = _resolve_slim_split_metadata(
            "CLEARSCOPE_E3",
            "2018-04",
            [3, 4, 5, 7, 8, 9, 10],
            [2],
            [11, 12],
            False,
        )
        override_metadata = _resolve_slim_split_metadata(
            "CLEARSCOPE_E3",
            "2018-04",
            [3, 4, 5, 7, 8, 9, 10],
            [2],
            [11, 12],
            True,
        )

        config_payload = model_fingerprint_payload(
            SlimConfig(dataset="CLEARSCOPE_E3", slim_split_override=False),
            split_metadata=config_metadata,
        )
        override_payload = model_fingerprint_payload(
            SlimConfig(dataset="CLEARSCOPE_E3", slim_split_override=True),
            split_metadata=override_metadata,
        )

        self.assertEqual(config_payload["split_source"], "config")
        self.assertEqual(override_payload["split_source"], "slim_split_override")
        self.assertEqual(config_payload["train_days"], [3, 4, 5, 7, 8, 9, 10])
        self.assertEqual(override_payload["train_days"], [2, 3, 4, 5, 7, 8, 9])
        self.assertNotEqual(config_payload, override_payload)
        self.assertNotEqual(stable_json_hash(config_payload), stable_json_hash(override_payload))

    def test_eval_payload_contains_split_metadata(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import (
            _eval_payload,
            _resolve_slim_split_metadata,
        )

        metadata = _resolve_slim_split_metadata(
            "CADETS_E3",
            "2018-04",
            [2, 3, 4, 7, 8, 9],
            [5, 10],
            [6, 11, 12, 13],
            True,
        )
        payload = _eval_payload(
            SlimConfig(dataset="CADETS_E3", slim_split_override=True),
            {"event_labels_by_event": {}},
            SSPMLowRankModel(),
            1.0,
            0,
            split_metadata=metadata,
        )

        for key in (
            "split_source",
            "slim_split_override",
            "year_month",
            "train_days",
            "validation_days",
            "test_days",
        ):
            with self.subTest(key=key):
                self.assertIn(key, payload)
        self.assertEqual(payload["split_source"], "slim_split_override")
        self.assertTrue(payload["slim_split_override"])
        self.assertTrue(payload["slim_split_override_applied"])
        self.assertEqual(payload["train_days"], [2, 3, 4, 5, 7, 8, 9])
        self.assertEqual(payload["validation_days"], [10])
        self.assertEqual(payload["test_days"], [6, 11, 12, 13])

    def test_cache_payload_validates_round_trips_and_excludes_test_payload_keys(self) -> None:
        config = SlimConfig(dataset="CLEARSCOPE_E3", latent_dim=4, rank=2)
        semantic = SlimSemanticNLL()
        semantic.update(
            {
                "src_role": "process|exe_curl",
                "action": "send",
                "dst_role": "netflow|ip_public|port_registered",
                "relation": "send",
            },
        )
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=4, rank=2))
        model.update_states(
            {
                "info_src": 1,
                "info_dst": 2,
                "relation_id": 3,
                "info_src_type": 0,
                "info_dst_type": 2,
            },
            np.ones((4,), dtype=np.float32),
        )
        payload = build_cache_payload(
            config,
            semantic,
            model,
            validation_semantic_scores=[0.2, 0.1],
            validation_residual_scores=np.asarray([0.4, 0.3], dtype=np.float32),
            train_count=7,
            validation_count=2,
        )

        validate_cache_payload(payload)
        self.assertEqual(payload["schema"], CACHE_SCHEMA_VERSION)
        self.assertEqual(payload["method"], METHOD_VERSION)
        self.assertEqual(payload["cache_scope"], "train_validation_base_scores")
        self.assertEqual(payload["dataset"], "CLEARSCOPE_E3")
        self.assertEqual(payload["leakage_contract"], leakage_contract())
        forbidden_keys = {
            "test_scores",
            "test_labels",
            "test_rankings",
            "ground_truth",
            "labels",
            "rankings",
        }
        self.assertTrue(forbidden_keys.isdisjoint(payload))
        self.assertNotIsInstance(payload["semantic"], SlimSemanticNLL)
        restored_semantic = SlimSemanticNLL.from_state_dict(payload["semantic"])
        scores = restored_semantic.score(
            {
                "src_role": "process|exe_curl",
                "action": "send",
                "dst_role": "netflow|ip_public|port_registered",
                "relation": "send",
            },
        )
        self.assertEqual(set(scores), set(NLL_FIELD_NAMES))
        blocked_model_state = {"node_to_slot", "state_array", "global_state"}
        self.assertFalse(blocked_model_state.intersection(payload["model"]))
        self.assertEqual(payload["train_count"], 7)
        self.assertEqual(payload["validation_count"], 2)
        self.assertEqual(payload["validation_semantic_scores"].dtype, np.float32)
        self.assertEqual(payload["validation_residual_scores"].dtype, np.float32)
        np.testing.assert_allclose(payload["validation_semantic_scores"], [0.2, 0.1])
        np.testing.assert_allclose(payload["validation_residual_scores"], [0.4, 0.3])
        np.testing.assert_allclose(payload["validation_semantic_sorted"], [0.1, 0.2])
        np.testing.assert_allclose(payload["validation_residual_sorted"], [0.3, 0.4])
        self.assertNotIn("validation_event_scores", payload)
        self.assertNotIn("validation_event_sorted", payload)

        with tempfile.TemporaryDirectory() as tmpdir:
            fingerprint = stable_json_hash(payload["fingerprint_payload"])
            path = cache_path(tmpdir, config.dataset, fingerprint)
            write_cache(path, payload)
            loaded = read_cache(
                path,
                expected_fingerprint_payload=payload["fingerprint_payload"],
                expected_fingerprint=fingerprint,
            )

        self.assertEqual(loaded["schema"], CACHE_SCHEMA_VERSION)
        self.assertEqual(loaded["method"], METHOD_VERSION)
        self.assertEqual(loaded["fingerprint_payload"], payload["fingerprint_payload"])

    def test_restore_cache_artifacts_releases_payload_and_keeps_compact_scores(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _restore_cache_artifacts

        config = SlimConfig(dataset="CLEARSCOPE_E3", latent_dim=4, rank=2)
        semantic = SlimSemanticNLL()
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=4, rank=2))
        payload = build_cache_payload(
            config,
            semantic,
            model,
            validation_semantic_scores=[0.2, 0.1],
            validation_residual_scores=[0.4, 0.3],
            train_count=5,
            validation_count=2,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            fingerprint = stable_json_hash(payload["fingerprint_payload"])
            path = cache_path(tmpdir, config.dataset, fingerprint)
            write_cache(path, payload)
            loaded_payload = read_cache(
                path,
                expected_fingerprint_payload=payload["fingerprint_payload"],
                expected_fingerprint=fingerprint,
            )

        restored = _restore_cache_artifacts(loaded_payload, config)

        self.assertIsInstance(restored["semantic"], SlimSemanticNLL)
        self.assertIsInstance(restored["model"], SSPMLowRankModel)
        self.assertIsNone(restored["payload"])
        self.assertTrue(restored["released_payload"])
        self.assertEqual(restored["validation_semantic_scores"].dtype, np.float32)
        self.assertEqual(restored["validation_residual_scores"].dtype, np.float32)
        self.assertEqual(restored["validation_semantic_sorted"].dtype, np.float32)
        self.assertEqual(restored["validation_residual_sorted"].dtype, np.float32)
        self.assertNotIn("event_scores", restored)
        self.assertEqual(restored["train_count"], 5)
        self.assertEqual(restored["validation_count"], 2)

    def test_cache_info_contains_task5_runtime_calibration_fields(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _cache_info_payload

        info = _cache_info_payload(
            cache_scope="train_validation_base_scores",
            cache_path="/tmp/cache.pkl",
            cache_fingerprint="abc",
            cache_hit=True,
            cache_mode="auto",
            validation_event_scores_derived_at_runtime=True,
            validation_paired_raw_scores_cached=True,
            legacy_event_mode_cache=False,
            train_validation_reused_from_cache=True,
            train_rows_processed=0,
            validation_rows_processed=0,
            validation_event_score_summary={"count": 3, "threshold": 1.5},
        )

        self.assertEqual(info["cache_scope"], "train_validation_base_scores")
        self.assertEqual(info["cache_path"], "/tmp/cache.pkl")
        self.assertEqual(info["cache_fingerprint"], "abc")
        self.assertTrue(info["cache_hit"])
        self.assertEqual(info["cache_mode"], "auto")
        self.assertFalse(info["event_score_mode_in_fingerprint"])
        self.assertFalse(info["node_pool_score_mode_in_fingerprint"])
        self.assertTrue(info["validation_event_scores_derived_at_runtime"])
        self.assertTrue(info["validation_paired_raw_scores_cached"])
        self.assertFalse(info["legacy_event_mode_cache"])
        self.assertTrue(info["train_validation_reused_from_cache"])
        self.assertEqual(info["train_rows_processed"], 0)
        self.assertEqual(info["validation_rows_processed"], 0)
        self.assertEqual(info["validation_event_score_summary"]["count"], 3)
        self.assertEqual(info["validation_event_score_summary"]["threshold"], 1.5)

    def test_legacy_cache_info_reports_event_score_mode_in_fingerprint(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _cache_info_payload

        info = _cache_info_payload(
            cache_scope="legacy_event_mode_cache",
            cache_path="/tmp/legacy.pkl",
            cache_fingerprint="legacy",
            cache_hit=True,
            cache_mode="auto",
            event_score_mode_in_fingerprint=True,
            validation_event_scores_derived_at_runtime=False,
            validation_paired_raw_scores_cached=False,
            legacy_event_mode_cache=True,
            train_validation_reused_from_cache=True,
        )

        self.assertTrue(info["event_score_mode_in_fingerprint"])
        self.assertEqual(info["cache_scope"], "legacy_event_mode_cache")
        self.assertEqual(info["cache_path"], "/tmp/legacy.pkl")
        self.assertEqual(info["cache_fingerprint"], "legacy")

    def test_legacy_cache_restore_preserves_artifact_counts(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _restore_cache_artifacts

        payload = {
            "cache_scope": "legacy_event_mode_cache",
            "semantic": SlimSemanticNLL().state_dict(),
            "model": SSPMLowRankModel(SSPMLowRankConfig()).state_dict(),
            "validation_semantic_sorted": np.asarray([0.1, 0.2], dtype=np.float32),
            "validation_residual_sorted": np.asarray([0.3, 0.4], dtype=np.float32),
            "validation_event_sorted": np.asarray([0.5, 0.6], dtype=np.float32),
            "train_count": 17,
            "validation_count": 2,
        }

        restored = _restore_cache_artifacts(payload, SlimConfig())

        self.assertEqual(restored["cache_scope"], "legacy_event_mode_cache")
        self.assertEqual(restored["train_count"], 17)
        self.assertEqual(restored["validation_count"], 2)

    def test_base_cache_hit_skips_train_validation_and_derives_runtime_calibration(
        self,
    ) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        class FakeHandle:
            def close(self) -> None:
                return

        split_metadata = {
            "split_source": "unit",
            "slim_split_override": False,
            "slim_split_override_applied": False,
            "year_month": "2018-04",
            "train_days": [1],
            "validation_days": [2],
            "test_days": [3],
        }
        process_cfg = ProcessSemanticConfig(rules_version="legacy")
        config = SlimConfig(
            dataset="CLEARSCOPE_E3",
            out_tag="UNIT_CACHE_HIT",
            precompute_cache_mode="read",
            max_test_events=1,
        )
        semantic = SlimSemanticNLL()
        model = SSPMLowRankModel(SSPMLowRankConfig(latent_dim=32, rank=8))
        payload = build_cache_payload(
            config,
            semantic,
            model,
            validation_semantic_scores=[0.2, 0.1],
            validation_residual_scores=[0.4, 0.3],
            train_count=11,
            validation_count=2,
            split_metadata=split_metadata,
            process_semantic_config=process_cfg,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            run_config = SlimConfig(
                **{
                    **config.__dict__,
                    "result_root": str(Path(tmpdir) / "results"),
                    "precompute_cache_dir": str(Path(tmpdir) / "cache"),
                },
            )
            fingerprint = stable_json_hash(payload["fingerprint_payload"])
            write_cache(
                cache_path(run_config.precompute_cache_dir, run_config.dataset, fingerprint),
                payload,
            )

            originals = {
                "init_database_connection": slim_module.init_database_connection,
                "_cfg_for_dataset": slim_module._cfg_for_dataset,
                "_load_process_config": slim_module._load_process_config,
                "build_node_maps": slim_module.build_node_maps,
                "_resolve_db_split_metadata": slim_module._resolve_db_split_metadata,
                "use_event_type_filter": slim_module.use_event_type_filter,
                "train_from_stream": slim_module.train_from_stream,
                "calibrate_from_stream": slim_module.calibrate_from_stream,
                "stream_dataset_rows_slim": slim_module.stream_dataset_rows_slim,
                "load_ground_truth_indices_readonly": (
                    slim_module.load_ground_truth_indices_readonly
                ),
                "collect_event_labels": slim_module.collect_event_labels,
                "_score_test_stream": slim_module._score_test_stream,
                "_write_process_semantic_audit_outputs": (
                    slim_module._write_process_semantic_audit_outputs
                ),
                "_write_outputs": slim_module._write_outputs,
            }
            captured: dict[str, Any] = {}

            def fail_train(*_args, **_kwargs):
                raise AssertionError("train_from_stream should not run on cache hit")

            def fail_validation(*_args, **_kwargs):
                raise AssertionError("calibrate_from_stream should not run on cache hit")

            def write_outputs(_output_dir, _stream_outputs, eval_payload) -> None:
                captured["eval_payload"] = eval_payload

            try:
                slim_module.init_database_connection = lambda _cfg: (FakeHandle(), FakeHandle())
                slim_module._cfg_for_dataset = lambda _dataset: SimpleNamespace(
                    database=SimpleNamespace(host="", user="", password="", port=0),
                )
                slim_module._load_process_config = lambda _config: process_cfg
                slim_module.build_node_maps = lambda _cur: {
                    "indexid2summary": {},
                    "hash2type": {},
                    "hash2uuid_index": {},
                    "uuid2index": {},
                    "netflow_meta": {},
                    "process_meta": {},
                }
                slim_module._resolve_db_split_metadata = lambda _config, _db_cfg: split_metadata
                slim_module.use_event_type_filter = lambda _db_cfg: False
                slim_module.train_from_stream = fail_train
                slim_module.calibrate_from_stream = fail_validation
                slim_module.stream_dataset_rows_slim = lambda *_args, **_kwargs: iter(())
                slim_module.load_ground_truth_indices_readonly = lambda *_args, **_kwargs: set()
                slim_module.collect_event_labels = lambda *_args, **_kwargs: {}
                slim_module._score_test_stream = lambda *_args, **_kwargs: {
                    "event_alerts_raw": [],
                    "confirmed_raw": [],
                    "test_count": 0,
                    "test_scoring_seconds": 0.0,
                    "rss_test_peak_mb": 0.0,
                    "db_stream_status": {},
                }
                slim_module._write_process_semantic_audit_outputs = (
                    lambda *_args, **_kwargs: None
                )
                slim_module._write_outputs = write_outputs

                slim_module.run_db(argparse.Namespace(), run_config)
            finally:
                for name, value in originals.items():
                    setattr(slim_module, name, value)

        cache_info = captured["eval_payload"]["cache"]
        self.assertTrue(cache_info["cache_hit"])
        self.assertTrue(cache_info["train_validation_reused_from_cache"])
        self.assertEqual(cache_info["train_rows_processed"], 0)
        self.assertEqual(cache_info["validation_rows_processed"], 0)
        self.assertTrue(cache_info["validation_event_scores_derived_at_runtime"])
        self.assertTrue(cache_info["validation_paired_raw_scores_cached"])
        self.assertIn("validation_event_score_summary", cache_info)
        self.assertIn("validation_event_score_summary", captured["eval_payload"])
        self.assertEqual(captured["eval_payload"]["train_events"], 11)
        self.assertEqual(captured["eval_payload"]["validation_events"], 2)

    def test_base_cache_payload_rejects_mismatched_paired_validation_scores(self) -> None:
        with self.assertRaisesRegex(ValueError, "same length"):
            build_cache_payload(
                SlimConfig(),
                SlimSemanticNLL(),
                SSPMLowRankModel(),
                validation_semantic_scores=[0.1, 0.2],
                validation_residual_scores=[0.3],
                train_count=1,
                validation_count=2,
            )

    def test_base_cache_payload_rejects_validation_count_mismatch(self) -> None:
        with self.assertRaisesRegex(ValueError, "validation_count"):
            build_cache_payload(
                SlimConfig(),
                SlimSemanticNLL(),
                SSPMLowRankModel(),
                validation_semantic_scores=[0.1],
                validation_residual_scores=[0.2],
                train_count=1,
                validation_count=2,
            )

    def test_base_cache_validation_rejects_empty_or_mismatched_paired_arrays(self) -> None:
        payload = build_cache_payload(
            SlimConfig(),
            SlimSemanticNLL(),
            SSPMLowRankModel(),
            validation_semantic_scores=[0.1],
            validation_residual_scores=[0.2],
            train_count=1,
            validation_count=1,
        )

        with self.assertRaisesRegex(ValueError, "must not be empty"):
            validate_cache_payload(
                dict(
                    payload,
                    validation_semantic_scores=np.asarray([], dtype=np.float32),
                    validation_residual_scores=np.asarray([], dtype=np.float32),
                    validation_count=0,
                ),
            )
        with self.assertRaisesRegex(ValueError, "shapes differ"):
            validate_cache_payload(
                dict(
                    payload,
                    validation_semantic_scores=np.asarray([0.1, 0.2], dtype=np.float32),
                    validation_residual_scores=np.asarray([0.3], dtype=np.float32),
                    validation_count=2,
                ),
            )

    def test_base_cache_validation_rejects_event_mode_runtime_fields(self) -> None:
        payload = build_cache_payload(
            SlimConfig(),
            SlimSemanticNLL(),
            SSPMLowRankModel(),
            validation_semantic_scores=[0.1],
            validation_residual_scores=[0.2],
            train_count=1,
            validation_count=1,
        )

        forbidden_values = {
            "validation_event_scores": np.asarray([0.3], dtype=np.float32),
            "validation_event_sorted": np.asarray([0.3], dtype=np.float32),
            "threshold": 0.3,
            "event_score_mode": "sem_res",
        }
        for key, value in forbidden_values.items():
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, key):
                    validate_cache_payload(dict(payload, **{key: value}))

    def test_base_cache_validation_rejects_corrupted_sorted_arrays(self) -> None:
        payload = build_cache_payload(
            SlimConfig(),
            SlimSemanticNLL(),
            SSPMLowRankModel(),
            validation_semantic_scores=[0.1, 0.2],
            validation_residual_scores=[0.3, 0.4],
            train_count=1,
            validation_count=2,
        )

        with self.assertRaisesRegex(ValueError, "validation_semantic_sorted"):
            validate_cache_payload(
                dict(
                    payload,
                    validation_semantic_sorted=np.asarray([0.2, 0.1], dtype=np.float32),
                ),
            )
        with self.assertRaisesRegex(ValueError, "validation_residual_sorted"):
            validate_cache_payload(
                dict(
                    payload,
                    validation_residual_sorted=np.asarray([0.4, 0.3], dtype=np.float32),
                ),
            )

    def test_test_scoring_node_map_view_excludes_label_and_gt_fields(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _test_scoring_node_maps

        node_maps = {
            "indexid2summary": {1: ("process", "exe_curl")},
            "hash2type": {"hash-a": "process"},
            "hash2uuid_index": {"hash-a": ("uuid-a", 1)},
            "uuid2index": {"uuid-a": 1},
            "netflow_meta": {2: {"dst_addr": "203.0.113.10", "dst_port": "4444"}},
            "process_meta": {1: {"path": "/usr/bin/curl", "cmd": "curl"}},
            "ground_truth": {1},
            "labels": {10: "malicious"},
        }

        scoring_maps = _test_scoring_node_maps(node_maps)

        self.assertEqual(
            set(scoring_maps),
            {
                "indexid2summary",
                "hash2type",
                "hash2uuid_index",
                "netflow_meta",
                "process_meta",
            },
        )
        self.assertNotIn("uuid2index", scoring_maps)
        self.assertNotIn("ground_truth", scoring_maps)
        self.assertNotIn("labels", scoring_maps)
        self.assertEqual(scoring_maps["process_meta"][1]["path"], "/usr/bin/curl")

    def test_db_stream_mode_python_lookup_uses_legacy_stream(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        calls = []
        original_stream = slim_module.stream_dataset_rows
        original_temp = getattr(slim_module, "_stream_events_slim_temp_table", None)

        def fake_stream(*args, **kwargs):
            calls.append((args, kwargs))
            yield {"event_index": 7, "dst_kind": "file", "object_type": "file"}

        def unexpected_temp(*args, **kwargs):
            raise AssertionError("temp stream should not be used")

        slim_module.stream_dataset_rows = fake_stream
        slim_module._stream_events_slim_temp_table = unexpected_temp
        try:
            status: dict[str, str] = {}
            rows = list(
                slim_module.stream_dataset_rows_slim(
                    None,
                    "2018-04",
                    [11],
                    {"netflow_meta": {}},
                    True,
                    100,
                    1,
                    "python_lookup",
                    stream_status=status,
                ),
            )
        finally:
            slim_module.stream_dataset_rows = original_stream
            if original_temp is None:
                delattr(slim_module, "_stream_events_slim_temp_table")
            else:
                slim_module._stream_events_slim_temp_table = original_temp

        self.assertEqual(rows, [{"event_index": 7, "dst_kind": "file", "object_type": "file"}])
        self.assertEqual(len(calls), 1)
        self.assertEqual(status["db_stream_mode_requested"], "python_lookup")
        self.assertEqual(status["db_stream_mode_actual"], "python_lookup")
        self.assertEqual(status["db_stream_mode_fallback_reason"], "")

    def test_db_stream_mode_auto_falls_back_and_records_reason(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module
        from scripts.tflr_light.causal_semantics_slim import SlimTempStreamError

        original_stream = slim_module.stream_dataset_rows
        original_temp = getattr(slim_module, "_stream_events_slim_temp_table", None)

        def failing_temp(*args, **kwargs):
            raise SlimTempStreamError("temp setup failed")

        def fake_stream(*args, **kwargs):
            yield {"event_index": 8, "dst_kind": "file", "object_type": "file"}

        class FakeConnection:
            def __init__(self) -> None:
                self.rollback_calls = 0

            def rollback(self) -> None:
                self.rollback_calls += 1

        conn = FakeConnection()
        slim_module.stream_dataset_rows = fake_stream
        slim_module._stream_events_slim_temp_table = failing_temp
        try:
            status: dict[str, str] = {}
            rows = list(
                slim_module.stream_dataset_rows_slim(
                    conn,
                    "2018-04",
                    [11],
                    {"netflow_meta": {}},
                    True,
                    100,
                    1,
                    "auto",
                    stream_status=status,
                ),
            )
        finally:
            slim_module.stream_dataset_rows = original_stream
            if original_temp is None:
                delattr(slim_module, "_stream_events_slim_temp_table")
            else:
                slim_module._stream_events_slim_temp_table = original_temp

        self.assertEqual(rows, [{"event_index": 8, "dst_kind": "file", "object_type": "file"}])
        self.assertEqual(status["db_stream_mode_requested"], "auto")
        self.assertEqual(status["db_stream_mode_actual"], "python_lookup_fallback")
        self.assertIn("temp setup failed", status["db_stream_mode_fallback_reason"])
        self.assertEqual(conn.rollback_calls, 1)

    def test_db_stream_mode_auto_does_not_fallback_on_coding_error(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        original_stream = slim_module.stream_dataset_rows
        original_temp = getattr(slim_module, "_stream_events_slim_temp_table", None)

        def failing_temp(*args, **kwargs):
            raise KeyError("bad temp row shape")

        def unexpected_stream(*args, **kwargs):
            raise AssertionError("coding errors should not fallback")

        class FakeConnection:
            def __init__(self) -> None:
                self.rollback_calls = 0

            def rollback(self) -> None:
                self.rollback_calls += 1

        conn = FakeConnection()
        slim_module.stream_dataset_rows = unexpected_stream
        slim_module._stream_events_slim_temp_table = failing_temp
        try:
            with self.assertRaisesRegex(KeyError, "bad temp row shape"):
                list(
                    slim_module.stream_dataset_rows_slim(
                        conn,
                        "2018-04",
                        [11],
                        {"netflow_meta": {}},
                        True,
                        100,
                        1,
                        "auto",
                    ),
                )
        finally:
            slim_module.stream_dataset_rows = original_stream
            if original_temp is None:
                delattr(slim_module, "_stream_events_slim_temp_table")
            else:
                slim_module._stream_events_slim_temp_table = original_temp

        self.assertEqual(conn.rollback_calls, 0)

    def test_db_stream_mode_temp_table_failure_is_fail_fast(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        original_stream = slim_module.stream_dataset_rows
        original_temp = getattr(slim_module, "_stream_events_slim_temp_table", None)

        def failing_temp(*args, **kwargs):
            raise RuntimeError("temp setup failed")

        def unexpected_stream(*args, **kwargs):
            raise AssertionError("python lookup fallback should not be used")

        slim_module.stream_dataset_rows = unexpected_stream
        slim_module._stream_events_slim_temp_table = failing_temp
        try:
            with self.assertRaisesRegex(RuntimeError, "temp setup failed"):
                list(
                    slim_module.stream_dataset_rows_slim(
                        None,
                        "2018-04",
                        [11],
                        {"netflow_meta": {}},
                        True,
                        100,
                        1,
                        "temp_table",
                    ),
                )
        finally:
            slim_module.stream_dataset_rows = original_stream
            if original_temp is None:
                delattr(slim_module, "_stream_events_slim_temp_table")
            else:
                slim_module._stream_events_slim_temp_table = original_temp

    def test_temp_table_stream_object_does_not_retain_full_lookup_maps(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        class FakeCursor:
            def __init__(self) -> None:
                self.itersize = 0

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                self.close()

            def execute(self, *args, **kwargs) -> None:
                return None

            def executemany(self, *args, **kwargs) -> None:
                return None

            def fetchall(self):
                return [("process-hash",)]

            def fetchmany(self, size):
                return []

            def close(self) -> None:
                return None

        class FakeConnection:
            def cursor(self, name=None):
                return FakeCursor()

        hash2type = {"process-hash": "process", "file-hash": "file"}
        hash2uuid_index = {
            "process-hash": ("process-uuid", 10),
            "file-hash": ("file-uuid", 20),
        }
        node_maps = {
            "indexid2summary": {10: ("process", "EXE_curl"), 20: ("file", "FILE_tmp")},
            "hash2type": hash2type,
            "hash2uuid_index": hash2uuid_index,
            "netflow_meta": {},
        }
        status: dict[str, str] = {}

        stream = slim_module.stream_dataset_rows_slim(
            FakeConnection(),
            "2018-04",
            [11],
            node_maps,
            True,
            100,
            1,
            "temp_table",
            stream_status=status,
        )
        frame = getattr(stream, "gi_frame", None)
        frame_locals = {} if frame is None else dict(frame.f_locals)
        retained_values = list(vars(stream).values()) if hasattr(stream, "__dict__") else []

        self.assertEqual(status["db_stream_mode_actual"], "temp_table")
        self.assertNotIn("node_maps", frame_locals)
        self.assertNotIn("hash2type", frame_locals)
        self.assertNotIn("hash2uuid_index", frame_locals)
        self.assertNotIn(hash2type, retained_values)
        self.assertNotIn(hash2uuid_index, retained_values)
        self.assertNotIn(node_maps, retained_values)

    def test_temp_table_lookup_uses_only_bounded_stream_hashes(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        class FakeCursor:
            def __init__(self, connection, name=None) -> None:
                self.connection = connection
                self.name = name
                self.itersize = 0
                self._rows = []

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                self.close()

            def execute(self, query, params=None) -> None:
                query_text = str(query)
                self.connection.queries.append(query_text)
                if "select distinct node_hash" in query_text:
                    self._rows = [("process-hash",), ("file-hash",)]
                else:
                    self._rows = []

            def executemany(self, query, rows) -> None:
                materialized = list(rows)
                self.connection.inserted_rows.extend(materialized)

            def fetchall(self):
                return list(self._rows)

            def fetchmany(self, size):
                return []

            def close(self) -> None:
                return None

        class FakeConnection:
            def __init__(self) -> None:
                self.queries = []
                self.inserted_rows = []

            def cursor(self, name=None):
                return FakeCursor(self, name=name)

        node_maps = {
            "indexid2summary": {
                10: ("process", "EXE_curl"),
                20: ("file", "FILE_tmp"),
                30: ("process", "EXE_unused"),
            },
            "hash2type": {
                "process-hash": "process",
                "file-hash": "file",
                "unused-hash": "process",
            },
            "hash2uuid_index": {
                "process-hash": ("process-uuid", 10),
                "file-hash": ("file-uuid", 20),
                "unused-hash": ("unused-uuid", 30),
            },
            "netflow_meta": {},
            "process_meta": {
                10: {"path": "/usr/bin/curl", "cmd": "curl"},
                30: {"path": "/usr/bin/unused", "cmd": "unused"},
            },
            "file_meta": {20: {"path": "/tmp/payload"}},
        }
        conn = FakeConnection()
        status: dict[str, str] = {}

        stream = slim_module.stream_dataset_rows_slim(
            conn,
            "2018-04",
            [11],
            node_maps,
            True,
            100,
            1,
            "temp_table",
            stream_status=status,
        )
        list(stream)

        inserted_hashes = {row[0] for row in conn.inserted_rows}
        self.assertEqual(inserted_hashes, {"process-hash", "file-hash"})
        self.assertNotIn("unused-hash", inserted_hashes)
        self.assertTrue(any("select distinct node_hash" in q for q in conn.queries))
        self.assertTrue(any("bounded_events" in q for q in conn.queries))

    def test_compact_temp_event_row_preserves_file_and_netflow_schema(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _compact_temp_event_row

        file_row = _compact_temp_event_row(
            (
                10,
                "process",
                "process",
                "EXE_curl DIR_bin",
                "",
                "",
                "EVENT_WRITE",
                20,
                "file",
                "file",
                "FILE_tmp_payload",
                "",
                "",
                "event-a",
                1234,
            ),
            3,
            set(),
        )
        self.assertIsNotNone(file_row)
        assert file_row is not None
        self.assertEqual(file_row["pos"], 3)
        self.assertEqual(file_row["event_index"], 3)
        self.assertEqual(file_row["timestamp_ns"], 1234)
        self.assertEqual(file_row["src_idx"], 10)
        self.assertEqual(file_row["dst_idx"], 20)
        self.assertEqual(file_row["src_kind"], "process")
        self.assertEqual(file_row["dst_kind"], "file")
        self.assertEqual(file_row["src_summary"], "EXE_curl DIR_bin")
        self.assertEqual(file_row["dst_summary"], "FILE_tmp_payload")
        self.assertEqual(file_row["dst_addr"], "")
        self.assertEqual(file_row["dst_port"], "")
        self.assertNotIn("label", file_row)

        netflow_row = _compact_temp_event_row(
            (
                30,
                "netflow",
                "netflow",
                "NET_203_0_113_10",
                "203.0.113.10",
                "4444",
                "EVENT_RECVMSG",
                10,
                "process",
                "process",
                "EXE_curl DIR_bin",
                "",
                "",
                "event-b",
                5678,
            ),
            4,
            set(),
        )
        self.assertIsNotNone(netflow_row)
        assert netflow_row is not None
        self.assertEqual(netflow_row["pos"], 4)
        self.assertEqual(netflow_row["event_index"], 4)
        self.assertEqual(netflow_row["src_idx"], 10)
        self.assertEqual(netflow_row["dst_idx"], 30)
        self.assertEqual(netflow_row["src_kind"], "process")
        self.assertEqual(netflow_row["dst_kind"], "netflow")
        self.assertEqual(netflow_row["dst_addr"], "203.0.113.10")
        self.assertEqual(netflow_row["dst_port"], "4444")
        self.assertIn("info_src", netflow_row)
        self.assertIn("info_dst", netflow_row)
        self.assertIn("relation_id", netflow_row)
        self.assertIn("info_src_type", netflow_row)
        self.assertIn("info_dst_type", netflow_row)
        self.assertIn("EXE_curl", netflow_row["text"])
        self.assertIn("NET_203_0_113_10", netflow_row["text"])
        self.assertNotIn("label", netflow_row)

    def test_compact_temp_event_row_attaches_process_metadata(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _compact_temp_event_row

        row = _compact_temp_event_row(
            (
                10,
                "process",
                "process",
                "EXE_curl DIR_bin",
                "",
                "",
                "/usr/bin/curl",
                "curl http://example.test",
                "EVENT_WRITE",
                20,
                "file",
                "file",
                "FILE_tmp_payload",
                "",
                "",
                "",
                "",
                "event-a",
                1234,
            ),
            3,
            set(),
        )

        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["src_process_path"], "/usr/bin/curl")
        self.assertEqual(row["src_process_cmd"], "curl http://example.test")
        self.assertEqual(row["dst_process_path"], "")
        self.assertEqual(row["dst_process_cmd"], "")
        self.assertNotIn("label", row)

    def test_eval_json_contains_db_stream_mode_metadata(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import (
            _db_stream_status,
            _eval_payload,
            _write_outputs,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "DB_STREAM_META"
            output_dir.mkdir(parents=True, exist_ok=True)
            stream_outputs = {
                "event_labels_by_event": {},
                "db_stream_status": _db_stream_status(
                    "auto",
                    "python_lookup_fallback",
                    "temp setup failed",
                ),
                "final_nodes_raw": [],
            }
            payload = _eval_payload(
                SlimConfig(dataset="CLEARSCOPE_E3", db_stream_mode="auto"),
                stream_outputs,
                SSPMLowRankModel(),
                1.0,
                0,
            )

            _write_outputs(output_dir, stream_outputs, payload)
            written = json.loads(
                (output_dir / "eval_causal_semantics_slim.json").read_text(
                    encoding="utf-8",
                ),
            )

        self.assertEqual(written["db_stream_mode_requested"], "auto")
        self.assertEqual(written["db_stream_mode_actual"], "python_lookup_fallback")
        self.assertEqual(
            written["db_stream_mode_fallback_reason"],
            "temp setup failed",
        )

    def test_test_scoring_stream_rows_do_not_contain_label_without_abnormal_nodes(
        self,
    ) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        original_stream_events = slim_module._stream_events
        node_maps = {
            "indexid2summary": {},
            "hash2type": {},
            "hash2uuid_index": {},
            "netflow_meta": {},
        }

        def fake_stream_events(*args, **kwargs):
            yield {
                "event_index": 1,
                "dst_idx": 20,
                "dst_kind": "file",
                "object_type": "file",
                "label": 2,
            }

        slim_module._stream_events = fake_stream_events
        try:
            rows = list(
                slim_module.stream_dataset_rows_slim(
                    None,
                    "2018-04",
                    [11],
                    node_maps,
                    True,
                    100,
                    1,
                    "python_lookup",
                    abnormal_nodes=set(),
                ),
            )
        finally:
            slim_module._stream_events = original_stream_events

        self.assertEqual(len(rows), 1)
        self.assertNotIn("label", rows[0])

    def test_python_lookup_stream_rows_attach_process_metadata_without_labels(self) -> None:
        import scripts.tflr_light.causal_semantics_slim as slim_module

        original_stream_events = slim_module._stream_events
        node_maps = {
            "indexid2summary": {},
            "hash2type": {},
            "hash2uuid_index": {},
            "netflow_meta": {},
            "process_meta": {10: {"path": "/usr/bin/curl", "cmd": "curl"}},
        }

        def fake_stream_events(*args, **kwargs):
            yield {
                "event_index": 1,
                "src_idx": 10,
                "dst_idx": 20,
                "src_kind": "process",
                "dst_kind": "file",
                "object_type": "file",
                "label": 2,
            }

        slim_module._stream_events = fake_stream_events
        try:
            rows = list(
                slim_module.stream_dataset_rows_slim(
                    None,
                    "2018-04",
                    [11],
                    node_maps,
                    True,
                    100,
                    1,
                    "python_lookup",
                    abnormal_nodes=set(),
                ),
            )
        finally:
            slim_module._stream_events = original_stream_events

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["src_process_path"], "/usr/bin/curl")
        self.assertEqual(rows[0]["src_process_cmd"], "curl")
        self.assertEqual(rows[0]["dst_process_path"], "")
        self.assertEqual(rows[0]["dst_process_cmd"], "")
        self.assertNotIn("label", rows[0])

    def test_read_cache_rejects_wrong_schema_or_method(self) -> None:
        payload = build_cache_payload(
            SlimConfig(),
            SlimSemanticNLL(),
            SSPMLowRankModel(),
            [0.1],
            [0.2],
            train_count=1,
            validation_count=1,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "cache.pkl"
            write_cache(path, dict(payload, schema="wrong"))
            with self.assertRaisesRegex(ValueError, "schema"):
                read_cache(path)

            write_cache(path, dict(payload, method="wrong"))
            with self.assertRaisesRegex(ValueError, "method"):
                read_cache(path)

    def test_cache_validation_rejects_opaque_or_online_state_payloads(self) -> None:
        payload = build_cache_payload(
            SlimConfig(),
            SlimSemanticNLL(),
            SSPMLowRankModel(),
            [0.1],
            [0.2],
            train_count=1,
            validation_count=1,
        )

        with self.assertRaisesRegex(TypeError, "semantic"):
            validate_cache_payload(dict(payload, semantic=SlimSemanticNLL()))

        bad_model = dict(payload["model"])
        bad_model["node_to_slot"] = {1: 0}
        with self.assertRaisesRegex(ValueError, "online state"):
            validate_cache_payload(dict(payload, model=bad_model))

        nested_model = dict(payload["model"])
        nested_model["online"] = {"node_to_slot": {1: 0}}
        with self.assertRaisesRegex(ValueError, "online state key"):
            validate_cache_payload(dict(payload, model=nested_model))

    def test_read_cache_rejects_wrong_fingerprint(self) -> None:
        payload = build_cache_payload(
            SlimConfig(dataset="CLEARSCOPE_E3"),
            SlimSemanticNLL(),
            SSPMLowRankModel(),
            [0.1],
            [0.2],
            train_count=1,
            validation_count=1,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "cache.pkl"
            write_cache(path, payload)
            expected = model_fingerprint_payload(SlimConfig(dataset="THEIA_E3"))
            with self.assertRaisesRegex(ValueError, "fingerprint payload mismatch"):
                read_cache(path, expected_fingerprint_payload=expected)
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                read_cache(path, expected_fingerprint="definitely-wrong")

    def test_unsafe_true_test_flags_still_rejected_inside_leakage_contract(self) -> None:
        for key in [
            "contains_test_scores",
            "contains_test_labels",
            "contains_test_rankings",
            "ground_truth_used",
        ]:
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, key):
                    validate_cache_payload({"leakage_contract": {key: True}})

    def test_row_fields_netflow_nll_role_is_coarse_without_exact_ip(self) -> None:
        fields = row_fields(
            {
                "src_idx": 10,
                "dst_idx": 20,
                "action": "EVENT_SENDTO",
                "object_type": "netflow",
                "text": "connect to 128.55.12.167:80",
                "dst_addr": "128.55.12.167",
                "dst_port": "80",
            },
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["dst_role"], "netflow|ip_internal_env|port_system")
        self.assertNotIn("128.55.12.167", fields["dst_role"])
        self.assertNotIn("ip_128_55_12_167", fields["dst_role"])

    def test_residual_text_keeps_exact_ip_without_port_or_scope(self) -> None:
        text = residual_text(
            {
                "action": "EVENT_SENDTO",
                "object_type": "netflow",
                "src_kind": "process",
                "src_summary": "EXE_curl DIR_bin",
                "dst_addr": "128.55.12.167",
                "dst_port": "80",
            },
        )

        self.assertIn("ip_128_55_12_167", text)
        self.assertNotIn("port_system", text)
        self.assertNotIn("ip_internal_env", text)
        self.assertNotIn("80", text)

    def test_clearscope_netflow_semantics_are_fixed_android_netflow(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )
        row = {
            "src_idx": 10,
            "dst_idx": 20,
            "action": "EVENT_SENDTO",
            "object_type": "netflow",
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_cmd": "system_server",
            "dst_addr": "128.55.12.167",
            "dst_port": "80",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="CLEARSCOPE_E3",
            process_semantic_config=process_cfg,
        )
        text = slim.residual_text(
            row,
            dataset="CLEARSCOPE_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["src_role"], "process|android|native_process")
        self.assertEqual(fields["dst_role"], "net|android|netflow")
        self.assertEqual(text, "process native_process system_server event_sendto netflow")
        self.assertNotIn("ip_128_55_12_167", text)
        self.assertNotIn("port_system", text)

    def test_clearscope_file_semantics_use_android_coarse_and_detail(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )
        row = {
            "src_idx": 10,
            "dst_idx": 20,
            "action": "EVENT_READ",
            "object_type": "file",
            "src_kind": "process",
            "dst_kind": "file",
            "src_process_cmd": "org.mozilla.fennec_firefox_dev",
            "dst_file_path": "/data/data/org.mozilla.fennec_firefox_dev/cache/abc.tmp",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="CLEARSCOPE_E3",
            process_semantic_config=process_cfg,
        )
        text = slim.residual_text(
            row,
            dataset="CLEARSCOPE_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["dst_role"], "file|android|android_app_cache_file")
        self.assertEqual(
            text,
            "process org_mozilla fennec_firefox_dev event_read "
            "file android_app_cache_file org_mozilla_cache",
        )
        self.assertNotIn("/data/data", text)
        self.assertNotIn("abc.tmp", text)

    def test_clearscope_process_residual_uses_surface_event_direction(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )
        row = {
            "action": "EVENT_READ",
            "object_type": "process",
            "src_kind": "process",
            "dst_kind": "process",
            "src_process_cmd": "system_server",
            "dst_process_cmd": "zygote",
        }

        text = slim.residual_text(
            row,
            dataset="CLEARSCOPE_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(
            text,
            "process native_process system_server event_read process native_process zygote",
        )
        self.assertNotIn("action:", text)
        self.assertNotIn("object:", text)

    def test_row_fields_uses_process_semantics_v1_for_source_process(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "netflow",
            "src_idx": 10,
            "dst_idx": 20,
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_path": "/home/admin/Downloads/firefox/firefox",
            "src_process_cmd": "firefox -intPrefs noisy",
            "dst_addr": "128.55.12.10",
            "dst_port": "80",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
        )

        self.assertEqual(fields["src_role"], "process|linux|browser")
        self.assertNotIn("intPrefs", fields["src_role"])

    def test_theia_netflow_semantics_use_linux_scope_and_natural_identity(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "netflow",
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_cmd": "firefox -intPrefs noisy",
            "src_process_path": "/home/admin/Downloads/firefox/firefox",
            "dst_addr": "208.75.170.1",
            "dst_port": "80",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            theia_netflow_policy="scope_port",
        )
        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
            theia_netflow_policy="scope_port",
        )

        self.assertEqual(fields["dst_role"], "net|ip_public_or_external|port_system")
        self.assertEqual(
            text,
            "process browser firefox event_sendmsg netflow ip_public_or_external 208_75_170_1",
        )
        self.assertNotIn("action:", text)
        self.assertNotIn("object:", text)
        self.assertNotIn("port_system", text)

    def test_theia_fixed_netflow_policy_removes_ip_and_port(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "netflow",
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_cmd": "python app.py",
            "src_process_path": "/usr/bin/python",
            "dst_addr": "0.0.0.0",
            "dst_port": "0",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            theia_netflow_policy="fixed",
        )
        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
            theia_netflow_policy="fixed",
        )

        self.assertEqual(fields["dst_role"], "net|linux|netflow")
        self.assertEqual(text, "process interpreter python event_sendmsg netflow")
        self.assertNotIn("ip_unknown", text)
        self.assertNotIn("unknown_ip", text)
        self.assertNotIn("port_", fields["dst_role"])

    def test_theia_file_semantics_use_linux_file_role_and_natural_detail(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_READ",
            "object_type": "file",
            "src_kind": "process",
            "dst_kind": "file",
            "src_process_cmd": "firefox -intPrefs noisy",
            "src_process_path": "/home/admin/Downloads/firefox/firefox",
            "dst_file_path": "/home/admin/.cache/mozilla/firefox/abc/cache2/entries/XYZ",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
        )
        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["dst_role"], "file|linux|browser_cache_file")
        self.assertEqual(
            text,
            "process browser firefox event_read file browser_cache_file cache2_entries",
        )
        self.assertNotIn("/home/admin", text)
        self.assertNotIn("XYZ", text)

    def test_cadets_process_file_semantics_use_natural_surface_tokens(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CADETS_E3": "freebsd"},
        )
        row = {
            "action": "EVENT_READ",
            "object_type": "file",
            "src_kind": "process",
            "dst_kind": "file",
            "src_process_cmd": "imapd",
            "dst_file_path": "/var/mail/bob.lock",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
        )
        text = slim.residual_text(
            row,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["src_role"], "process|freebsd|mail_service")
        self.assertEqual(fields["dst_role"], "file|freebsd|file")
        self.assertEqual(text, "process mail_service imapd event_read file")
        self.assertNotIn("freebsd_cmd_label:", text)
        self.assertNotIn("/var/mail", text)

    def test_cadets_file_role_and_surface_actions_are_not_unknown_or_other(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CADETS_E3": "freebsd"},
        )
        fork_row = {
            "action": "EVENT_FORK",
            "object_type": "process",
            "src_kind": "process",
            "dst_kind": "process",
            "src_process_cmd": "cron",
            "dst_process_cmd": "newsyslog",
        }
        close_row = {
            "action": "EVENT_CLOSE",
            "object_type": "file",
            "src_kind": "process",
            "dst_kind": "file",
            "src_process_cmd": "cron",
            "dst_file_path": "None",
        }

        fork_text = slim.residual_text(
            fork_row,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )
        close_fields = slim.row_fields(
            close_row,
            max_tokens_per_node=8,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
        )
        close_text = slim.residual_text(
            close_row,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(
            fork_text,
            "process scheduler_service cron event_fork process system_admin newsyslog",
        )
        self.assertEqual(close_fields["dst_role"], "file|freebsd|file")
        self.assertEqual(close_text, "process scheduler_service cron event_close file")
        self.assertNotIn(" other ", f" {fork_text} ")
        self.assertNotIn("file_unknown", close_fields["dst_role"])

    def test_surface_action_family_covers_seek_and_principal_change(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        self.assertEqual(slim.action_family("EVENT_LSEEK"), "seek")
        self.assertEqual(slim.action_family("EVENT_CHANGE_PRINCIPAL"), "principal")
        self.assertEqual(slim.action_family("EVENT_MODIFY_PROCESS"), "modify")

    def test_cadets_residual_uses_raw_event_action_not_family(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        row = {
            "src_kind": "process",
            "dst_kind": "netflow",
            "object_type": "netflow",
            "action": "EVENT_CONNECT",
            "src_process_cmd": "nginx: worker process",
            "dst_addr": "61.167.39.128",
            "dst_port": "80",
        }

        text = slim.residual_text(row, dataset="CADETS_E3", max_tokens_per_node=8)

        self.assertIn("event_connect", text.split())
        self.assertNotIn("send", text.split())

    def test_theia_residual_uses_raw_event_action_with_fixed_netflow(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        row = {
            "src_kind": "process",
            "dst_kind": "netflow",
            "object_type": "netflow",
            "action": "EVENT_SENDMSG",
            "src_process_path": "/usr/bin/firefox",
            "src_process_cmd": "firefox",
            "dst_addr": "0.0.0.0",
            "dst_port": "0",
        }

        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            max_tokens_per_node=8,
            theia_netflow_policy="fixed",
        )

        self.assertEqual(text, "process browser firefox event_sendmsg netflow")

    def test_row_fields_use_raw_action_for_nll_and_action_id(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        row = {
            "src_idx": 1,
            "dst_idx": 2,
            "src_kind": "process",
            "dst_kind": "netflow",
            "object_type": "netflow",
            "action": "EVENT_SENDTO",
            "src_process_cmd": "nginx",
            "dst_addr": "61.167.39.128",
            "dst_port": "80",
        }

        fields = slim.row_fields(row, 8, dataset="CADETS_E3")

        self.assertEqual(fields["action"], "event_sendto")
        self.assertEqual(fields["action_id"], slim.raw_action_id("EVENT_SENDTO"))
        self.assertEqual(fields["action_given_src"][1], "event_sendto")
        self.assertEqual(fields["dst_given_src_action"][1], "event_sendto")

    def test_residual_semantic_examples_are_label_free_and_group_limited(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import (
            _collect_residual_semantic_examples,
        )

        rows = [
            {
                "event_index": index,
                "timestamp_ns": index,
                "src_idx": 1,
                "dst_idx": 10 + index,
                "src_kind": "process",
                "dst_kind": "file",
                "object_type": "file",
                "action": "EVENT_READ",
                "src_process_cmd": "firefox",
                "dst_file_path": f"/tmp/{index}.log",
                "label": "malicious",
            }
            for index in range(7)
        ]
        rows.append(
            {
                "event_index": 100,
                "timestamp_ns": 100,
                "src_idx": 1,
                "dst_idx": 200,
                "src_kind": "process",
                "dst_kind": "netflow",
                "object_type": "netflow",
                "action": "EVENT_SENDTO",
                "src_process_cmd": "firefox",
                "dst_addr": "128.55.12.10",
                "dst_port": "80",
                "label": "malicious",
            },
        )

        examples = _collect_residual_semantic_examples(
            rows,
            SlimConfig(dataset="CADETS_E3", latent_dim=8),
            None,
            per_group=5,
        )

        self.assertEqual(len(examples["process_file"]), 5)
        self.assertEqual(len(examples["process_netflow"]), 1)
        self.assertNotIn("label", examples["process_file"][0])
        self.assertIn("event_read", examples["process_file"][0]["residual_text"])
        self.assertIn("hash_tokens", examples["process_file"][0])

    def test_abnormal_pair_audit_rows_require_both_nodes_in_gt(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _malicious_pair_audit_row

        config = SlimConfig(dataset="CADETS_E3", latent_dim=8)
        bad_pair = {
            "event_index": 1,
            "timestamp_ns": 1,
            "src_idx": 11,
            "dst_idx": 22,
            "src_kind": "process",
            "dst_kind": "file",
            "object_type": "file",
            "action": "EVENT_WRITE",
            "src_process_cmd": "sshd",
            "dst_file_path": "/var/log/auth.log",
            "label": 2,
        }
        mixed_pair = dict(bad_pair, event_index=2, dst_idx=33)

        self.assertIsNone(_malicious_pair_audit_row(mixed_pair, {11, 22}, config, None))
        audit_row = _malicious_pair_audit_row(bad_pair, {11, 22}, config, None)

        assert audit_row is not None
        self.assertEqual(audit_row["event_label"], "malicious")
        self.assertEqual(audit_row["both_nodes_abnormal"], True)
        self.assertIn("event_write", audit_row["residual_text"])
        self.assertIn("hash_tokens", audit_row)
        self.assertIn("token_projection", audit_row)

    def test_theia_postgres_and_run_files_are_not_file_other(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        pg_row = {
            "action": "EVENT_OPEN",
            "object_type": "file",
            "src_kind": "process",
            "dst_kind": "file",
            "src_process_cmd": "postgres: autovacuum launcher process",
            "src_process_path": "/usr/lib/postgresql/9.1/bin/postgres",
            "dst_file_path": "/var/lib/postgresql/9.1/main/pg_stat_tmp/pgstat.stat",
        }
        run_row = dict(
            pg_row,
            src_process_cmd="/usr/bin/python /usr/sbin/aptd",
            src_process_path="/usr/bin/python",
            dst_file_path="/run/utmp",
        )

        pg_text = slim.residual_text(
            pg_row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )
        pg_fields = slim.row_fields(
            pg_row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
        )
        run_text = slim.residual_text(
            run_row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(pg_fields["dst_role"], "file|linux|database_state_file")
        self.assertEqual(
            pg_text,
            "process database_process postgres event_open file database_state_file postgres_stat_tmp",
        )
        self.assertEqual(run_text, "process interpreter python event_open file runtime_state_file run_utmp")
        self.assertNotIn("file_other", pg_text)
        self.assertNotIn("file_other", run_text)

    def test_theia_swapper_boot_process_is_kernel_thread_not_process_other_zero(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_BOOT",
            "object_type": "process",
            "src_kind": "process",
            "dst_kind": "process",
            "src_process_cmd": "N/A",
            "dst_process_cmd": "N/A",
            "src_process_path": "0",
            "dst_process_path": "0",
            "src_summary": "EXE_num DIR_swapper ARG_a",
            "dst_summary": "EXE_num DIR_swapper ARG_a",
        }

        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(text, "process kernel_thread swapper event_boot process kernel_thread swapper")
        self.assertNotIn("process_other", text)
        self.assertNotIn(" 0", text)

    def test_cadets_netflow_semantics_handle_ipv6_and_exact_ip_identity(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CADETS_E3": "freebsd"},
        )
        loopback = {
            "action": "EVENT_SENDTO",
            "object_type": "netflow",
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_cmd": "wget",
            "dst_addr": "::1",
            "dst_port": "1",
        }
        public = dict(loopback, dst_addr="2001:db8::1", dst_port="443")

        loopback_fields = slim.row_fields(
            loopback,
            max_tokens_per_node=8,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
        )
        loopback_text = slim.residual_text(
            loopback,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )
        public_fields = slim.row_fields(
            public,
            max_tokens_per_node=8,
            dataset="CADETS_E3",
            process_semantic_config=process_cfg,
        )

        self.assertEqual(loopback_fields["dst_role"], "net|ip_loopback|port_system")
        self.assertEqual(
            loopback_text,
            "process network_client wget event_sendto netflow ip_loopback __1",
        )
        self.assertEqual(public_fields["dst_role"], "net|ip_public_or_external|port_system")
        self.assertNotIn("port_system", loopback_text)

    def test_row_fields_uses_v2_coarse_process_nll_without_exact_identity(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v2_coarse_nll",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "netflow",
            "src_idx": 10,
            "dst_idx": 20,
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_path": "/home/admin/Downloads/firefox/firefox",
            "src_process_cmd": "firefox -intPrefs noisy",
            "dst_addr": "128.55.12.10",
            "dst_port": "80",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
        )
        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["src_role"], "process|browser_like")
        self.assertNotIn("firefox", fields["src_role"])
        self.assertIn("process browser firefox", text)

    def test_row_fields_uses_v3_process_kind_nll_and_keeps_residual_identity(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v3_process_kind_nll",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "netflow",
            "src_idx": 10,
            "dst_idx": 20,
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_path": "/home/admin/Downloads/firefox/firefox",
            "src_process_cmd": "firefox -intPrefs noisy",
            "dst_addr": "128.55.12.10",
            "dst_port": "80",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
        )
        text = slim.residual_text(
            row,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(fields["src_role"], "process")
        self.assertEqual(fields["dst_role"], "net|ip_internal_env|port_system")
        self.assertIn("process browser firefox", text)
        self.assertIn("netflow ip_internal_env 128_55_12_10", text)

    def test_row_fields_uses_process_semantics_v1_for_destination_process(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "file",
            "src_idx": 10,
            "dst_idx": 20,
            "src_kind": "file",
            "dst_kind": "process",
            "dst_process_path": "/usr/lib/postgresql/9.1/bin/postgres",
            "dst_process_cmd": "postgres -D noisy",
        }

        fields = slim.row_fields(
            row,
            max_tokens_per_node=8,
            dataset="THEIA_E3",
            process_semantic_config=process_cfg,
        )

        self.assertEqual(fields["dst_role"], "process|linux|database_process")
        self.assertNotIn("postgres -D", fields["dst_role"])

    def test_residual_text_uses_process_semantics_v1_for_process_nodes(self) -> None:
        from scripts.tflr_light import causal_semantics_slim as slim

        process_cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )
        row = {
            "action": "EVENT_SENDMSG",
            "object_type": "netflow",
            "src_kind": "process",
            "dst_kind": "netflow",
            "src_process_path": "",
            "src_process_cmd": "com.android.inputmethod.latin",
            "dst_addr": "128.55.12.167",
            "dst_port": "80",
        }

        text = slim.residual_text(
            row,
            dataset="CLEARSCOPE_E3",
            process_semantic_config=process_cfg,
            max_tokens_per_node=8,
        )

        self.assertIn("process com_android inputmethod_latin", text)
        self.assertNotIn("com.android.inputmethod.latin", text)

    def test_enrich_row_with_netflow_adds_exact_destination_only_for_netflow(self) -> None:
        row = enrich_row_with_netflow(
            {"dst_idx": 7, "dst_kind": "netflow", "object_type": "netflow"},
            {7: {"dst_addr": "203.0.113.10", "dst_port": "4444"}},
        )

        self.assertEqual(row["dst_addr"], "203.0.113.10")
        self.assertEqual(row["dst_port"], "4444")

        file_row = enrich_row_with_netflow(
            {"dst_idx": 8, "dst_kind": "file", "object_type": "file"},
            {8: {"dst_addr": "203.0.113.10", "dst_port": "4444"}},
        )
        self.assertEqual(file_row["dst_addr"], "")
        self.assertEqual(file_row["dst_port"], "")

    def test_ground_truth_rows_are_mapped_readonly_without_side_effect_payload(self) -> None:
        indices = _ground_truth_indices_from_rows(
            [
                ["uuid", "info", "old_index"],
                ["uuid-a", "attack", "7"],
                ["uuid-b", "attack", "9"],
                ["uuid-c", "attack", ""],
            ],
            {"uuid-a": 101, "uuid-c": 103},
        )

        self.assertEqual(indices, {101, 9, 103})

    def test_parser_accepts_auto_cache_mode_and_cache_dir(self) -> None:
        args = parse_args(["--precompute_cache_mode", "auto", "--precompute_cache_dir", "cache"])

        self.assertEqual(args.precompute_cache_mode, "auto")
        self.assertEqual(args.precompute_cache_dir, "cache")

    def test_parser_accepts_force_cache_mode(self) -> None:
        args = parse_args(["--precompute_cache_mode", "force"])

        self.assertEqual(args.precompute_cache_mode, "force")

    def test_force_cache_mode_writes_base_cache_without_reading(self) -> None:
        from scripts.tflr_light.causal_semantics_slim import _cache_mode_writes_base_cache

        self.assertFalse(_cache_mode_writes_base_cache("off"))
        self.assertFalse(_cache_mode_writes_base_cache("read"))
        self.assertTrue(_cache_mode_writes_base_cache("write"))
        self.assertTrue(_cache_mode_writes_base_cache("auto"))
        self.assertTrue(_cache_mode_writes_base_cache("force"))

    def test_parser_accepts_performance_and_ablation_options(self) -> None:
        args = parse_args(
            [
                "--progress_interval_events",
                "1000",
                "--db_stream_mode",
                "temp_table",
                "--event_score_mode",
                "sem_only",
                "--event_threshold_mode",
                "quantile",
                "--event_threshold_quantile",
                "0.99",
                "--semantic_embedding_method",
                "doc2vec",
                "--doc2vec_epochs",
                "3",
                "--doc2vec_workers",
                "1",
                "--doc2vec_infer_epochs",
                "4",
                "--sspm_global_context_mode",
                "no_global",
                "--state_memory_mode",
                "bounded",
                "--max_exact_states",
                "100",
                "--min_inactive_events",
                "50",
                "--prototype_count",
                "16",
                "--node_pool_score_mode",
                "pool_base_adaptive_assoc_chain",
                "--node_pool_topk_values",
                "100,500,1000",
                "--slim_split_override",
            ],
        )

        self.assertEqual(args.progress_interval_events, 1000)
        self.assertEqual(args.db_stream_mode, "temp_table")
        self.assertEqual(args.event_score_mode, "sem_only")
        self.assertEqual(args.event_threshold_mode, "quantile")
        self.assertEqual(args.event_threshold_quantile, 0.99)
        self.assertEqual(args.semantic_embedding_method, "doc2vec")
        self.assertEqual(args.doc2vec_epochs, 3)
        self.assertEqual(args.doc2vec_workers, 1)
        self.assertEqual(args.doc2vec_infer_epochs, 4)
        self.assertEqual(args.sspm_global_context_mode, "no_global")
        self.assertEqual(args.state_memory_mode, "bounded")
        self.assertEqual(args.max_exact_states, 100)
        self.assertEqual(args.min_inactive_events, 50)
        self.assertEqual(args.prototype_count, 16)
        self.assertEqual(args.node_pool_score_mode, "pool_base_adaptive_assoc_chain")
        self.assertEqual(args.node_pool_topk_values, "100,500,1000")
        self.assertTrue(args.slim_split_override)

    def test_parser_accepts_process_semantic_options(self) -> None:
        args = parse_args(
            [
                "--process_semantics_config",
                "configs/custom_process_semantics.yaml",
                "--process_semantic_audit",
                "--write_legacy_eval_alias",
                "--verbose",
            ],
        )

        self.assertEqual(
            args.process_semantics_config,
            "configs/custom_process_semantics.yaml",
        )
        self.assertTrue(args.process_semantic_audit)
        self.assertTrue(args.write_legacy_eval_alias)
        self.assertTrue(args.verbose)

    def test_e3_runners_forward_profiling_mode_and_truthy_boolean_options(self) -> None:
        runners = [
            "scripts/run/run_causal_semantics_slim_e3_1p2m.sh",
            "scripts/run/run_causal_semantics_slim_e3_full.sh",
        ]
        env_overrides = {
            "MAX_TRAIN_EVENTS": "11",
            "MAX_REF_EVENTS": "12",
            "MAX_TEST_EVENTS": "13",
            "EXPECTED_EVENT_ALERT_BUDGET": "14",
            "EXPECTED_ALERT_HORIZON_EVENTS": "15",
            "PROGRESS_INTERVAL_EVENTS": "16",
            "DB_STREAM_MODE": "python_lookup",
            "SLIM_SPLIT_OVERRIDE": "true",
            "PRECOMPUTE_CACHE_DIR": "/tmp/unit-cache",
            "PRECOMPUTE_CACHE_MODE": "read",
            "EVENT_SCORE_MODE": "sem_only",
            "EVENT_THRESHOLD_MODE": "quantile",
            "EVENT_THRESHOLD_QUANTILE": "0.99",
            "NODE_POOL_SCORE_MODE": "base_conf_chain",
            "NODE_POOL_TOPK_VALUES": "7,9",
            "COMPAT_IN_MEMORY_OUTPUTS": "yes",
            "PROCESS_SEMANTICS_CONFIG": "configs/unit_process_semantics.yaml",
            "PROCESS_SEMANTIC_AUDIT": "true",
            "WRITE_LEGACY_EVAL_ALIAS": "true",
            "VERBOSE": "true",
        }

        for runner in runners:
            with self.subTest(runner=runner):
                args = self._run_runner_with_stub(runner, env_overrides)

                self.assertTrue(args[0].endswith("scripts/tflr_light/causal_semantics_slim.py"))
                self.assertRunnerArg(args, "--dataset", "CLEARSCOPE_E3")
                self.assertRunnerArg(args, "--out_tag", "CLEARSCOPE_E3_UNIT")
                self.assertRunnerArg(args, "--max_train_events", "11")
                self.assertRunnerArg(args, "--max_ref_events", "12")
                self.assertRunnerArg(args, "--max_test_events", "13")
                self.assertRunnerArg(args, "--expected_event_alert_budget", "14")
                self.assertRunnerArg(args, "--expected_alert_horizon_events", "15")
                self.assertRunnerArg(args, "--progress_interval_events", "16")
                self.assertRunnerArg(args, "--db_stream_mode", "python_lookup")
                self.assertRunnerArg(args, "--precompute_cache_dir", "/tmp/unit-cache")
                self.assertRunnerArg(args, "--precompute_cache_mode", "read")
                self.assertRunnerArg(args, "--event_score_mode", "sem_only")
                self.assertRunnerArg(args, "--event_threshold_mode", "quantile")
                self.assertRunnerArg(args, "--event_threshold_quantile", "0.99")
                self.assertRunnerArg(args, "--node_pool_score_mode", "base_conf_chain")
                self.assertRunnerArg(args, "--node_pool_topk_values", "7,9")
                self.assertRunnerArg(
                    args,
                    "--process_semantics_config",
                    "configs/unit_process_semantics.yaml",
                )
                self.assertIn("--slim_split_override", args)
                self.assertIn("--compat_in_memory_outputs", args)
                self.assertIn("--process_semantic_audit", args)
                self.assertIn("--write_legacy_eval_alias", args)
                self.assertIn("--verbose", args)

    def test_e3_runner_boolean_options_are_omitted_when_env_is_false(self) -> None:
        args = self._run_runner_with_stub(
            "scripts/run/run_causal_semantics_slim_e3_1p2m.sh",
            {
                "SLIM_SPLIT_OVERRIDE": "0",
                "COMPAT_IN_MEMORY_OUTPUTS": "false",
                "PROCESS_SEMANTIC_AUDIT": "0",
                "WRITE_LEGACY_EVAL_ALIAS": "false",
                "VERBOSE": "no",
            },
        )

        self.assertRunnerArg(args, "--event_score_mode", "sem_res")
        self.assertRunnerArg(args, "--event_threshold_mode", "budget")
        self.assertRunnerArg(args, "--node_pool_score_mode", "base_conf")
        self.assertRunnerArg(args, "--progress_interval_events", "100000")
        self.assertRunnerArg(args, "--process_semantics_config", "configs/process_semantics.yaml")
        self.assertNotIn("--slim_split_override", args)
        self.assertNotIn("--compat_in_memory_outputs", args)
        self.assertNotIn("--process_semantic_audit", args)
        self.assertNotIn("--write_legacy_eval_alias", args)
        self.assertNotIn("--verbose", args)

    def test_res_only_hash_1p2m_runner_uses_requested_defaults(self) -> None:
        args = self._run_runner_with_stub(
            "scripts/run/run_causal_semantics_slim_res_only_hash_1p2m.sh",
            {"DATASETS": "CADETS_E3"},
        )

        self.assertRunnerArg(args, "--dataset", "CADETS_E3")
        self.assertRunnerArg(args, "--max_test_events", "1200000")
        self.assertRunnerArg(args, "--latent_dim", "64")
        self.assertRunnerArg(args, "--rank", "8")
        self.assertRunnerArg(args, "--event_score_mode", "res_only")
        self.assertRunnerArg(args, "--semantic_embedding_method", "hash_sketch")
        self.assertRunnerArg(args, "--sspm_context_mode", "no_action")
        self.assertRunnerArg(args, "--out_tag", "CADETS_E3_UNIT")

    def test_serial_runners_continue_but_return_nonzero_when_stop_on_fail_zero(self) -> None:
        runners = (
            "scripts/run/run_causal_semantics_slim_e3_1p2m.sh",
            "scripts/run/run_causal_semantics_slim_e3_full.sh",
            "scripts/run/run_causal_semantics_slim_process_semantics_e3_1p2m.sh",
        )
        for runner in runners:
            with self.subTest(runner=runner):
                process = self._run_serial_runner_process_with_stub(
                    runner,
                    {},
                    stub_exit_code=42,
                )

                self.assertNotEqual(process.returncode, 0)
                self.assertIn("CADETS_E3", process.stdout)

    def test_serial_runners_return_nonzero_on_tee_failure(self) -> None:
        runners = (
            "scripts/run/run_causal_semantics_slim_e3_1p2m.sh",
            "scripts/run/run_causal_semantics_slim_e3_full.sh",
            "scripts/run/run_causal_semantics_slim_process_semantics_e3_1p2m.sh",
        )
        for runner in runners:
            with self.subTest(runner=runner):
                process = self._run_serial_runner_process_with_stub(
                    runner,
                    {"DATASETS": "CLEARSCOPE_E3"},
                    log_path_dirs=("CLEARSCOPE_E3_UNIT",),
                )

                self.assertNotEqual(process.returncode, 0)

    def test_process_semantics_runner_uses_process_defaults_and_audit(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        runner = (
            repo_root
            / "scripts/run/run_causal_semantics_slim_process_semantics_e3_1p2m.sh"
        )
        content = runner.read_text(encoding="utf-8")

        self.assertIn(
            "CAUSAL_SEMANTICS_SLIM_PROCESS_SEMANTICS_V1_BUDGET1000_1P2M",
            content,
        )
        self.assertIn("CLAD_DB_PASSWORD:?", content)
        self.assertEqual(_clad_db_password_secret_violations(content), [])

        args = self._run_runner_with_stub(
            "scripts/run/run_causal_semantics_slim_process_semantics_e3_1p2m.sh",
            {},
        )

        self.assertTrue(args[0].endswith("scripts/tflr_light/causal_semantics_slim.py"))
        self.assertRunnerArg(args, "--dataset", "CLEARSCOPE_E3")
        self.assertRunnerArg(args, "--out_tag", "CLEARSCOPE_E3_UNIT")
        self.assertRunnerArg(args, "--max_test_events", "1200000")
        self.assertRunnerArg(args, "--precompute_cache_mode", "auto")
        self.assertRunnerArg(
            args,
            "--process_semantics_config",
            "configs/process_semantics.yaml",
        )
        self.assertIn("--process_semantic_audit", args)
        self.assertIn("--slim_split_override", args)
        self.assertIn("--print_summary", args)

    def test_cache_equivalence_runner_has_expected_tags_and_checks(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        runner = repo_root / "scripts/run/run_causal_semantics_slim_cache_equiv_smoke.sh"

        content = runner.read_text(encoding="utf-8")

        for tag in ("CACHE_OFF_EQUIV", "CACHE_FORCE_EQUIV", "CACHE_HIT_EQUIV"):
            with self.subTest(tag=tag):
                self.assertIn(tag, content)
        self.assertIn("raw_csv_digest", content)
        self.assertIn("online_confirmed_event_alerts.raw.csv", content)
        self.assertIn("final_node_pool_alerts.raw.csv", content)
        self.assertIn("validation_event_score_summary", content)
        self.assertIn("event_threshold", content)
        self.assertIn("primary_online_metrics", content)
        self.assertNotIn("event_primary", content)
        self.assertNotIn("node_primary", content)
        self.assertIn("--process_semantics_config", content)
        self.assertIn("CLAD_DB_PASSWORD:?", content)
        self.assertEqual(_clad_db_password_secret_violations(content), [])

    def test_ablation_runner_has_valid_bash_syntax(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        runner = repo_root / "scripts/run/run_causal_semantics_slim_ablation_e3_1p2m.sh"

        subprocess.run(["bash", "-n", str(runner)], cwd=repo_root, check=True)

    def test_ablation_runner_requires_db_password_without_default(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        runner = repo_root / "scripts/run/run_causal_semantics_slim_ablation_e3_1p2m.sh"

        content = runner.read_text(encoding="utf-8")

        self.assertIn("CLAD_DB_PASSWORD:?", content)
        self.assertEqual(_clad_db_password_secret_violations(content), [])

    def test_ablation_runner_uses_default_cartesian_modes_and_safe_defaults(self) -> None:
        calls = self._run_ablation_runner_with_stub({})

        expected_datasets = ["CLEARSCOPE_E3", "CADETS_E3", "THEIA_E3"]
        expected_event_modes = ["sem_only", "res_only", "sem_res"]
        expected_node_modes = ["base", "base_conf", "base_conf_repeat", "base_conf_chain"]
        expected_triplets = [
            (dataset, event_mode, node_mode, "budget")
            for dataset in expected_datasets
            for event_mode in expected_event_modes
            for node_mode in expected_node_modes
        ]
        actual_triplets = [
            (
                args[args.index("--dataset") + 1],
                args[args.index("--event_score_mode") + 1],
                args[args.index("--node_pool_score_mode") + 1],
                args[args.index("--event_threshold_mode") + 1],
            )
            for args in calls
        ]

        self.assertEqual(actual_triplets, expected_triplets)
        self.assertEqual(len(calls), 36)

        first_args = calls[0]
        first_out_tag = (
            "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_only_base_budget_BUDGET1000_1P2M"
        )
        self.assertTrue(first_args[0].endswith("scripts/tflr_light/causal_semantics_slim.py"))
        self.assertRunnerArg(first_args, "--out_tag", first_out_tag)
        self.assertRunnerArg(first_args, "--max_test_events", "1200000")
        self.assertRunnerArg(first_args, "--expected_event_alert_budget", "1000")
        self.assertRunnerArg(first_args, "--expected_alert_horizon_events", "1200000")
        self.assertRunnerArg(first_args, "--event_threshold_mode", "budget")
        self.assertRunnerArg(first_args, "--event_threshold_quantile", "0.999")
        self.assertRunnerArg(first_args, "--progress_interval_events", "100000")
        self.assertRunnerArg(first_args, "--db_stream_mode", "auto")
        self.assertRunnerArg(first_args, "--precompute_cache_mode", "auto")
        self.assertRunnerArg(
            first_args,
            "--node_pool_topk_values",
            "100,200,500,1000,1500,3000,5000,10000,20000,30000",
        )
        self.assertIn("--slim_split_override", first_args)
        self.assertNotIn("--compat_in_memory_outputs", first_args)
        self.assertIn("--print_summary", first_args)

    def test_ablation_runner_forwards_env_overrides_and_boolean_options(self) -> None:
        calls = self._run_ablation_runner_with_stub(
            {
                "DATASETS": "CADETS_E3",
                "EVENT_SCORE_MODES": "res_only",
                "NODE_POOL_SCORE_MODES": "base_conf_chain",
                "FETCH_SIZE": "17",
                "MAX_TRAIN_EVENTS": "18",
                "MAX_REF_EVENTS": "19",
                "MAX_TEST_EVENTS": "20",
                "EXPECTED_EVENT_ALERT_BUDGET": "21",
                "EXPECTED_ALERT_HORIZON_EVENTS": "22",
                "PROGRESS_INTERVAL_EVENTS": "23",
                "DB_STREAM_MODE": "python_lookup",
                "PRECOMPUTE_CACHE_MODE": "read",
                "PRECOMPUTE_CACHE_DIR": "/tmp/ablation-cache",
                "EVENT_THRESHOLD_MODES": "budget quantile",
                "EVENT_THRESHOLD_QUANTILE": "0.995",
                "NODE_POOL_TOPK_VALUES": "5,10",
                "SLIM_SPLIT_OVERRIDE": "0",
                "COMPAT_IN_MEMORY_OUTPUTS": "true",
                "PROCESS_SEMANTICS_CONFIG": "configs/unit_ablation_process.yaml",
                "PROCESS_SEMANTIC_AUDIT": "true",
                "WRITE_LEGACY_EVAL_ALIAS": "true",
                "VERBOSE": "true",
            },
        )

        self.assertEqual(len(calls), 2)
        args = calls[0]
        self.assertRunnerArg(args, "--dataset", "CADETS_E3")
        self.assertRunnerArg(
            args,
            "--out_tag",
            "CADETS_E3_CAUSAL_SEMANTICS_SLIM_res_only_base_conf_chain_budget_BUDGET1000_1P2M",
        )
        self.assertRunnerArg(args, "--fetch_size", "17")
        self.assertRunnerArg(args, "--max_train_events", "18")
        self.assertRunnerArg(args, "--max_ref_events", "19")
        self.assertRunnerArg(args, "--max_test_events", "20")
        self.assertRunnerArg(args, "--expected_event_alert_budget", "21")
        self.assertRunnerArg(args, "--expected_alert_horizon_events", "22")
        self.assertRunnerArg(args, "--progress_interval_events", "23")
        self.assertRunnerArg(args, "--db_stream_mode", "python_lookup")
        self.assertRunnerArg(args, "--precompute_cache_mode", "read")
        self.assertRunnerArg(args, "--precompute_cache_dir", "/tmp/ablation-cache")
        self.assertRunnerArg(args, "--event_score_mode", "res_only")
        self.assertRunnerArg(args, "--event_threshold_mode", "budget")
        self.assertRunnerArg(args, "--event_threshold_quantile", "0.995")
        self.assertRunnerArg(args, "--node_pool_score_mode", "base_conf_chain")
        self.assertRunnerArg(args, "--node_pool_topk_values", "5,10")
        self.assertRunnerArg(
            args,
            "--process_semantics_config",
            "configs/unit_ablation_process.yaml",
        )
        self.assertNotIn("--slim_split_override", args)
        self.assertIn("--compat_in_memory_outputs", args)
        self.assertIn("--process_semantic_audit", args)
        self.assertIn("--write_legacy_eval_alias", args)
        self.assertIn("--verbose", args)

    def test_ablation_runner_skip_existing_checks_eval_json(self) -> None:
        skipped_out_tag = (
            "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_only_base_budget_BUDGET1000_1P2M"
        )
        calls = self._run_ablation_runner_with_stub(
            {
                "DATASETS": "CLEARSCOPE_E3",
                "EVENT_SCORE_MODES": "sem_only res_only",
                "NODE_POOL_SCORE_MODES": "base",
                "SKIP_EXISTING": "1",
            },
            existing_tags=(skipped_out_tag,),
        )

        main_calls = self.mainRunnerCalls(calls)
        self.assertEqual(len(main_calls), 1)
        self.assertRunnerArg(main_calls[0], "--event_score_mode", "res_only")
        self.assertRunnerArg(main_calls[0], "--node_pool_score_mode", "base")

    def test_ablation_runner_invalid_eval_json_is_not_skipped(self) -> None:
        out_tag = "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_only_base_budget_BUDGET1000_1P2M"
        calls = self._run_ablation_runner_with_stub(
            {
                "DATASETS": "CLEARSCOPE_E3",
                "EVENT_SCORE_MODES": "sem_only",
                "NODE_POOL_SCORE_MODES": "base",
                "SKIP_EXISTING": "1",
            },
            existing_eval_contents={out_tag: "{truncated\n"},
        )

        main_calls = self.mainRunnerCalls(calls)
        self.assertEqual(len(main_calls), 1)
        self.assertRunnerArg(main_calls[0], "--out_tag", out_tag)

    def test_ablation_runner_stop_on_fail_zero_continues_but_returns_nonzero(self) -> None:
        process, calls = self._run_ablation_runner_process_with_stub(
            {
                "DATASETS": "CLEARSCOPE_E3",
                "EVENT_SCORE_MODES": "sem_only res_only",
                "NODE_POOL_SCORE_MODES": "base",
                "STOP_ON_FAIL": "0",
            },
            stub_exit_code=42,
        )

        main_calls = self.mainRunnerCalls(calls)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(main_calls), 2)
        self.assertRunnerArg(main_calls[0], "--event_score_mode", "sem_only")
        self.assertRunnerArg(main_calls[1], "--event_score_mode", "res_only")

    def test_ablation_runner_tee_failure_returns_nonzero(self) -> None:
        out_tag = "CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_sem_only_base_budget_BUDGET1000_1P2M"
        process, calls = self._run_ablation_runner_process_with_stub(
            {
                "DATASETS": "CLEARSCOPE_E3",
                "EVENT_SCORE_MODES": "sem_only",
                "NODE_POOL_SCORE_MODES": "base",
            },
            log_path_dirs=(out_tag,),
        )

        main_calls = self.mainRunnerCalls(calls)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(main_calls), 1)
        self.assertIn("tee", process.stderr)

    def test_db_smoke_runner_forwards_profiling_and_mode_options(self) -> None:
        args = self._run_runner_with_stub(
            "scripts/run/run_causal_semantics_slim_smoke.sh",
            {
                "SMOKE_MODE": "db",
                "OUT_TAG": "UNIT_SMOKE",
                "PROGRESS_INTERVAL_EVENTS": "17",
                "DB_STREAM_MODE": "python_lookup",
                "SLIM_SPLIT_OVERRIDE": "on",
                "PRECOMPUTE_CACHE_DIR": "/tmp/unit-smoke-cache",
                "PRECOMPUTE_CACHE_MODE": "write",
                "EVENT_SCORE_MODE": "res_only",
                "NODE_POOL_SCORE_MODE": "base",
                "NODE_POOL_TOPK_VALUES": "3,5",
                "COMPAT_IN_MEMORY_OUTPUTS": "true",
                "PROCESS_SEMANTICS_CONFIG": "configs/unit_smoke_process.yaml",
                "PROCESS_SEMANTIC_AUDIT": "true",
                "WRITE_LEGACY_EVAL_ALIAS": "true",
                "VERBOSE": "true",
            },
        )

        self.assertRunnerArg(args, "--out_tag", "CLEARSCOPE_E3_UNIT_SMOKE")
        self.assertRunnerArg(args, "--progress_interval_events", "17")
        self.assertRunnerArg(args, "--db_stream_mode", "python_lookup")
        self.assertRunnerArg(args, "--precompute_cache_dir", "/tmp/unit-smoke-cache")
        self.assertRunnerArg(args, "--precompute_cache_mode", "write")
        self.assertRunnerArg(args, "--event_score_mode", "res_only")
        self.assertRunnerArg(args, "--node_pool_score_mode", "base")
        self.assertRunnerArg(args, "--node_pool_topk_values", "3,5")
        self.assertRunnerArg(
            args,
            "--process_semantics_config",
            "configs/unit_smoke_process.yaml",
        )
        self.assertIn("--slim_split_override", args)
        self.assertIn("--compat_in_memory_outputs", args)
        self.assertIn("--process_semantic_audit", args)
        self.assertIn("--write_legacy_eval_alias", args)
        self.assertIn("--verbose", args)

    def test_db_smoke_runner_uses_smoke_scale_defaults(self) -> None:
        args = self._run_runner_with_stub(
            "scripts/run/run_causal_semantics_slim_smoke.sh",
            {"SMOKE_MODE": "db"},
        )

        self.assertRunnerArg(args, "--progress_interval_events", "1000")
        self.assertRunnerArg(args, "--node_pool_topk_values", "100,500,1000,3000")

    def test_event_label_helpers_treat_int_and_string_attack_labels_as_correct(self) -> None:
        alerts = [{"event_index": 1}, {"event_index": 2}, {"event_index": 3}]
        labels = {1: 0, 2: 1, 3: "2"}

        evaluated = _attach_event_labels(alerts, labels)
        metrics = _event_metrics(alerts, labels)

        self.assertEqual([row["is_correct_event_alert"] for row in evaluated], [False, True, True])
        self.assertEqual(metrics["tp"], 2)
        self.assertEqual(metrics["fp"], 1)

    def test_confirm_pending_deque_removes_expired_alerts(self) -> None:
        from collections import deque
        from scripts.tflr_light.causal_semantics_slim import _confirmed_alerts_deque

        pending = deque(
            [
                {"event_index": 1, "stream_pos": 1, "timestamp_ns": 1_000},
                {"event_index": 2, "stream_pos": 9, "timestamp_ns": 9_000},
            ],
        )
        row = {"timestamp_ns": 10_000}

        confirmed = _confirmed_alerts_deque(
            pending,
            row,
            stream_pos=10,
            window_events=5,
            window_seconds=1.0,
        )

        self.assertEqual([item["event_index"] for item in confirmed], [2])
        self.assertEqual(len(pending), 0)

    def test_confirm_pending_deque_removes_time_expired_alerts(self) -> None:
        from collections import deque
        from scripts.tflr_light.causal_semantics_slim import _confirmed_alerts_deque

        pending = deque(
            [
                {
                    "event_index": 1,
                    "stream_pos": 8,
                    "timestamp_ns": 1_000_000_000,
                },
            ],
        )
        row = {"timestamp_ns": 2_000_000_000}

        confirmed = _confirmed_alerts_deque(
            pending,
            row,
            stream_pos=9,
            window_events=5,
            window_seconds=0.5,
        )

        self.assertEqual(confirmed, [])
        self.assertEqual(len(pending), 0)

    def test_synthetic_smoke_cli_writes_label_safe_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_tag = "UNIT_SYNTHETIC"
            command = [
                sys.executable,
                "scripts/tflr_light/causal_semantics_slim.py",
                "--synthetic_smoke",
                "--result_root",
                tmpdir,
                "--out_tag",
                out_tag,
                "--print_summary",
            ]

            completed = subprocess.run(
                command,
                cwd=Path(__file__).resolve().parents[1],
                check=True,
                text=True,
                capture_output=True,
            )

            output_dir = Path(tmpdir) / out_tag
            expected_files = [
                "online_event_alerts.raw.csv",
                "online_event_alerts.csv",
                "online_confirmed_event_alerts.raw.csv",
                "online_confirmed_event_alerts.csv",
                "node_pool_checkpoints.raw.csv",
                "node_pool_checkpoints.csv",
                "final_node_pool_alerts.raw.csv",
                "final_node_pool_alerts.csv",
                "eval_causal_semantics_slim.json",
                "profiling.csv",
            ]
            for filename in expected_files:
                with self.subTest(filename=filename):
                    self.assertTrue((output_dir / filename).exists())

            forbidden_outputs = [
                "causal_semantics_ranked.csv",
                "causal_semantics_top_events.csv",
                "online_event_score_trace.csv",
                "eval_causal_semantics.json",
                "profiling_events.csv",
            ]
            for filename in forbidden_outputs:
                with self.subTest(filename=filename):
                    self.assertFalse((output_dir / filename).exists())

            for filename in [
                "online_event_alerts.raw.csv",
                "online_confirmed_event_alerts.raw.csv",
                "node_pool_checkpoints.raw.csv",
                "final_node_pool_alerts.raw.csv",
            ]:
                with self.subTest(raw_file=filename):
                    with (output_dir / filename).open(newline="", encoding="utf-8") as handle:
                        reader = csv.DictReader(handle)
                        fieldnames = set(reader.fieldnames or [])
                    self.assertTrue({"event_label", "node_label", "label"}.isdisjoint(fieldnames))
                    self.assertFalse(any(name.startswith("is_correct") for name in fieldnames))

            with (output_dir / "online_confirmed_event_alerts.raw.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                confirmed_raw_reader = csv.DictReader(handle)
                self.assertIn("confirmed_stream_pos", confirmed_raw_reader.fieldnames or [])

            with (output_dir / "online_confirmed_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                confirmed_eval_reader = csv.DictReader(handle)
                confirmed_eval_fields = confirmed_eval_reader.fieldnames or []
                self.assertIn("confirmed_stream_pos", confirmed_eval_fields)
                self.assertIn("event_label", confirmed_eval_fields)

            with (output_dir / "online_event_alerts.csv").open(
                newline="",
                encoding="utf-8",
            ) as handle:
                rows = list(csv.DictReader(handle))
            self.assertTrue(rows)
            self.assertIn("event_label", rows[0])
            self.assertIn("is_correct_event_alert", rows[0])
            self.assertTrue({row["event_label"] for row in rows} & {"suspicious", "malicious"})

            eval_path = output_dir / "eval_causal_semantics_slim.json"
            with eval_path.open(encoding="utf-8") as handle:
                payload = json.load(handle)

            self.assertEqual(payload["method_name"], "causal_semantics_slim")
            self.assertEqual(payload["residual_method"], "sspm")
            self.assertTrue(payload["labels_attached_after_streaming"])
            self.assertTrue(payload["raw_outputs_are_label_free"])
            self.assertTrue(payload["ground_truth_used_only_for_evaluation"])
            self.assertFalse(payload["leakage_check"]["test_labels_used_before_scoring"])
            self.assertTrue(payload["leakage_check"]["labels_attached_after_streaming"])
            self.assertTrue(payload["leakage_check"]["raw_outputs_are_label_free"])
            self.assertIn("event_alerts", payload["primary_online_metrics"])
            self.assertIn("confirmed_event_alerts", payload["primary_online_metrics"])
            summary = json.loads(completed.stdout)
            self.assertEqual(summary["out_json"], str(eval_path))
            self.assertEqual(summary["method_name"], "causal_semantics_slim")
            self.assertIn("event_alerts", summary)
            self.assertIn("confirmed_event_alerts", summary)
            self.assertIn("node_pool_topk", summary)
            self.assertNotIn("primary_online_metrics", summary)
            self.assertNotIn("alert_count_at_k", json.dumps(summary))
            self.assertNotIn("top200", json.dumps(summary))
            self.assertNotIn("top500", json.dumps(summary))
            self.assertNotIn("config", summary)
            self.assertNotIn("leakage_check", summary)
            self.assertLess(len(completed.stdout.splitlines()), 80)

    def test_write_legacy_eval_alias_is_explicitly_gated(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            config = SlimConfig(
                dataset="SYNTHETIC_E3_SMOKE",
                out_tag="LEGACY_ALIAS",
                result_root=tmpdir,
                synthetic_smoke=True,
                write_legacy_eval_alias=True,
            )

            eval_path = run_synthetic_smoke(config)
            output_dir = Path(eval_path).parent
            alias_path = output_dir / "eval_causal_semantics.json"
            alias_exists = alias_path.exists()
            payload = json.loads(Path(eval_path).read_text(encoding="utf-8"))

        self.assertTrue(alias_exists)
        self.assertEqual(payload["outputs"]["legacy_eval_alias_json"], str(alias_path))


if __name__ == "__main__":
    unittest.main()
