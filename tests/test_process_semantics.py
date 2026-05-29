from __future__ import annotations

import unittest

from tflr_light.process_semantics import (
    DEFAULT_PROCESS_SEMANTICS_CONFIG,
    ProcessSemanticAudit,
    ProcessSemanticConfig,
    load_process_semantic_config,
    normalize_process_semantics,
    resolve_dataset_profile,
)
from tflr_light.cadets_semantics import freebsd_file_natural_tokens
from tflr_light.theia_semantics import linux_file_natural_tokens, linux_process_natural_tokens


class ProcessSemanticsTest(unittest.TestCase):
    def test_android_package_keeps_namespace_component_and_leaf(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
            package_namespace_segments=2,
            package_component_index=2,
        )

        result = normalize_process_semantics(
            dataset="CLEARSCOPE_E3",
            path="",
            cmd="com.android.inputmethod.latin",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.profile, "android")
        self.assertEqual(result.nll_role, "process|android|com_android")
        self.assertEqual(
            result.residual_text,
            "android_cmd_label:com_android android_cmd_detail:inputmethod_latin",
        )
        self.assertEqual(
            result.residual_tokens,
            ("android_cmd_label:com_android", "android_cmd_detail:inputmethod_latin"),
        )

    def test_clearscope_android_native_process_is_not_unknown(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )

        result = normalize_process_semantics(
            dataset="CLEARSCOPE_E3",
            path="",
            cmd="system_server",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process|android|native_process")
        self.assertEqual(
            result.residual_text,
            "android_cmd_label:native_process android_cmd_detail:system_server",
        )
        self.assertFalse(result.used_unknown)

    def test_linux_cmd_builds_coarse_nll_and_natural_residual_tokens(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )

        result = normalize_process_semantics(
            dataset="THEIA_E3",
            path="/home/admin/Downloads/firefox/firefox",
            cmd="firefox -intPrefs noisy -boolPrefs noisy -stringPrefs noisy",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process|linux|browser")
        self.assertEqual(result.residual_text, "process browser firefox")
        self.assertNotIn("intPrefs", result.residual_text)

    def test_linux_host_pseudo_process_from_internal_host_path(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )

        result = normalize_process_semantics(
            dataset="THEIA_E3",
            path="128.55.12.111-m",
            cmd="N/A",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process|linux|host_pseudo_process")
        self.assertEqual(result.residual_text, "process host_pseudo_process internal_host")
        self.assertFalse(result.used_unknown)

    def test_linux_scheduler_and_network_services_are_not_process_other(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"THEIA_E3": "linux"},
        )

        cron = normalize_process_semantics("THEIA_E3", "", "CRON", cfg, 8)
        dhclient = normalize_process_semantics("THEIA_E3", "", "dhclient3 -nw", cfg, 8)

        self.assertEqual(cron.nll_role, "process|linux|scheduler_service")
        self.assertEqual(cron.residual_text, "process scheduler_service cron")
        self.assertEqual(dhclient.nll_role, "process|linux|network_service")
        self.assertEqual(dhclient.residual_text, "process network_service dhclient")

    def test_linux_raw_detail_file_examples_match_rule_doc(self) -> None:
        self.assertEqual(
            linux_file_natural_tokens("/tmp/tmux-1002"),
            ("file", "tmp_file", "tmux_1002"),
        )
        self.assertEqual(
            linux_file_natural_tokens("/proc/20432/oom_adj"),
            ("file", "proc_file", "oom_adj"),
        )

    def test_linux_shell_wrapper_prefers_meaningful_script_argument(self) -> None:
        self.assertEqual(
            linux_process_natural_tokens("", "/bin/sh -c ./gtcache &>/dev/null &"),
            ("process", "shell", "gtcache"),
        )

    def test_freebsd_cmd_uses_coarse_label_and_cmd_detail(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CADETS_E3": "freebsd"},
        )

        result = normalize_process_semantics(
            dataset="CADETS_E3",
            path="/ignored/path",
            cmd='"/usr/sbin/sshd" -D',
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process|freebsd|ssh_service")
        self.assertEqual(result.residual_text, "process ssh_service sshd")
        self.assertEqual(result.source_field, "cmd")

    def test_freebsd_cmd_builds_coarse_nll_and_natural_residual_tokens(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CADETS_E3": "freebsd"},
        )

        imapd = normalize_process_semantics("CADETS_E3", "", "imapd", cfg, 8)
        lsof = normalize_process_semantics("CADETS_E3", "", "lsof", cfg, 8)
        vmstat = normalize_process_semantics("CADETS_E3", "", "vmstat", cfg, 8)

        self.assertEqual(imapd.nll_role, "process|freebsd|mail_service")
        self.assertEqual(imapd.residual_text, "process mail_service imapd")
        self.assertEqual(lsof.nll_role, "process|freebsd|file_util")
        self.assertEqual(lsof.residual_text, "process file_util lsof")
        self.assertEqual(vmstat.nll_role, "process|freebsd|system_monitor")
        self.assertEqual(vmstat.residual_text, "process system_monitor vmstat")

    def test_freebsd_raw_detail_file_examples_match_rule_doc(self) -> None:
        self.assertEqual(
            freebsd_file_natural_tokens("/var/log/salt/minion"),
            ("file", "system_log_file", "salt_minion"),
        )
        self.assertEqual(
            freebsd_file_natural_tokens("/usr/home/user/eraseme/index.html"),
            ("file", "user_home_file", "eraseme_index_html"),
        )

    def test_v1_missing_required_field_uses_unknown_without_fallback(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={
                "CADETS_E3": "freebsd",
                "CLEARSCOPE_E3": "android",
                "THEIA_E3": "linux",
            },
        )
        cases = (
            ("CLEARSCOPE_E3", "/fallback/process", "", "cmd"),
            ("THEIA_E3", "", "", "cmd"),
            ("CADETS_E3", "/fallback/process", "", "cmd"),
        )

        for dataset, path, cmd, source_field in cases:
            with self.subTest(dataset=dataset):
                result = normalize_process_semantics(
                    dataset=dataset,
                    path=path,
                    cmd=cmd,
                    config=cfg,
                    max_tokens_per_node=8,
                )

                self.assertEqual(result.nll_role, "process|unknown")
                self.assertEqual(result.residual_text, "process unknown")
                self.assertEqual(result.source_field, source_field)
                self.assertTrue(result.used_unknown)

    def test_android_malformed_package_uses_unknown_without_fallback(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
            package_namespace_segments=2,
            package_component_index=2,
        )

        for cmd in ("com..foo", "com.$foo"):
            with self.subTest(cmd=cmd):
                result = normalize_process_semantics(
                    dataset="CLEARSCOPE_E3",
                    path="/fallback/process",
                    cmd=cmd,
                    config=cfg,
                    max_tokens_per_node=8,
                )

                self.assertEqual(result.nll_role, "process|unknown")
                self.assertEqual(result.residual_text, "process unknown")
                self.assertTrue(result.used_unknown)

    def test_legacy_does_not_require_dataset_profile(self) -> None:
        cfg = ProcessSemanticConfig(rules_version="legacy", dataset_os_profile={})

        result = normalize_process_semantics(
            dataset="UNKNOWN_E3",
            path="/usr/sbin/nginx",
            cmd="nginx -g daemon off",
            config=cfg,
            max_tokens_per_node=2,
        )

        self.assertEqual(result.profile, "legacy")
        self.assertEqual(result.nll_role, "process|usr|sbin")

    def test_default_config_loads_v1_profiles_parameters_and_targets(self) -> None:
        cfg = load_process_semantic_config(DEFAULT_PROCESS_SEMANTICS_CONFIG)

        self.assertEqual(cfg.rules_version, "v1")
        self.assertEqual(resolve_dataset_profile("CLEARSCOPE_E3", cfg), "android")
        self.assertEqual(resolve_dataset_profile("THEIA_E5", cfg), "linux")
        self.assertEqual(resolve_dataset_profile("TRACE_CUSTOM", cfg), "linux")
        self.assertEqual(resolve_dataset_profile("CADETS_E3", cfg), "freebsd")
        self.assertEqual(cfg.package_namespace_segments, 2)
        self.assertEqual(cfg.package_component_index, 2)
        self.assertEqual(cfg.semantic_sketch_latent_dim, 64)
        self.assertIn("com.android.inputmethod.latin", cfg.audit_targets)

    def test_v2_coarse_nll_keeps_linux_natural_residual_identity(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v2_coarse_nll",
            dataset_os_profile={"THEIA_E3": "linux"},
        )

        result = normalize_process_semantics(
            dataset="THEIA_E3",
            path="/home/admin/Downloads/firefox/firefox",
            cmd="firefox -intPrefs noisy",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process|browser_like")
        self.assertEqual(result.residual_text, "process browser firefox")
        self.assertEqual(result.residual_tokens[-1], "firefox")

    def test_v2_coarse_nll_maps_freebsd_service_and_monitor_roles(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v2_coarse_nll",
            dataset_os_profile={"CADETS_E3": "freebsd"},
        )

        sshd = normalize_process_semantics(
            dataset="CADETS_E3",
            path="",
            cmd='"/usr/sbin/sshd" -D',
            config=cfg,
            max_tokens_per_node=8,
        )
        lsof = normalize_process_semantics(
            dataset="CADETS_E3",
            path="",
            cmd="lsof -i",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(sshd.nll_role, "process|network_service")
        self.assertEqual(sshd.residual_text, "process ssh_service sshd")
        self.assertEqual(lsof.nll_role, "process|system_monitor")
        self.assertEqual(lsof.residual_text, "process file_util lsof")

    def test_v2_coarse_nll_maps_android_package_to_coarse_role(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v2_coarse_nll",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )

        result = normalize_process_semantics(
            dataset="CLEARSCOPE_E3",
            path="",
            cmd="com.android.email",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process|android_user_app")
        self.assertEqual(
            result.residual_text,
            "android_cmd_label:com_android android_cmd_detail:email",
        )

    def test_v3_process_kind_nll_removes_exact_process_role(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v3_process_kind_nll",
            dataset_os_profile={"THEIA_E3": "linux"},
        )

        result = normalize_process_semantics(
            dataset="THEIA_E3",
            path="/home/admin/Downloads/firefox/firefox",
            cmd="firefox -intPrefs noisy",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process")
        self.assertEqual(result.nll_tokens, ("process",))
        self.assertEqual(result.residual_text, "process browser firefox")

    def test_v3_process_kind_nll_maps_unknown_to_process_role(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v3_process_kind_nll",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )

        result = normalize_process_semantics(
            dataset="CLEARSCOPE_E3",
            path="",
            cmd="",
            config=cfg,
            max_tokens_per_node=8,
        )

        self.assertEqual(result.nll_role, "process")
        self.assertEqual(result.nll_tokens, ("process",))
        self.assertEqual(result.residual_text, "process unknown")
        self.assertTrue(result.used_unknown)


class ProcessSemanticAuditTest(unittest.TestCase):
    def test_audit_records_split_totals_cardinality_and_target_samples(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
            audit_sample_limit=1,
            audit_target_limit_per_pattern=2,
            audit_targets=("com.android.inputmethod.latin",),
        )
        audit = ProcessSemanticAudit(
            dataset="CLEARSCOPE_E3",
            config=cfg,
            labels_used=False,
        )
        result = normalize_process_semantics(
            "CLEARSCOPE_E3",
            "",
            "com.android.inputmethod.latin",
            cfg,
            8,
        )
        audit.observe(
            split="test",
            event_index=7,
            node_id=123,
            path="",
            cmd="com.android.inputmethod.latin",
            semantic=result,
        )
        summary = audit.to_json_summary()

        self.assertFalse(summary["labels_used"])
        self.assertTrue(summary["test_audit_available"])
        self.assertEqual(summary["splits"]["test"]["event_count"], 1)
        self.assertEqual(summary["splits"]["test"]["nll_role_cardinality"], 1)
        self.assertEqual(len(audit.csv_rows()), 1)

    def test_audit_tracks_token_mean_without_storing_per_event_values(self) -> None:
        cfg = ProcessSemanticConfig(
            rules_version="v1",
            dataset_os_profile={"CLEARSCOPE_E3": "android"},
        )
        audit = ProcessSemanticAudit(
            dataset="CLEARSCOPE_E3",
            config=cfg,
            labels_used=False,
        )
        result = normalize_process_semantics(
            "CLEARSCOPE_E3",
            "",
            "com.android.inputmethod.latin",
            cfg,
            8,
        )

        audit.observe(
            split="test",
            event_index=1,
            node_id=1,
            path="",
            cmd="com.android.inputmethod.latin",
            semantic=result,
        )
        audit.observe(
            split="test",
            event_index=2,
            node_id=1,
            path="",
            cmd="com.android.inputmethod.latin",
            semantic=result,
        )

        summary = audit.to_json_summary()

        self.assertNotIn("_token_count_values", audit.__dict__)
        self.assertEqual(
            summary["splits"]["test"]["residual_token_count_mean"],
            len(result.residual_tokens),
        )


if __name__ == "__main__":
    unittest.main()
