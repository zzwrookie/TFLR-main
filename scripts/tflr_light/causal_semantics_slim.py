from __future__ import annotations

import argparse
import csv
import bisect
import gc
import hashlib
import json
import math
import os
import pickle
import re
import sys
import time
from collections import Counter, deque
from contextlib import ExitStack
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

import numpy as np

try:
    import psycopg2
except ModuleNotFoundError:  # pragma: no cover - optional until DB mode runs
    psycopg2 = None

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tflr_light.common import RELATIONS, information_flow, stable_hash
from tflr_light.clearscope_semantics import (
    CLEARSCOPE_SEMANTIC_RULES_VERSION,
    android_process_natural_tokens,
    clearscope_file_nll_role,
    clearscope_file_natural_tokens,
    clearscope_file_residual_text,
    clearscope_netflow_nll_role,
    clearscope_netflow_natural_tokens,
    clearscope_netflow_residual_text,
    is_clearscope_dataset,
)
from tflr_light.cadets_semantics import (
    CADETS_SEMANTIC_RULES_VERSION,
    freebsd_file_natural_tokens,
    freebsd_file_nll_role,
    freebsd_netflow_natural_tokens,
    freebsd_netflow_nll_role,
    freebsd_process_natural_tokens,
    is_cadets_dataset,
)
from tflr_light.lowrank_slim import DEFAULT_TAU, SSPMLowRankConfig, SSPMLowRankModel
from tflr_light.process_semantics import (
    ProcessSemanticAudit,
    ProcessSemanticConfig,
    load_process_semantic_config,
    normalize_process_semantics,
    resolve_dataset_profile,
)
from tflr_light.residual_embedding import (
    ResidualEmbedder,
    ResidualEmbeddingConfig,
    build_residual_embedder,
    residual_embedder_from_state_dict,
)
from tflr_light.semantic_slim import SemanticSketchSlim, netflow_nll_role
from tflr_light.theia_semantics import (
    THEIA_SEMANTIC_RULES_VERSION,
    is_theia_dataset,
    linux_file_natural_tokens,
    linux_file_nll_role,
    linux_netflow_fixed_natural_tokens,
    linux_netflow_fixed_nll_role,
    linux_netflow_natural_tokens,
    linux_netflow_nll_role,
    linux_process_natural_tokens,
)
from tflr_light.semantic_slim import netflow_residual_text as _netflow_residual_text
from config.provnet_utils import PROCESS_NODE_TYPE, init_database_connection
from scripts.data.get_dataset import (
    NODE_TYPE_TOKENS,
    ORTHRUS10_EVENT_TYPES,
    build_hash_to_type,
    build_hash_uuid_index_map,
    build_uuid_index_map,
    fetch_node_tables,
    get_dataset_splits,
    get_ground_truth_paths,
    parse_split_days,
    resolve_gt_path,
    use_event_type_filter,
)
from scripts.tflr_light.db_stream_utils import (
    _build_index_summaries,
    _cfg_for_dataset,
    _day_bounds,
    _stream_events,
)


CACHE_SCHEMA_VERSION = "causal_semantics_slim_cache_v1"
METHOD_VERSION = "causal_semantics_slim_sspm_v5_cadets_natural_surface_residual"
NETWORK_SEMANTIC_RULES_VERSION = "slim_netflow_scope_port_v2_clearscope_fixed"
SSPM_LOSS_VERSION = "normalized_cosine_plus_lambda_mse"
TAIL_NORMALIZATION_VERSION = "empirical_ge_count_plus_one"
NLL_FIELD_NAMES = ("action_given_src", "dst_given_src_action", "relation_given_roles")
ACTION_FAMILIES = {
    "read": 0,
    "recv": 1,
    "write": 2,
    "send": 3,
    "spawn": 4,
    "open": 5,
    "fork": 6,
    "close": 7,
    "boot": 8,
    "seek": 9,
    "principal": 10,
    "modify": 11,
    "other": 12,
}
DB_STREAM_MODES = {"auto", "temp_table", "python_lookup"}
DB_EXCEPTION_TYPES = (psycopg2.Error,) if psycopg2 is not None else ()
DB_STREAM_ACTUAL_MODES = {
    "not_applicable",
    "python_lookup",
    "python_lookup_fallback",
    "temp_table",
}
EVENT_SCORE_MODES = {"sem_only", "res_only", "sem_res"}
EVENT_THRESHOLD_MODES = {"adaptive_rate", "budget", "quantile", "max"}
NODE_POOL_SCORE_MODES = {
    "base",
    "base_conf",
    "base_conf_repeat",
    "base_conf_chain",
    "base_conf_residual",
    "base_conf_repeat_chain",
    "base_conf_residual_repeat_chain",
    "pool_base",
    "pool_base_adaptive",
    "pool_base_assoc",
    "pool_base_chain",
    "pool_base_adaptive_assoc_chain",
}
SLIM_SPLIT_OVERRIDES: dict[str, dict[str, Any]] = {
    "CLEARSCOPE_E3": {
        "year_month": "2018-04",
        "train": [2, 3, 4, 5, 7, 8, 9],
        "val": [10],
        "test": [11, 12],
    },
    "CADETS_E3": {
        "year_month": "2018-04",
        "train": [2, 3, 4, 5, 7, 8, 9],
        "val": [10],
        "test": [6, 11, 12, 13],
    },
}
TEST_SCORING_NODE_MAP_KEYS = (
    "indexid2summary",
    "hash2type",
    "hash2uuid_index",
    "netflow_meta",
    "process_meta",
    "file_meta",
)
RESIDUAL_EXAMPLE_GROUPS = ("process_file", "process_netflow", "process_process")
RESIDUAL_EXAMPLE_FIELDS = (
    "dataset",
    "group",
    "event_index",
    "timestamp_ns",
    "src_idx",
    "dst_idx",
    "src_kind",
    "dst_kind",
    "action",
    "object_type",
    "src_role",
    "dst_role",
    "residual_text",
    "hash_tokens",
    "token_count",
    "token_projection",
    "nonzero_vector",
    "latent_dim",
)
MALICIOUS_PAIR_AUDIT_FIELDS = (
    "dataset",
    "event_index",
    "timestamp_ns",
    "src_idx",
    "dst_idx",
    "src_kind",
    "dst_kind",
    "action",
    "object_type",
    "event_label",
    "both_nodes_abnormal",
    "src_role",
    "dst_role",
    "residual_text",
    "hash_tokens",
    "token_count",
    "token_projection",
    "nonzero_vector",
    "latent_dim",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_.:/-]+")
_CACHE_FORBIDDEN_KEYS = {
    "test_scores",
    "test_labels",
    "test_rankings",
    "ground_truth",
    "labels",
    "rankings",
}
_CACHE_SAFETY_FLAG_KEYS = {
    "contains_test_scores",
    "contains_test_labels",
    "contains_test_rankings",
    "ground_truth_used",
}
_BASE_CACHE_FORBIDDEN_KEYS = {
    "validation_event_scores",
    "validation_event_sorted",
    "threshold",
    "event_score_mode",
}

EVENT_RAW_FIELDS = [
    "stream_pos",
    "event_index",
    "timestamp_ns",
    "src_idx",
    "dst_idx",
    "info_src",
    "info_dst",
    "action",
    "object_type",
    "dst_role",
    "event_score",
    "threshold",
    "threshold_basis",
    "semantic_tail",
    "residual_tail",
    "semantic_score",
    "residual_score",
]
EVENT_EVAL_FIELDS = EVENT_RAW_FIELDS + ["event_label", "is_correct_event_alert"]
CONFIRMED_EVENT_RAW_FIELDS = EVENT_RAW_FIELDS + ["confirmed_stream_pos"]
CONFIRMED_EVENT_EVAL_FIELDS = CONFIRMED_EVENT_RAW_FIELDS + [
    "event_label",
    "is_correct_event_alert",
]
NODE_RAW_FIELDS = [
    "node_id",
    "node_score",
    "candidate_mass",
    "confirmed_mass",
    "residual_mass",
    "confirmed_weight",
    "residual_max",
    "residual_mean",
    "association_support",
    "adaptive_memory_deviation",
    "compact_chain_support",
    "chain_diversity_pool",
    "repeated_consistency",
    "candidate_event_count",
    "confirmed_event_count",
]
NODE_EVAL_FIELDS = NODE_RAW_FIELDS + ["node_label", "is_correct_node_alert"]
CHECKPOINT_RAW_FIELDS = ["stream_pos", "node_id", "node_score", "pool_size"]
CHECKPOINT_EVAL_FIELDS = CHECKPOINT_RAW_FIELDS + ["node_label", "is_correct_node_alert"]
PROFILING_FIELDS = [
    "phase",
    "processed_events",
    "elapsed_seconds",
    "throughput_events_per_second",
    "current_rss_mb",
    "peak_rss_mb",
    "test_phase_peak_rss_mb",
    "event_alert_count",
    "confirmed_alert_count",
    "node_pool_size",
    "pending_size",
    "state_slots",
    "state_array_mb",
    "state_metadata_mb",
    "state_eviction_count",
    "state_overflow_count",
    "state_prototype_hit_count",
]
PROCESS_AUDIT_FIELDS = [
    "split",
    "dataset",
    "rules_version",
    "profile",
    "event_index",
    "node_id",
    "path",
    "cmd",
    "nll_role",
    "residual_text",
    "residual_token_count",
    "used_unknown",
]


class StreamingCsvWriter:
    def __init__(self, path: Path, fieldnames: Sequence[str]) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = None
        self.writer = None
        self.write_seconds = 0.0
        handle = self.path.open("w", newline="", encoding="utf-8")
        try:
            writer = csv.DictWriter(handle, fieldnames=list(fieldnames))
            write_started = time.perf_counter()
            writer.writeheader()
            self.write_seconds += float(time.perf_counter() - write_started)
        except Exception:
            handle.close()
            raise
        self.handle = handle
        self.writer = writer

    def write_row(self, row: Mapping[str, Any]) -> None:
        if self.writer is None:
            raise ValueError("streaming CSV writer is closed")
        write_started = time.perf_counter()
        try:
            self.writer.writerow({name: row.get(name, "") for name in self.writer.fieldnames})
        finally:
            self.write_seconds += float(time.perf_counter() - write_started)

    def flush(self) -> None:
        if self.handle is not None:
            write_started = time.perf_counter()
            try:
                self.handle.flush()
            finally:
                self.write_seconds += float(time.perf_counter() - write_started)

    def close(self) -> None:
        if self.handle is not None:
            write_started = time.perf_counter()
            try:
                self.handle.close()
            finally:
                self.write_seconds += float(time.perf_counter() - write_started)
            self.handle = None
            self.writer = None

    def __enter__(self) -> "StreamingCsvWriter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class SlimTempStreamError(RuntimeError):
    """Expected TEMP TABLE stream setup/query failure eligible for auto fallback."""


@dataclass
class SlimTempTableStream:
    cursor: Any
    fetch_size: int
    max_events: int
    abnormal_nodes: set[int]

    def __iter__(self) -> Iterator[dict[str, Any]]:
        produced = 0
        next_event_index = 0
        try:
            while True:
                try:
                    rows = self.cursor.fetchmany(int(self.fetch_size))
                except DB_EXCEPTION_TYPES as exc:
                    raise SlimTempStreamError(f"temp table stream fetch failed: {exc}") from exc
                if not rows:
                    break
                for row in rows:
                    if int(self.max_events) > 0 and produced >= int(self.max_events):
                        return
                    stream_row = _compact_temp_event_row(
                        row,
                        next_event_index,
                        self.abnormal_nodes,
                    )
                    if stream_row is None:
                        continue
                    yield stream_row
                    next_event_index += 1
                    produced += 1
        finally:
            self.cursor.close()


@dataclass
class SlimConfig:
    """Configuration for the slim causal semantics smoke/deployment pipeline."""

    dataset: str = "SYNTHETIC"
    out_tag: str = "CAUSAL_SEMANTICS_SLIM_SYNTHETIC"
    result_root: str = "outputs/results/tflr_light"
    max_train_events: int = 200000
    max_ref_events: int = 62748
    max_test_events: int = 0
    max_tokens_per_node: int = 8
    expected_event_alert_budget: float = 1000.0
    expected_alert_horizon_events: int = 1200000
    event_threshold_mode: str = "budget"
    event_threshold_quantile: float = 0.999
    latent_dim: int = 32
    latent_dim_policy: str = "fixed"
    rank: int = 8
    sspm_batch_size: int = 1024
    sspm_learning_rate: float = 0.005
    sspm_l2: float = 1e-4
    sspm_epochs: int = 1
    sspm_early_stop_min_delta: float = 1e-4
    sspm_early_stop_patience: int = 5
    sspm_context_mode: str = "no_action"
    sspm_global_context_mode: str = "with_global"
    state_memory_mode: str = "unbounded"
    max_exact_states: int = 0
    min_inactive_events: int = 1_000_000
    prototype_count: int = 512
    prototype_update_alpha: float = 0.05
    action_count: int = len(ACTION_FAMILIES)
    confirmed_weight: float = 0.5
    max_recent_events_per_node: int = 32
    online_confirm_window_events: int = 50000
    online_confirm_window_seconds: float = 300.0
    fetch_size: int = 10000
    precompute_cache_dir: str = ""
    precompute_cache_mode: str = "off"
    progress_interval_events: int = 100000
    db_stream_mode: str = "auto"
    event_score_mode: str = "sem_res"
    semantic_embedding_method: str = "hash_sketch"
    word2vec_window: int = 3
    word2vec_min_count: int = 1
    word2vec_sg: int = 1
    word2vec_negative: int = 5
    word2vec_epochs: int = 10
    word2vec_workers: int = 4
    word2vec_seed: int = 0
    word2vec_oov_policy: str = "unk"
    doc2vec_window: int = 5
    doc2vec_min_count: int = 1
    doc2vec_dm: int = 1
    doc2vec_negative: int = 5
    doc2vec_epochs: int = 20
    doc2vec_workers: int = 4
    doc2vec_seed: int = 0
    doc2vec_infer_epochs: int = 20
    doc2vec_infer_alpha: float = 0.025
    theia_netflow_policy: str = "fixed"
    node_pool_score_mode: str = "base_conf"
    node_pool_topk_values: str = "100,200,500,1000,1500,3000,5000,10000,20000,30000"
    slim_split_override: bool = False
    compat_in_memory_outputs: bool = False
    synthetic_smoke: bool = False
    print_summary: bool = False
    process_semantics_config: str = "configs/process_semantics.yaml"
    process_semantic_audit: bool = False
    write_legacy_eval_alias: bool = False
    verbose: bool = False


@dataclass(frozen=True)
class EventCalibration:
    """Runtime-derived validation calibration for the selected event score mode."""

    semantic_sorted: np.ndarray
    residual_sorted: np.ndarray
    event_scores: np.ndarray
    event_sorted: np.ndarray
    threshold: float
    summary: dict[str, float | int]


@dataclass
class AdaptiveRateThresholdController:
    """Label-free online alert-rate controller for event thresholds."""

    initial_threshold: float
    target_rate: float
    upper_tolerance: float = 1.5
    lower_tolerance: float = 0.5
    increase_factor: float = 1.05
    decrease_factor: float = 0.95
    min_events_before_adjust: int = 100

    def __post_init__(self) -> None:
        self.threshold = float(self.initial_threshold)
        self.processed = 0
        self.alerts = 0
        self.increases = 0
        self.decreases = 0

    def observe(self, alerted: bool) -> None:
        """Update threshold using only no-label online alert-rate counters."""
        self.processed += 1
        if bool(alerted):
            self.alerts += 1
        if self.processed < int(self.min_events_before_adjust):
            return
        observed_rate = float(self.alerts / max(self.processed, 1))
        target_rate = max(float(self.target_rate), 1e-12)
        if observed_rate > target_rate * float(self.upper_tolerance):
            self.threshold *= float(self.increase_factor)
            self.increases += 1
        elif observed_rate < target_rate * float(self.lower_tolerance):
            self.threshold *= float(self.decrease_factor)
            self.decreases += 1

    def summary(self) -> dict[str, float | int | str]:
        """Return label-free controller telemetry."""
        return {
            "mode": "adaptive_rate",
            "initial_threshold": float(self.initial_threshold),
            "final_threshold": float(self.threshold),
            "target_rate": float(self.target_rate),
            "processed": int(self.processed),
            "alerts": int(self.alerts),
            "observed_rate": float(self.alerts / max(self.processed, 1)),
            "increases": int(self.increases),
            "decreases": int(self.decreases),
        }


def _load_process_config(config: SlimConfig) -> ProcessSemanticConfig:
    process_cfg = load_process_semantic_config(config.process_semantics_config)
    if str(config.dataset).upper().startswith("SYNTHETIC"):
        return ProcessSemanticConfig(rules_version="legacy")
    return process_cfg


def _slim_split_override_days(dataset: str) -> dict[str, list[int]] | None:
    value = SLIM_SPLIT_OVERRIDES.get(str(dataset))
    if value is None:
        return None
    return {
        "train": [int(day) for day in value["train"]],
        "val": [int(day) for day in value["val"]],
        "test": [int(day) for day in value["test"]],
    }


def _resolve_slim_split_metadata(
    dataset: str,
    year_month: str,
    train_days: Sequence[int],
    validation_days: Sequence[int],
    test_days: Sequence[int],
    slim_split_override: bool,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "split_source": "config",
        "slim_split_override": bool(slim_split_override),
        "slim_split_override_applied": False,
        "year_month": str(year_month),
        "train_days": _int_list(train_days),
        "validation_days": _int_list(validation_days),
        "test_days": _int_list(test_days),
    }
    if not slim_split_override:
        return metadata

    override = SLIM_SPLIT_OVERRIDES.get(str(dataset))
    if override is None:
        metadata["split_override_reason"] = "no_slim_split_override_for_dataset"
        return metadata

    metadata.update(
        {
            "split_source": "slim_split_override",
            "slim_split_override_applied": True,
            "year_month": str(override.get("year_month", year_month)),
            "train_days": _int_list(override["train"]),
            "validation_days": _int_list(override["val"]),
            "test_days": _int_list(override["test"]),
        },
    )
    return metadata


def _resolve_db_split_metadata(config: SlimConfig, db_cfg: Any) -> dict[str, Any]:
    year_month = str(db_cfg.dataset.year_month)
    train_days = parse_split_days(get_dataset_splits(db_cfg, "train"))
    validation_days = parse_split_days(get_dataset_splits(db_cfg, "val"))
    test_days = parse_split_days(get_dataset_splits(db_cfg, "test"))
    return _resolve_slim_split_metadata(
        config.dataset,
        year_month,
        train_days,
        validation_days,
        test_days,
        config.slim_split_override,
    )


def build_node_maps(cur) -> dict[str, Any]:
    """Build DB node summaries and lookup maps without reading event labels."""
    netflow_nodes, process_nodes, file_nodes = fetch_node_tables(cur)
    indexid2msg: dict[int, list[str]] = {}
    netflow_meta: dict[int, dict[str, str]] = {}
    process_meta: dict[int, dict[str, str]] = {}
    file_meta: dict[int, dict[str, str]] = {}
    for _uuid, _hash_id, src_addr, src_port, dst_addr, dst_port, index_id in netflow_nodes:
        index_id_int = int(index_id)
        indexid2msg[index_id_int] = [
            "netflow",
            str(src_addr),
            str(src_port),
            str(dst_addr),
            str(dst_port),
        ]
        netflow_meta[index_id_int] = {
            "src_addr": str(src_addr),
            "src_port": str(src_port),
            "dst_addr": str(dst_addr),
            "dst_port": str(dst_port),
        }
    for _uuid, _hash_id, *payload, index_id in process_nodes:
        index_id_int = int(index_id)
        payload_text = [str(value or "") for value in payload]
        path_text = payload_text[0] if len(payload_text) >= 1 else ""
        cmd_text = payload_text[1] if len(payload_text) >= 2 else ""
        indexid2msg[index_id_int] = ["process", *payload_text]
        process_meta[index_id_int] = {"path": path_text, "cmd": cmd_text}
    for _uuid, _hash_id, path, index_id in file_nodes:
        index_id_int = int(index_id)
        indexid2msg[index_id_int] = ["file", str(path)]
        file_meta[index_id_int] = {"path": str(path)}
    return {
        "indexid2summary": _build_index_summaries(indexid2msg),
        "hash2type": build_hash_to_type(netflow_nodes, process_nodes, file_nodes),
        "hash2uuid_index": build_hash_uuid_index_map(netflow_nodes, process_nodes, file_nodes),
        "uuid2index": build_uuid_index_map(netflow_nodes, process_nodes, file_nodes),
        "netflow_meta": netflow_meta,
        "process_meta": process_meta,
        "file_meta": file_meta,
    }


def _coerce_optional_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _ground_truth_indices_from_rows(
    rows: Sequence[Sequence[Any]],
    uuid2index: Mapping[str, int],
) -> set[int]:
    indices: set[int] = set()
    for row in rows:
        if not row:
            continue
        uuid = str(row[0]).strip()
        if not uuid or uuid.lower() == "uuid":
            continue
        mapped = uuid2index.get(uuid)
        if mapped is None and len(row) >= 3:
            mapped = _coerce_optional_int(row[2])
        if mapped is not None:
            indices.add(int(mapped))
    return indices


def load_ground_truth_indices_readonly(cfg, uuid2index: Mapping[str, int]) -> set[int]:
    """Read GT node ids for post-stream evaluation without mutating GT files."""
    indices: set[int] = set()
    for rel_path in get_ground_truth_paths(cfg):
        path = Path(resolve_gt_path(rel_path))
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8", newline="") as handle:
            first_line = handle.readline()
            delimiter = "\t" if "\t" in first_line else ","
            handle.seek(0)
            reader = csv.reader(handle, delimiter=delimiter)
            indices.update(_ground_truth_indices_from_rows(list(reader), uuid2index))
    return indices


def enrich_row_with_netflow(
    row: Mapping[str, Any],
    netflow_meta: Mapping[int, Mapping[str, Any]],
) -> dict[str, Any]:
    """Attach exact netflow destination fields for residual text, else blank them."""
    enriched = dict(row)
    dst_kind = normalize_piece(enriched.get("dst_kind", enriched.get("object_type", "")))
    object_type = normalize_piece(enriched.get("object_type", ""))
    if dst_kind == "netflow" or object_type == "netflow":
        meta = netflow_meta.get(int(enriched.get("dst_idx", -1)), {})
        enriched["dst_addr"] = str(meta.get("dst_addr", ""))
        enriched["dst_port"] = str(meta.get("dst_port", ""))
        return enriched
    enriched["dst_addr"] = ""
    enriched["dst_port"] = ""
    return enriched


def enrich_row_with_process_meta(
    row: Mapping[str, Any],
    process_meta: Mapping[int, Mapping[str, Any]],
) -> dict[str, Any]:
    """Attach process path/cmd metadata for process endpoints without labels."""
    enriched = dict(row)
    for side in ("src", "dst"):
        kind = normalize_piece(enriched.get(f"{side}_kind", ""))
        if kind != "process":
            enriched[f"{side}_process_path"] = ""
            enriched[f"{side}_process_cmd"] = ""
            continue
        try:
            node_id = int(enriched.get(f"{side}_idx", -1))
        except (TypeError, ValueError):
            node_id = -1
        meta = process_meta.get(node_id, {})
        enriched[f"{side}_process_path"] = str(meta.get("path", ""))
        enriched[f"{side}_process_cmd"] = str(meta.get("cmd", ""))
    return enriched


def enrich_row_with_file_meta(
    row: Mapping[str, Any],
    file_meta: Mapping[int, Mapping[str, Any]],
) -> dict[str, Any]:
    """Attach raw file path metadata for file endpoints without labels."""
    enriched = dict(row)
    for side in ("src", "dst"):
        kind = normalize_piece(enriched.get(f"{side}_kind", ""))
        if kind != "file":
            enriched[f"{side}_file_path"] = ""
            continue
        try:
            node_id = int(enriched.get(f"{side}_idx", -1))
        except (TypeError, ValueError):
            node_id = -1
        meta = file_meta.get(node_id, {})
        enriched[f"{side}_file_path"] = str(meta.get("path", ""))
    return enriched


def _db_stream_status(
    requested: str,
    actual: str | None = None,
    fallback_reason: str = "",
) -> dict[str, str]:
    """Return DB stream mode metadata for eval JSON output."""
    actual_text = str(requested if actual is None else actual)
    reason_text = str(fallback_reason)
    if actual is not None and actual_text not in DB_STREAM_ACTUAL_MODES and not reason_text:
        reason_text = actual_text
        actual_text = str(requested)
    return {
        "db_stream_mode_requested": str(requested),
        "db_stream_mode_actual": actual_text,
        "db_stream_mode_fallback_reason": reason_text,
        "db_stream_mode": actual_text,
        "db_stream_fallback_reason": reason_text,
    }


def _publish_db_stream_status(
    target: dict[str, str] | None,
    requested: str,
    actual: str,
    fallback_reason: str = "",
) -> None:
    if target is None:
        return
    target.clear()
    target.update(_db_stream_status(requested, actual, fallback_reason))


def _short_db_stream_failure(exc: Exception) -> str:
    return str(exc)[:200]


def _rollback_after_db_stream_failure(conn) -> None:
    rollback = getattr(conn, "rollback", None)
    if rollback is None:
        return
    try:
        rollback()
    except Exception:
        return


def stream_dataset_rows(
    conn,
    year_month: str,
    days: Sequence[int],
    node_maps: Mapping[str, Any],
    event_filter: bool,
    fetch_size: int,
    max_events: int,
    abnormal_nodes: set[int] | None = None,
):
    """Yield DB stream rows with labels disabled by default and netflow metadata enriched."""
    safe_abnormal_nodes = set() if abnormal_nodes is None else set(abnormal_nodes)
    include_labels = bool(safe_abnormal_nodes)
    rows = _stream_events(
        conn,
        year_month,
        [int(day) for day in days],
        node_maps["indexid2summary"],
        node_maps["hash2type"],
        node_maps["hash2uuid_index"],
        safe_abnormal_nodes,
        bool(event_filter),
        int(fetch_size),
        int(max_events),
    )
    for row in rows:
        enriched = enrich_row_with_netflow(row, node_maps["netflow_meta"])
        enriched = enrich_row_with_process_meta(
            enriched,
            node_maps.get("process_meta", {}),
        )
        enriched = enrich_row_with_file_meta(
            enriched,
            node_maps.get("file_meta", {}),
        )
        if not include_labels:
            enriched.pop("label", None)
        yield enriched


def stream_dataset_rows_slim(
    conn,
    year_month: str,
    days: Sequence[int],
    node_maps: Mapping[str, Any],
    event_filter: bool,
    fetch_size: int,
    max_events: int,
    db_stream_mode: str,
    abnormal_nodes: set[int] | None = None,
    stream_status: dict[str, str] | None = None,
):
    """Select the slim DB test stream implementation and record actual mode."""
    requested_mode = str(db_stream_mode)
    if requested_mode not in DB_STREAM_MODES:
        raise ValueError(f"unknown db_stream_mode: {requested_mode}")

    if requested_mode == "python_lookup":
        _publish_db_stream_status(stream_status, requested_mode, "python_lookup")
        return stream_dataset_rows(
            conn,
            year_month,
            days,
            node_maps,
            event_filter,
            fetch_size,
            max_events,
            abnormal_nodes=abnormal_nodes,
        )

    try:
        temp_stream = _stream_events_slim_temp_table(
            conn,
            year_month,
            days,
            node_maps,
            event_filter,
            fetch_size,
            max_events,
            abnormal_nodes=abnormal_nodes,
        )
    except SlimTempStreamError as exc:
        if requested_mode == "temp_table":
            _publish_db_stream_status(stream_status, requested_mode, "temp_table")
            raise
        reason = _short_db_stream_failure(exc)
        _rollback_after_db_stream_failure(conn)
        _publish_db_stream_status(
            stream_status,
            requested_mode,
            "python_lookup_fallback",
            reason,
        )
        return stream_dataset_rows(
            conn,
            year_month,
            days,
            node_maps,
            event_filter,
            fetch_size,
            max_events,
            abnormal_nodes=abnormal_nodes,
        )

    _publish_db_stream_status(stream_status, requested_mode, "temp_table")
    return temp_stream


def _bounded_stream_node_hashes(
    conn,
    year_month: str,
    days: Sequence[int],
    event_filter: bool,
    max_events: int,
) -> set[str] | None:
    """Return node hashes touched by the bounded stream, or None for unbounded full scans."""
    if int(max_events) <= 0:
        return None
    day_sql, day_params = _slim_temp_day_filter(year_month, days)
    if not day_params:
        return set()
    branch_params: list[Any] = [*day_params]
    event_filter_sql = ""
    if event_filter:
        event_filter_sql = "and e.operation = any(%s)"
        branch_params.append(list(ORTHRUS10_EVENT_TYPES))
    params: list[Any] = [
        *branch_params,
        int(max_events),
        *branch_params,
        int(max_events),
    ]
    with conn.cursor() as cur:
        cur.execute(
            f"""
            select distinct node_hash
            from (
                select bounded_events.src_node::text as node_hash
                from (
                    select e.src_node, e.dst_node
                    from event_table e
                    where {day_sql}
                        {event_filter_sql}
                    order by e.timestamp_rec, e._id
                    limit %s
                ) bounded_events
                union all
                select bounded_events.dst_node::text as node_hash
                from (
                    select e.src_node, e.dst_node
                    from event_table e
                    where {day_sql}
                        {event_filter_sql}
                    order by e.timestamp_rec, e._id
                    limit %s
                ) bounded_events
            ) bounded_node_hashes
            """,
            tuple(params),
        )
        return {str(row[0]) for row in cur.fetchall()}


def _prepare_slim_node_lookup_temp_table(
    conn,
    node_maps: Mapping[str, Any],
    allowed_hashes: set[str] | None = None,
) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute("drop table if exists pg_temp.temp_slim_node_lookup")
            cur.execute(
                """
                create temp table temp_slim_node_lookup (
                    hash_id text primary key,
                    index_id bigint not null,
                    node_type text not null,
                    node_kind text not null,
                    node_summary text not null,
                    dst_addr text not null,
                    dst_port text not null,
                    process_path text not null,
                    process_cmd text not null,
                    file_path text not null
                ) on commit preserve rows
                """,
            )
            cur.executemany(
                """
                insert into temp_slim_node_lookup(
                    hash_id,
                    index_id,
                    node_type,
                    node_kind,
                    node_summary,
                    dst_addr,
                    dst_port,
                    process_path,
                    process_cmd,
                    file_path
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                _slim_temp_lookup_rows(node_maps, allowed_hashes),
            )
            cur.execute("analyze temp_slim_node_lookup")
    except DB_EXCEPTION_TYPES as exc:
        raise SlimTempStreamError(f"temp table setup failed: {exc}") from exc


def _slim_temp_lookup_rows(
    node_maps: Mapping[str, Any],
    allowed_hashes: set[str] | None = None,
):
    indexid2summary = node_maps["indexid2summary"]
    hash2type = node_maps["hash2type"]
    hash2uuid_index = node_maps["hash2uuid_index"]
    netflow_meta = node_maps.get("netflow_meta", {})
    process_meta = node_maps.get("process_meta", {})
    file_meta = node_maps.get("file_meta", {})
    for hash_id, value in hash2uuid_index.items():
        hash_text = str(hash_id)
        if allowed_hashes is not None and hash_text not in allowed_hashes:
            continue
        index_id = int(value[1])
        node_type = str(hash2type.get(hash_text, "unknown"))
        node_kind, node_summary = indexid2summary.get(index_id, (node_type, ""))
        netflow = netflow_meta.get(index_id, {})
        process = process_meta.get(index_id, {})
        file_node = file_meta.get(index_id, {})
        yield (
            hash_text,
            index_id,
            node_type,
            str(node_kind),
            str(node_summary),
            str(netflow.get("dst_addr", "")),
            str(netflow.get("dst_port", "")),
            str(process.get("path", "")),
            str(process.get("cmd", "")),
            str(file_node.get("path", "")),
        )


def _stream_events_slim_temp_table(
    conn,
    year_month: str,
    days: Sequence[int],
    node_maps: Mapping[str, Any],
    event_filter: bool,
    fetch_size: int,
    max_events: int,
    abnormal_nodes: set[int] | None = None,
):
    """Prepare session-local TEMP lookup tables and return compact event rows."""
    safe_abnormal_nodes = set() if abnormal_nodes is None else set(abnormal_nodes)
    allowed_hashes = _bounded_stream_node_hashes(
        conn,
        year_month,
        days,
        event_filter,
        max_events,
    )
    _prepare_slim_node_lookup_temp_table(conn, node_maps, allowed_hashes)
    cursor = _open_slim_temp_stream_cursor(
        conn,
        year_month,
        [int(day) for day in days],
        bool(event_filter),
        int(fetch_size),
    )
    return SlimTempTableStream(
        cursor=cursor,
        fetch_size=int(fetch_size),
        max_events=int(max_events),
        abnormal_nodes=safe_abnormal_nodes,
    )


def _open_slim_temp_stream_cursor(
    conn,
    year_month: str,
    days: Sequence[int],
    event_filter: bool,
    fetch_size: int,
):
    day_sql, day_params = _slim_temp_day_filter(year_month, days)
    params: list[Any] = [
        *day_params,
        PROCESS_NODE_TYPE,
        PROCESS_NODE_TYPE,
    ]
    event_filter_sql = ""
    if event_filter:
        event_filter_sql = "and e.operation = any(%s)"
        params.append(list(ORTHRUS10_EVENT_TYPES))
    name = f"causal_slim_temp_{os.getpid()}_{time.monotonic_ns()}"
    cur = None
    try:
        cur = conn.cursor(name=name)
        cur.itersize = int(fetch_size)
        cur.execute(
            f"""
            select src_lookup.index_id, src_lookup.node_type,
                src_lookup.node_kind, src_lookup.node_summary,
                src_lookup.dst_addr, src_lookup.dst_port,
                src_lookup.process_path, src_lookup.process_cmd,
                src_lookup.file_path,
                e.operation,
                dst_lookup.index_id, dst_lookup.node_type,
                dst_lookup.node_kind, dst_lookup.node_summary,
                dst_lookup.dst_addr, dst_lookup.dst_port,
                dst_lookup.process_path, dst_lookup.process_cmd,
                dst_lookup.file_path,
                e.event_uuid, e.timestamp_rec
            from event_table e
            join temp_slim_node_lookup src_lookup
                on src_lookup.hash_id = e.src_node::text
            join temp_slim_node_lookup dst_lookup
                on dst_lookup.hash_id = e.dst_node::text
            where {day_sql}
                and (
                    src_lookup.node_type = %s
                    or dst_lookup.node_type = %s
                )
                {event_filter_sql}
            order by e.timestamp_rec, e._id
            """,
            tuple(params),
        )
        return cur
    except DB_EXCEPTION_TYPES as exc:
        if cur is not None:
            cur.close()
        raise SlimTempStreamError(f"temp table stream query failed: {exc}") from exc


def _slim_temp_day_filter(year_month: str, days: Sequence[int]) -> tuple[str, list[int]]:
    if not days:
        return "false", []
    clauses: list[str] = []
    params: list[int] = []
    for day in days:
        start_ns, end_ns = _day_bounds(year_month, int(day))
        clauses.append("(e.timestamp_rec >= %s and e.timestamp_rec < %s)")
        params.extend([start_ns, end_ns])
    return f"({' or '.join(clauses)})", params


def _compact_temp_event_row(
    row: Sequence[Any],
    event_index: int,
    abnormal_nodes: set[int],
) -> dict[str, Any] | None:
    if len(row) == 15:
        (
            src_idx,
            src_type,
            src_kind,
            src_summary,
            src_addr,
            src_port,
            op,
            dst_idx,
            dst_type,
            dst_kind,
            dst_summary,
            dst_addr,
            dst_port,
            _event_uuid,
            ts,
        ) = row
        src_process_path = ""
        src_process_cmd = ""
        dst_process_path = ""
        dst_process_cmd = ""
        src_file_path = ""
        dst_file_path = ""
    elif len(row) == 19:
        (
            src_idx,
            src_type,
            src_kind,
            src_summary,
            src_addr,
            src_port,
            src_process_path,
            src_process_cmd,
            op,
            dst_idx,
            dst_type,
            dst_kind,
            dst_summary,
            dst_addr,
            dst_port,
            dst_process_path,
            dst_process_cmd,
            _event_uuid,
            ts,
        ) = row
        src_file_path = ""
        dst_file_path = ""
    else:
        (
            src_idx,
            src_type,
            src_kind,
            src_summary,
            src_addr,
            src_port,
            src_process_path,
            src_process_cmd,
            src_file_path,
            op,
            dst_idx,
            dst_type,
            dst_kind,
            dst_summary,
            dst_addr,
            dst_port,
            dst_process_path,
            dst_process_cmd,
            dst_file_path,
            _event_uuid,
            ts,
        ) = row
    try:
        src_idx_int = int(src_idx)
        dst_idx_int = int(dst_idx)
    except (TypeError, ValueError):
        return None

    actor_idx = src_idx_int
    obj_idx = dst_idx_int
    actor_type = str(src_type)
    obj_type = str(dst_type)
    actor_kind = str(src_kind)
    obj_kind = str(dst_kind)
    actor_text = str(src_summary)
    obj_text = str(dst_summary)
    obj_addr = str(dst_addr)
    obj_port = str(dst_port)
    actor_process_path = str(src_process_path)
    actor_process_cmd = str(src_process_cmd)
    obj_process_path = str(dst_process_path)
    obj_process_cmd = str(dst_process_cmd)
    actor_file_path = str(src_file_path)
    obj_file_path = str(dst_file_path)
    if actor_type != PROCESS_NODE_TYPE and obj_type != PROCESS_NODE_TYPE:
        return None
    if actor_type != PROCESS_NODE_TYPE:
        actor_idx, obj_idx = obj_idx, actor_idx
        actor_type, obj_type = obj_type, actor_type
        actor_kind, obj_kind = obj_kind, actor_kind
        actor_text, obj_text = obj_text, actor_text
        obj_addr = str(src_addr)
        obj_port = str(src_port)
        actor_process_path, obj_process_path = obj_process_path, actor_process_path
        actor_process_cmd, obj_process_cmd = obj_process_cmd, actor_process_cmd
        actor_file_path, obj_file_path = obj_file_path, actor_file_path
    action_text = str(op)
    object_type = str(obj_type or "unknown")
    text = " ".join(
        [
            f"A_{NODE_TYPE_TOKENS.get(actor_kind, NODE_TYPE_TOKENS['unknown'])}",
            actor_text,
            action_text,
            f"O_{NODE_TYPE_TOKENS.get(obj_kind, NODE_TYPE_TOKENS['unknown'])}",
            obj_text,
        ],
    )
    info_src, info_dst, rel, info_src_type, info_dst_type = information_flow(
        int(actor_idx),
        int(obj_idx),
        action_text,
        object_type,
    )
    stream_row: dict[str, Any] = {
        "pos": int(event_index),
        "event_index": int(event_index),
        "timestamp_ns": int(ts),
        "process_idx": int(actor_idx),
        "src_idx": int(actor_idx),
        "dst_idx": int(obj_idx),
        "info_src": int(info_src),
        "info_dst": int(info_dst),
        "relation_id": int(rel),
        "info_src_type": int(info_src_type),
        "info_dst_type": int(info_dst_type),
        "action": action_text,
        "object_type": object_type,
        "src_kind": actor_kind,
        "dst_kind": obj_kind,
        "src_summary": actor_text,
        "dst_summary": obj_text,
        "text": text,
        "dst_addr": obj_addr if obj_kind == "netflow" or object_type == "netflow" else "",
        "dst_port": obj_port if obj_kind == "netflow" or object_type == "netflow" else "",
        "src_process_path": actor_process_path if actor_kind == "process" else "",
        "src_process_cmd": actor_process_cmd if actor_kind == "process" else "",
        "dst_process_path": obj_process_path if obj_kind == "process" else "",
        "dst_process_cmd": obj_process_cmd if obj_kind == "process" else "",
        "src_file_path": actor_file_path if actor_kind == "file" else "",
        "dst_file_path": obj_file_path if obj_kind == "file" else "",
    }
    include_labels = bool(abnormal_nodes)
    if include_labels:
        src_bad = int(actor_idx) in abnormal_nodes
        dst_bad = int(obj_idx) in abnormal_nodes
        stream_row["label"] = 2 if src_bad and dst_bad else (1 if src_bad or dst_bad else 0)
    return stream_row


def _test_scoring_node_maps(node_maps: Mapping[str, Any]) -> dict[str, Any]:
    """Return the label-free node-map view needed by DB test scoring."""
    scoring_maps = {
        key: node_maps[key]
        for key in TEST_SCORING_NODE_MAP_KEYS
        if key in node_maps
    }
    scoring_maps.setdefault("process_meta", {})
    return scoring_maps


def _make_semantic_sketch(
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
) -> SemanticSketchSlim:
    latent_dim = int(config.latent_dim)
    max_tokens = max(config.max_tokens_per_node, 1)
    if _process_semantics_is_v1(process_cfg):
        assert process_cfg is not None
        latent_dim = int(process_cfg.semantic_sketch_latent_dim)
        max_tokens = max(int(process_cfg.semantic_sketch_max_tokens), 1)
    return SemanticSketchSlim(latent_dim=latent_dim, max_tokens=max_tokens)


def _effective_latent_dim(
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
) -> int:
    if _process_semantics_is_v1(process_cfg):
        assert process_cfg is not None
        return int(process_cfg.semantic_sketch_latent_dim)
    return int(config.latent_dim)


def _config_with_latent_dim(config: SlimConfig, latent_dim: int) -> SlimConfig:
    values = asdict(config)
    values["latent_dim"] = int(latent_dim)
    return SlimConfig(**values)


def _latent_dim_from_vocab_size(vocab_size: int) -> int:
    """Return bounded latent dimension from train-only residual vocabulary size."""
    if int(vocab_size) <= 128:
        return 32
    if int(vocab_size) <= 512:
        return 64
    if int(vocab_size) <= 2048:
        return 128
    return 256


def _make_residual_embedding_config(
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
) -> ResidualEmbeddingConfig:
    """Return the configured residual embedding setup."""
    max_tokens = max(int(config.max_tokens_per_node), 1)
    if _process_semantics_is_v1(process_cfg):
        assert process_cfg is not None
        max_tokens = max(int(process_cfg.semantic_sketch_max_tokens), 1)
    return ResidualEmbeddingConfig(
        method=str(config.semantic_embedding_method),
        latent_dim=_effective_latent_dim(config, process_cfg),
        max_tokens=max_tokens,
        word2vec_window=int(config.word2vec_window),
        word2vec_min_count=int(config.word2vec_min_count),
        word2vec_sg=int(config.word2vec_sg),
        word2vec_negative=int(config.word2vec_negative),
        word2vec_epochs=int(config.word2vec_epochs),
        word2vec_workers=int(config.word2vec_workers),
        word2vec_seed=int(config.word2vec_seed),
        word2vec_oov_policy=str(config.word2vec_oov_policy),
        doc2vec_window=int(config.doc2vec_window),
        doc2vec_min_count=int(config.doc2vec_min_count),
        doc2vec_dm=int(config.doc2vec_dm),
        doc2vec_negative=int(config.doc2vec_negative),
        doc2vec_epochs=int(config.doc2vec_epochs),
        doc2vec_workers=int(config.doc2vec_workers),
        doc2vec_seed=int(config.doc2vec_seed),
        doc2vec_infer_epochs=int(config.doc2vec_infer_epochs),
        doc2vec_infer_alpha=float(config.doc2vec_infer_alpha),
    )


def _make_sspm_config(config: SlimConfig, process_cfg: ProcessSemanticConfig | None) -> SSPMLowRankConfig:
    """Return the configured SSPM residual predictor setup."""
    return SSPMLowRankConfig(
        latent_dim=_effective_latent_dim(config, process_cfg),
        rank=config.rank,
        batch_size=config.sspm_batch_size,
        learning_rate=config.sspm_learning_rate,
        l2=config.sspm_l2,
        epochs=config.sspm_epochs,
        early_stop_min_delta=config.sspm_early_stop_min_delta,
        early_stop_patience=config.sspm_early_stop_patience,
        context_mode=config.sspm_context_mode,
        action_count=config.action_count,
        global_context_mode=config.sspm_global_context_mode,
        state_memory_mode=config.state_memory_mode,
        max_exact_states=config.max_exact_states,
        min_inactive_events=config.min_inactive_events,
        prototype_count=config.prototype_count,
        prototype_update_alpha=config.prototype_update_alpha,
    )


def _residual_tokens_for_row(
    row: Mapping[str, Any],
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None = None,
) -> list[str]:
    text = residual_text(
        row,
        dataset=config.dataset,
        process_semantic_config=process_cfg,
        max_tokens_per_node=config.max_tokens_per_node,
        theia_netflow_policy=config.theia_netflow_policy,
    )
    return list(SemanticSketchSlim._text_tokens(text))


def _stage_log(config: SlimConfig, stage: str, **values: object) -> None:
    parts = [f"[PIPELINE][{config.dataset}] {stage}"]
    for key, value in values.items():
        parts.append(f"{key}={value}")
    parts.append(f"rss_mb={_current_rss_mb():.3f}")
    print(" ".join(parts), file=sys.stderr, flush=True)


def train_from_stream(
    rows,
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None = None,
    process_audit: ProcessSemanticAudit | None = None,
) -> tuple[SlimSemanticNLL, SSPMLowRankModel, ResidualEmbedder, int]:
    """Train semantic counts and SSPM parameters using train rows only."""
    semantic = SlimSemanticNLL()
    embedder = build_residual_embedder(_make_residual_embedding_config(config, process_cfg))
    model = SSPMLowRankModel(_make_sspm_config(config, process_cfg))
    contexts: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    train_items: list[tuple[dict[str, Any], list[str]]] = []
    train_sentences: list[list[str]] = []
    train_vocab: set[str] = set()
    count = 0
    progress_interval = int(config.progress_interval_events)
    _stage_log(config, "train_read_start", embedding_method=config.semantic_embedding_method)
    for row in rows:
        if process_cfg is not None:
            _observe_process_semantic_audit(
                process_audit,
                "train",
                row,
                config.dataset,
                process_cfg,
                config.max_tokens_per_node,
            )
        fields = row_fields(
            row,
            config.max_tokens_per_node,
            dataset=config.dataset,
            process_semantic_config=process_cfg,
        )
        semantic.update(fields)
        tokens = _residual_tokens_for_row(row, config, process_cfg)
        train_items.append((fields, tokens))
        train_sentences.append(tokens)
        train_vocab.update(tokens)
        count += 1
        if progress_interval > 0 and count % progress_interval == 0:
            _stage_log(config, "train_read_progress", count=count, vocab=len(train_vocab))
    _stage_log(config, "train_read_end", count=count, vocab=len(train_vocab))
    if str(config.latent_dim_policy) == "auto_vocab":
        selected_dim = _latent_dim_from_vocab_size(len(train_vocab))
        config = _config_with_latent_dim(config, selected_dim)
        embedder = build_residual_embedder(_make_residual_embedding_config(config, process_cfg))
        model = SSPMLowRankModel(_make_sspm_config(config, process_cfg))
    _stage_log(config, "embedding_fit_start", count=count, method=config.semantic_embedding_method)
    embedder.fit(train_sentences)
    _stage_log(config, "embedding_fit_end", count=count, method=config.semantic_embedding_method)
    _stage_log(config, "train_encode_start", count=count)
    for index, (fields, tokens) in enumerate(train_items, start=1):
        z = embedder.encode(tokens)
        contexts.append(model.make_context(fields))
        targets.append(z)
        model.update_states(fields, z)
        if progress_interval > 0 and index % progress_interval == 0:
            _stage_log(config, "train_encode_progress", count=index)
    _stage_log(config, "train_encode_end", count=len(train_items))
    if contexts:
        _stage_log(config, "sspm_train_start", count=len(contexts), epochs=config.sspm_epochs)
        model_training = model.train_batch(
            np.stack(contexts),
            np.stack(targets),
            log_prefix=f"[SSPM][{config.dataset}]",
        )
        _stage_log(config, "sspm_train_end", count=len(contexts))
    else:
        _stage_log(config, "sspm_train_skip", count=0)
        model_training = {}
    model.reset_state()
    model.training_stats = model_training
    return semantic, model, embedder, count


def calibrate_from_stream(
    rows,
    config: SlimConfig,
    semantic: SlimSemanticNLL,
    model: SSPMLowRankModel,
    embedder: ResidualEmbedder,
    process_cfg: ProcessSemanticConfig | None = None,
    process_audit: ProcessSemanticAudit | None = None,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Calibrate validation tail distributions without updating semantic train counts."""
    semantic_validation: list[float] = []
    residual_validation: list[float] = []
    count = 0
    progress_interval = int(config.progress_interval_events)
    model.reset_state()
    _stage_log(config, "validation_encode_start")
    for row in rows:
        if process_cfg is not None:
            _observe_process_semantic_audit(
                process_audit,
                "validation",
                row,
                config.dataset,
                process_cfg,
                config.max_tokens_per_node,
            )
        fields = row_fields(
            row,
            config.max_tokens_per_node,
            dataset=config.dataset,
            process_semantic_config=process_cfg,
        )
        z = _encode_row(embedder, row, config, process_cfg)
        semantic_score = _semantic_score(semantic, fields)
        residual_score = model.residual_score(model.predict(fields), z)
        semantic_validation.append(semantic_score)
        residual_validation.append(residual_score)
        model.update_states(fields, z)
        count += 1
        if progress_interval > 0 and count % progress_interval == 0:
            _stage_log(config, "validation_encode_progress", count=count)
    _stage_log(config, "validation_encode_end", count=count)
    semantic_scores = np.asarray(semantic_validation, dtype=np.float32)
    residual_scores = np.asarray(residual_validation, dtype=np.float32)
    model.reset_state()
    return semantic_scores, residual_scores, count


def stable_json_hash(payload: object) -> str:
    """Return a deterministic SHA-256 hash for a JSON-serializable payload."""
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def normalize_piece(value: object, max_len: int = 40) -> str:
    """Normalize a role/key fragment to a bounded lowercase token."""
    text = "" if value is None else str(value).strip().lower()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^a-z0-9_.:/|-]+", "_", text).strip("_")
    if not text:
        text = "unknown"
    limit = max(int(max_len), 1)
    return text[:limit]


def action_family(action: object) -> str:
    """Map raw event actions to a stable coarse action family."""
    text = normalize_piece(action, max_len=80).upper()
    if text in {"EVENT_READ"}:
        return "read"
    if text in {"EVENT_RECVFROM", "EVENT_RECVMSG", "EVENT_ACCEPT"}:
        return "recv"
    if text in {"EVENT_WRITE"}:
        return "write"
    if text in {"EVENT_SENDTO", "EVENT_SENDMSG", "EVENT_CONNECT"}:
        return "send"
    if text in {"EVENT_EXECUTE", "EVENT_CLONE"}:
        return "spawn"
    if text in {"EVENT_OPEN"}:
        return "open"
    if text in {"EVENT_FORK"}:
        return "fork"
    if text in {"EVENT_CLOSE"}:
        return "close"
    if text in {"EVENT_BOOT"}:
        return "boot"
    if text in {"EVENT_LSEEK"}:
        return "seek"
    if text in {"EVENT_CHANGE_PRINCIPAL"}:
        return "principal"
    if text in {"EVENT_MODIFY_PROCESS"}:
        return "modify"
    return "other"


RAW_ACTION_TOKENS = tuple(
    normalize_piece(action, max_len=80).lower()
    for action in sorted(ORTHRUS10_EVENT_TYPES)
)
RAW_ACTION_IDS = {token: index for index, token in enumerate(RAW_ACTION_TOKENS)}
RAW_ACTION_OTHER_ID = len(RAW_ACTION_IDS)


def raw_action_token(action: object) -> str:
    """Return the exact normalized event-action token used by slim residual semantics."""
    token = normalize_piece(action, max_len=80).lower()
    return token if token else "unknown"


def raw_action_id(action: object) -> int:
    """Return a stable ID for a raw event action, with an explicit unknown bucket."""
    return int(RAW_ACTION_IDS.get(raw_action_token(action), RAW_ACTION_OTHER_ID))


def split_summary_tokens(summary: object, max_tokens: int) -> tuple[str, ...]:
    """Return normalized bounded summary tokens."""
    limit = max(int(max_tokens), 0)
    if limit <= 0 or summary is None:
        return ()
    tokens: list[str] = []
    for match in _TOKEN_RE.finditer(str(summary).lower()):
        token = normalize_piece(match.group(0), max_len=40)
        if token != "unknown":
            tokens.append(token)
        if len(tokens) >= limit:
            break
    return tuple(tokens)


def role_head(
    kind: object,
    summary: object,
    max_tokens: int,
    dst_addr: object = "",
    dst_port: object = "",
) -> str:
    """Return a bounded role head, using coarse netflow scope and port for netflow NLL."""
    kind_token = normalize_piece(kind)
    if kind_token == "netflow":
        return netflow_nll_role(dst_addr, dst_port)
    tokens = split_summary_tokens(summary, max_tokens)
    if tokens:
        return "|".join((kind_token, *tokens))
    return kind_token


def _process_semantics_is_v1(config: ProcessSemanticConfig | None) -> bool:
    if config is None:
        return False
    return str(config.rules_version).strip().lower() in {
        "v1",
        "v2_coarse_nll",
        "v3_process_kind_nll",
    }


def _process_role_for_row(
    row: Mapping[str, Any],
    side: str,
    dataset: str,
    config: ProcessSemanticConfig | None,
    max_tokens_per_node: int,
) -> str:
    if not _process_semantics_is_v1(config):
        return role_head(
            "process",
            row.get(f"{side}_summary", row.get("process_name", "")),
            max_tokens_per_node,
        )
    assert config is not None
    result = normalize_process_semantics(
        dataset=dataset,
        path=row.get(f"{side}_process_path", ""),
        cmd=row.get(f"{side}_process_cmd", ""),
        config=config,
        max_tokens_per_node=max_tokens_per_node,
    )
    return result.nll_role


def _role_for_row_side(
    row: Mapping[str, Any],
    side: str,
    kind: str,
    dataset: str,
    process_semantic_config: ProcessSemanticConfig | None,
    max_tokens_per_node: int,
    summary_default: object = "",
    theia_netflow_policy: str = "scope_port",
) -> str:
    if kind == "process":
        return _process_role_for_row(
            row,
            side,
            dataset,
            process_semantic_config,
            max_tokens_per_node,
        )
    if is_clearscope_dataset(dataset) and kind == "netflow":
        return clearscope_netflow_nll_role()
    if is_clearscope_dataset(dataset) and kind == "file":
        return clearscope_file_nll_role(row.get(f"{side}_file_path", ""))
    if is_theia_dataset(dataset) and kind == "netflow":
        if str(theia_netflow_policy) == "fixed":
            return linux_netflow_fixed_nll_role()
        return linux_netflow_nll_role(
            row.get(f"{side}_addr", row.get("dst_addr", row.get("remote_ip", ""))),
            row.get(f"{side}_port", row.get("dst_port", row.get("remote_port", ""))),
        )
    if is_theia_dataset(dataset) and kind == "file":
        return linux_file_nll_role(row.get(f"{side}_file_path", ""))
    if is_cadets_dataset(dataset) and kind == "netflow":
        return freebsd_netflow_nll_role(
            row.get(f"{side}_addr", row.get("dst_addr", row.get("remote_ip", ""))),
            row.get(f"{side}_port", row.get("dst_port", row.get("remote_port", ""))),
        )
    if is_cadets_dataset(dataset) and kind == "file":
        return freebsd_file_nll_role()
    token_limit = max_tokens_per_node
    if kind == "file" and _process_semantics_is_v1(process_semantic_config):
        assert process_semantic_config is not None
        token_limit = process_semantic_config.file_nll_max_tokens
    return role_head(
        kind,
        row.get(f"{side}_summary", summary_default),
        token_limit,
        dst_addr=row.get("dst_addr", row.get("remote_ip", "")),
        dst_port=row.get("dst_port", row.get("remote_port", "")),
    )


def row_fields(
    row: Mapping[str, Any],
    max_tokens_per_node: int,
    dataset: str = "SYNTHETIC",
    process_semantic_config: ProcessSemanticConfig | None = None,
    theia_netflow_policy: str = "scope_port",
) -> dict[str, Any]:
    """Build the slim causal semantic fields for one event row."""
    action = row.get("action", "")
    object_type = row.get("object_type", "unknown")
    src_idx = int(row.get("src_idx", row.get("info_src", -1)))
    dst_idx = int(row.get("dst_idx", row.get("info_dst", -1)))
    info_src, info_dst, relation_id, info_src_type, info_dst_type = information_flow(
        src_idx,
        dst_idx,
        action,
        object_type,
    )
    relation_name = _relation_name(relation_id)
    object_kind = normalize_piece(object_type)
    src_kind = normalize_piece(row.get("src_kind", "process"))
    dst_kind = normalize_piece(row.get("dst_kind", object_kind))
    text = row.get("text", "")
    src_role = _role_for_row_side(
        row,
        "src",
        src_kind,
        dataset,
        process_semantic_config,
        max_tokens_per_node,
        summary_default=row.get("process_name", row.get("src_name", "")),
        theia_netflow_policy=theia_netflow_policy,
    )
    dst_role = _role_for_row_side(
        row,
        "dst",
        (
            "process"
            if dst_kind == "process"
            else (object_kind if object_kind != "unknown" else dst_kind)
        ),
        dataset,
        process_semantic_config,
        max_tokens_per_node,
        summary_default=text,
        theia_netflow_policy=theia_netflow_policy,
    )
    action_key = raw_action_token(action)
    return {
        "action": action_key,
        "action_id": raw_action_id(action),
        "object_type": object_kind,
        "src_role": src_role,
        "dst_role": dst_role,
        "relation": relation_name,
        "info_src": int(info_src),
        "info_dst": int(info_dst),
        "relation_id": int(relation_id),
        "info_src_type": int(info_src_type),
        "info_dst_type": int(info_dst_type),
        "action_given_src": (src_role, action_key),
        "dst_given_src_action": (src_role, action_key, dst_role),
        "relation_given_roles": (src_role, dst_role, relation_name),
    }


def _process_residual_text_for_row(
    row: Mapping[str, Any],
    side: str,
    dataset: str,
    process_semantic_config: ProcessSemanticConfig,
    max_tokens_per_node: int,
) -> str:
    return normalize_process_semantics(
        dataset=dataset,
        path=row.get(f"{side}_process_path", ""),
        cmd=row.get(f"{side}_process_cmd", ""),
        config=process_semantic_config,
        max_tokens_per_node=max_tokens_per_node,
    ).residual_text


def _clearscope_natural_node_tokens(row: Mapping[str, Any], side: str) -> tuple[str, ...]:
    kind = normalize_piece(row.get(f"{side}_kind", ""))
    if kind == "process":
        return android_process_natural_tokens(row.get(f"{side}_process_cmd", ""))
    if kind == "file":
        return clearscope_file_natural_tokens(row.get(f"{side}_file_path", ""))
    if kind == "netflow":
        return clearscope_netflow_natural_tokens()
    return (kind or "unknown",)


def _clearscope_natural_residual_text(row: Mapping[str, Any]) -> str:
    action = raw_action_token(row.get("action", "unknown"))
    tokens = [
        *_clearscope_natural_node_tokens(row, "src"),
        action,
        *_clearscope_natural_node_tokens(row, "dst"),
    ]
    return " ".join(str(token) for token in tokens if str(token).strip())


def _theia_natural_node_tokens(
    row: Mapping[str, Any],
    side: str,
    theia_netflow_policy: str = "scope_port",
) -> tuple[str, ...]:
    kind = normalize_piece(row.get(f"{side}_kind", ""))
    if kind == "process":
        return linux_process_natural_tokens(
            row.get(f"{side}_process_path", ""),
            row.get(f"{side}_process_cmd", ""),
        )
    if kind == "file":
        return linux_file_natural_tokens(row.get(f"{side}_file_path", ""))
    if kind == "netflow":
        if str(theia_netflow_policy) == "fixed":
            return linux_netflow_fixed_natural_tokens()
        return linux_netflow_natural_tokens(
            row.get(f"{side}_addr", row.get("dst_addr", row.get("remote_ip", ""))),
        )
    return (kind or "unknown",)


def _theia_natural_residual_text(
    row: Mapping[str, Any],
    theia_netflow_policy: str = "scope_port",
) -> str:
    action = raw_action_token(row.get("action", "unknown"))
    tokens = [
        *_theia_natural_node_tokens(row, "src", theia_netflow_policy),
        action,
        *_theia_natural_node_tokens(row, "dst", theia_netflow_policy),
    ]
    return " ".join(str(token) for token in tokens if str(token).strip())


def _cadets_natural_node_tokens(row: Mapping[str, Any], side: str) -> tuple[str, ...]:
    kind = normalize_piece(row.get(f"{side}_kind", ""))
    if kind == "process":
        return freebsd_process_natural_tokens(row.get(f"{side}_process_cmd", ""))
    if kind == "file":
        return freebsd_file_natural_tokens()
    if kind == "netflow":
        return freebsd_netflow_natural_tokens(
            row.get(f"{side}_addr", row.get("dst_addr", row.get("remote_ip", ""))),
        )
    return (kind or "unknown",)


def _cadets_natural_residual_text(row: Mapping[str, Any]) -> str:
    action = raw_action_token(row.get("action", "unknown"))
    tokens = [
        *_cadets_natural_node_tokens(row, "src"),
        action,
        *_cadets_natural_node_tokens(row, "dst"),
    ]
    return " ".join(str(token) for token in tokens if str(token).strip())


def _observe_process_semantic_audit(
    audit: ProcessSemanticAudit | None,
    split: str,
    row: Mapping[str, Any],
    dataset: str,
    process_cfg: ProcessSemanticConfig,
    max_tokens_per_node: int,
) -> None:
    if audit is None:
        return
    object_kind = normalize_piece(row.get("object_type", "unknown"))
    side_defaults = {"src": "process", "dst": object_kind}
    for side in ("src", "dst"):
        kind = normalize_piece(row.get(f"{side}_kind", side_defaults[side]))
        if kind != "process":
            continue
        result = normalize_process_semantics(
            dataset=dataset,
            path=row.get(f"{side}_process_path", ""),
            cmd=row.get(f"{side}_process_cmd", ""),
            config=process_cfg,
            max_tokens_per_node=max_tokens_per_node,
        )
        audit.observe(
            split=split,
            event_index=int(row.get("event_index", -1)),
            node_id=int(row.get(f"{side}_idx", -1)),
            path=row.get(f"{side}_process_path", ""),
            cmd=row.get(f"{side}_process_cmd", ""),
            semantic=result,
        )


def residual_text(
    row: Mapping[str, Any],
    dataset: str = "SYNTHETIC",
    process_semantic_config: ProcessSemanticConfig | None = None,
    max_tokens_per_node: int = 8,
    theia_netflow_policy: str = "scope_port",
) -> str:
    """Return residual text, using exact IP only for netflow rows."""
    if is_clearscope_dataset(dataset):
        return _clearscope_natural_residual_text(row)
    if is_theia_dataset(dataset):
        return _theia_natural_residual_text(row, theia_netflow_policy)
    if is_cadets_dataset(dataset):
        return _cadets_natural_residual_text(row)
    object_kind = normalize_piece(row.get("object_type", "unknown"))
    src_kind = normalize_piece(row.get("src_kind", "process"))
    dst_kind = normalize_piece(row.get("dst_kind", object_kind))
    parts = [
        f"action:{normalize_piece(row.get('action', 'unknown'))}",
        f"object:{object_kind}",
    ]
    if src_kind == "process" and _process_semantics_is_v1(process_semantic_config):
        assert process_semantic_config is not None
        parts.append(
            _process_residual_text_for_row(
                row,
                "src",
                dataset,
                process_semantic_config,
                max_tokens_per_node,
            ),
        )
    else:
        parts.extend(
            [
                f"a_{src_kind}",
                str(row.get("src_summary", row.get("process_name", ""))),
            ],
        )
    if object_kind == "netflow":
        netflow_text = (
            clearscope_netflow_residual_text()
            if is_clearscope_dataset(dataset)
            else _netflow_residual_text(row.get("dst_addr", row.get("remote_ip", "")))
        )
        parts.extend(
            [
                "o_netflow",
                netflow_text,
            ],
        )
        return " ".join(part for part in parts if str(part).strip())
    if is_clearscope_dataset(dataset) and (object_kind == "file" or dst_kind == "file"):
        parts.append(clearscope_file_residual_text(row.get("dst_file_path", "")))
        return " ".join(str(part) for part in parts if str(part).strip())
    if (
        (object_kind == "process" or dst_kind == "process")
        and _process_semantics_is_v1(process_semantic_config)
    ):
        assert process_semantic_config is not None
        parts.append(
            _process_residual_text_for_row(
                row,
                "dst",
                dataset,
                process_semantic_config,
                max_tokens_per_node,
            ),
        )
        return " ".join(str(part) for part in parts if str(part).strip())
    parts.append(str(row.get("dst_summary", row.get("dst_name", row.get("text", "")))))
    return " ".join(str(part) for part in parts if str(part).strip())


class SlimSemanticNLL:
    """Online prequential NLL helper for the three slim semantic conditionals."""

    def __init__(self, smoothing: float = 1.0) -> None:
        if float(smoothing) <= 0.0:
            raise ValueError("smoothing must be positive")
        self.smoothing = float(smoothing)
        self._context_counts: dict[str, Counter[tuple[Any, ...]]] = {
            "action_given_src": Counter(),
            "dst_given_src_action": Counter(),
            "relation_given_roles": Counter(),
        }
        self._joint_counts: dict[str, Counter[tuple[Any, ...]]] = {
            "action_given_src": Counter(),
            "dst_given_src_action": Counter(),
            "relation_given_roles": Counter(),
        }
        self._value_counts: dict[str, Counter[Any]] = {
            "action_given_src": Counter(),
            "dst_given_src_action": Counter(),
            "relation_given_roles": Counter(),
        }

    @staticmethod
    def field_keys() -> tuple[str, str, str]:
        """Return the only NLL fields used by slim causal semantics."""
        return NLL_FIELD_NAMES

    def score(self, fields: Mapping[str, Any]) -> dict[str, float]:
        """Score fields with pre-update empirical conditional NLL values."""
        return {name: self._score_one(name, fields) for name in NLL_FIELD_NAMES}

    def update(self, fields: Mapping[str, Any]) -> None:
        """Update conditional counts after caller-side scoring."""
        for name in NLL_FIELD_NAMES:
            context, value, joint = self._parts(name, fields)
            self._context_counts[name][context] += 1
            self._joint_counts[name][joint] += 1
            self._value_counts[name][value] += 1

    def score_update(self, fields: Mapping[str, Any]) -> dict[str, float]:
        """Score with current counts, then update counts for this event."""
        scores = self.score(fields)
        self.update(fields)
        return scores

    def state_dict(self) -> dict[str, Any]:
        """Return explicit train-only semantic count state for cache persistence."""
        return {
            "smoothing": float(self.smoothing),
            "context_counts": _counter_tree_to_lists(self._context_counts),
            "joint_counts": _counter_tree_to_lists(self._joint_counts),
            "value_counts": _counter_tree_to_lists(self._value_counts),
        }

    @classmethod
    def from_state_dict(cls, state: Mapping[str, Any]) -> "SlimSemanticNLL":
        """Restore semantic count state from an explicit cache payload."""
        model = cls(float(state["smoothing"]))
        model._context_counts = _counter_tree_from_lists(state["context_counts"])
        model._joint_counts = _counter_tree_from_lists(state["joint_counts"])
        model._value_counts = _counter_tree_from_lists(state["value_counts"])
        return model

    def _score_one(self, name: str, fields: Mapping[str, Any]) -> float:
        context, _value, joint = self._parts(name, fields)
        context_count = self._context_counts[name][context]
        joint_count = self._joint_counts[name][joint]
        support = max(len(self._value_counts[name]), 1)
        probability = (joint_count + self.smoothing) / (
            context_count + self.smoothing * support
        )
        return float(-math.log(max(probability, 1e-300)))

    def _parts(
        self,
        name: str,
        fields: Mapping[str, Any],
    ) -> tuple[tuple[Any, ...], Any, tuple[Any, ...]]:
        if name == "action_given_src":
            src = fields["src_role"]
            value = fields["action"]
            context = (src,)
        elif name == "dst_given_src_action":
            src = fields["src_role"]
            action = fields["action"]
            value = fields["dst_role"]
            context = (src, action)
        elif name == "relation_given_roles":
            src = fields["src_role"]
            dst = fields["dst_role"]
            value = fields["relation"]
            context = (src, dst)
        else:
            raise KeyError(f"unsupported slim NLL field: {name}")
        return context, value, (*context, value)


def empirical_tail_score(value: float, sorted_scores: Sequence[float]) -> float:
    """Return empirical validation-tail surprisal using (ge_count + 1) smoothing."""
    scores = _checked_sorted_scores(sorted_scores)
    val = float(value)
    if not math.isfinite(val):
        raise ValueError("value must be finite")
    first_ge = bisect.bisect_left(scores, val)
    ge_count = len(scores) - first_ge
    probability = (ge_count + 1.0) / (len(scores) + 1.0)
    return float(-math.log(probability))


def _empirical_tail_score_compact(value: float, sorted_scores: np.ndarray) -> float:
    val = float(value)
    if not math.isfinite(val):
        raise ValueError("value must be finite")
    count = int(sorted_scores.size)
    if count <= 0:
        raise ValueError("validation scores must not be empty")
    first_ge = int(np.searchsorted(sorted_scores, val, side="left"))
    ge_count = count - first_ge
    probability = (ge_count + 1.0) / (count + 1.0)
    return float(-math.log(probability))


def event_threshold_from_budget(
    sorted_scores: Sequence[float],
    expected_budget: float,
    horizon_events: int,
) -> float:
    """Return a validation empirical-tail threshold for an expected alert budget."""
    scores = _checked_sorted_scores(sorted_scores)
    horizon = int(horizon_events)
    if horizon <= 0:
        raise ValueError("horizon_events must be positive")
    budget = float(expected_budget)
    if not math.isfinite(budget) or budget <= 0.0:
        return float("inf")
    target_rate = min(max(budget / float(horizon), 0.0), 1.0)
    if target_rate >= 1.0:
        return float(scores[0])
    quantile = 1.0 - target_rate
    return float(np.quantile(np.asarray(scores, dtype=np.float64), quantile, method="higher"))


def event_threshold_from_quantile(
    sorted_scores: Sequence[float],
    quantile: float,
) -> float:
    """Return a validation threshold at a fixed empirical quantile."""
    scores = _checked_sorted_scores(sorted_scores)
    q = float(quantile)
    if not math.isfinite(q):
        raise ValueError("event threshold quantile must be finite")
    q = min(max(q, 0.0), 1.0)
    return float(np.quantile(np.asarray(scores, dtype=np.float64), q, method="higher"))


def event_threshold_from_mode(
    sorted_scores: Sequence[float],
    expected_budget: float,
    horizon_events: int,
    threshold_mode: str,
    fixed_quantile: float,
) -> float:
    """Return the validation-only event threshold for the requested ablation mode."""
    mode = str(threshold_mode or "budget").strip().lower()
    if mode in {"budget", "adaptive_rate"}:
        return event_threshold_from_budget(sorted_scores, expected_budget, horizon_events)
    if mode == "quantile":
        return event_threshold_from_quantile(sorted_scores, fixed_quantile)
    if mode == "max":
        scores = _checked_sorted_scores(sorted_scores)
        return float(scores[-1])
    raise ValueError(f"unknown event_threshold_mode: {threshold_mode}")


def derive_event_calibration(
    validation_semantic_scores: Sequence[float],
    validation_residual_scores: Sequence[float],
    event_score_mode: str,
    expected_budget: float,
    horizon_events: int,
    semantic_sorted: Sequence[float] | None = None,
    residual_sorted: Sequence[float] | None = None,
    threshold_mode: str = "budget",
    fixed_quantile: float = 0.999,
) -> EventCalibration:
    """Derive event-mode calibration from paired raw validation scores at runtime."""
    semantic_raw = np.asarray(validation_semantic_scores, dtype=np.float32)
    residual_raw = np.asarray(validation_residual_scores, dtype=np.float32)
    if semantic_raw.shape != residual_raw.shape:
        raise ValueError("paired validation score arrays must have the same length")
    if semantic_raw.size == 0:
        raise ValueError("paired validation score arrays must not be empty")
    sem_sorted = (
        _compact_sorted_scores(semantic_sorted)
        if semantic_sorted is not None
        else _compact_sorted_scores(semantic_raw)
    )
    res_sorted = (
        _compact_sorted_scores(residual_sorted)
        if residual_sorted is not None
        else _compact_sorted_scores(residual_raw)
    )
    event_values = np.empty((int(semantic_raw.size),), dtype=np.float32)
    for index in range(int(semantic_raw.size)):
        semantic_tail = _empirical_tail_score_compact(float(semantic_raw[index]), sem_sorted)
        residual_tail = _empirical_tail_score_compact(float(residual_raw[index]), res_sorted)
        event_values[index] = np.float32(
            _event_score_from_tails(semantic_tail, residual_tail, event_score_mode),
        )
    event_sorted = _compact_sorted_scores(event_values)
    threshold = event_threshold_from_mode(
        event_sorted,
        expected_budget,
        horizon_events,
        threshold_mode,
        fixed_quantile,
    )
    summary: dict[str, float | int] = {
        "count": int(event_values.size),
        "min": float(np.min(event_values)),
        "max": float(np.max(event_values)),
        "mean": float(np.mean(event_values)),
        "std": float(np.std(event_values)),
        "threshold": float(threshold),
        "threshold_mode": str(threshold_mode),
        "threshold_quantile": float(fixed_quantile),
    }
    return EventCalibration(
        sem_sorted,
        res_sorted,
        event_values,
        event_sorted,
        float(threshold),
        summary,
    )


def _fingerprint_split_metadata(
    values: Mapping[str, Any],
    split_metadata: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if split_metadata is not None:
        metadata = dict(split_metadata)
    elif _has_inline_split_metadata(values):
        metadata = dict(values)
    else:
        dataset = str(values.get("dataset", SlimConfig.dataset))
        slim_split_override = bool(
            values.get("slim_split_override", SlimConfig.slim_split_override),
        )
        try:
            config = SlimConfig(
                dataset=dataset,
                slim_split_override=slim_split_override,
            )
            metadata = _resolve_db_split_metadata(config, _cfg_for_dataset(dataset))
        except Exception:
            metadata = _resolve_slim_split_metadata(
                dataset,
                "",
                [],
                [],
                [],
                slim_split_override,
            )
    return {
        "split_source": str(metadata.get("split_source", "config")),
        "slim_split_override": bool(
            metadata.get("slim_split_override", SlimConfig.slim_split_override),
        ),
        "year_month": str(metadata.get("year_month", "")),
        "train_days": _int_list(metadata.get("train_days", [])),
        "validation_days": _int_list(metadata.get("validation_days", [])),
        "test_days": _int_list(metadata.get("test_days", [])),
    }


def _has_inline_split_metadata(values: Mapping[str, Any]) -> bool:
    return any(
        key in values
        for key in (
            "split_source",
            "year_month",
            "train_days",
            "validation_days",
            "test_days",
        )
    )


def _eval_split_metadata(
    config: SlimConfig,
    split_metadata: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if split_metadata is not None:
        metadata = dict(split_metadata)
    else:
        metadata = _fingerprint_split_metadata(_config_values(config), None)
    payload = {
        "split_source": str(metadata.get("split_source", "config")),
        "slim_split_override": bool(
            metadata.get("slim_split_override", config.slim_split_override),
        ),
        "slim_split_override_applied": bool(
            metadata.get(
                "slim_split_override_applied",
                metadata.get("split_source") == "slim_split_override",
            ),
        ),
        "year_month": str(metadata.get("year_month", "")),
        "train_days": _int_list(metadata.get("train_days", [])),
        "validation_days": _int_list(metadata.get("validation_days", [])),
        "test_days": _int_list(metadata.get("test_days", [])),
    }
    if "split_override_reason" in metadata:
        payload["split_override_reason"] = str(metadata["split_override_reason"])
    payload["split_override"] = (
        _slim_split_override_days(config.dataset)
        if payload["slim_split_override_applied"]
        else {}
    )
    return payload


def model_fingerprint_payload(
    args_or_dict: object,
    split_metadata: Mapping[str, Any] | None = None,
    process_semantic_config: ProcessSemanticConfig | None = None,
) -> dict[str, Any]:
    """Return only train/validation artifact-affecting configuration fields."""
    values = _config_values(args_or_dict)
    dataset = str(values.get("dataset", SlimConfig.dataset))
    payload = {
        "cache_schema_version": CACHE_SCHEMA_VERSION,
        "cache_scope": "train_validation_base_scores",
        "method_version": METHOD_VERSION,
        "dataset": dataset,
        "max_train_events": int(values.get("max_train_events", SlimConfig.max_train_events)),
        "max_ref_events": int(values.get("max_ref_events", SlimConfig.max_ref_events)),
        "max_tokens_per_node": int(
            values.get("max_tokens_per_node", SlimConfig.max_tokens_per_node),
        ),
        "nll_fields": list(NLL_FIELD_NAMES),
        "network_semantic_rules_version": NETWORK_SEMANTIC_RULES_VERSION,
        "latent_dim": int(values.get("latent_dim", SlimConfig.latent_dim)),
        "rank": int(values.get("rank", SlimConfig.rank)),
        "tau": [int(value) for value in DEFAULT_TAU],
        "loss": SSPM_LOSS_VERSION,
        "clearscope_semantic_rules_version": (
            CLEARSCOPE_SEMANTIC_RULES_VERSION
            if is_clearscope_dataset(dataset)
            else ""
        ),
        "theia_semantic_rules_version": (
            THEIA_SEMANTIC_RULES_VERSION
            if is_theia_dataset(dataset)
            else ""
        ),
        "cadets_semantic_rules_version": (
            CADETS_SEMANTIC_RULES_VERSION
            if is_cadets_dataset(dataset)
            else ""
        ),
        "sspm_batch_size": int(values.get("sspm_batch_size", SlimConfig.sspm_batch_size)),
        "sspm_learning_rate": float(
            values.get("sspm_learning_rate", SlimConfig.sspm_learning_rate),
        ),
        "sspm_l2": float(values.get("sspm_l2", SlimConfig.sspm_l2)),
        "sspm_epochs": int(values.get("sspm_epochs", SlimConfig.sspm_epochs)),
        "sspm_early_stop_min_delta": float(
            values.get(
                "sspm_early_stop_min_delta",
                SlimConfig.sspm_early_stop_min_delta,
            ),
        ),
        "sspm_early_stop_patience": int(
            values.get(
                "sspm_early_stop_patience",
                SlimConfig.sspm_early_stop_patience,
            ),
        ),
        "sspm_context_mode": str(
            values.get("sspm_context_mode", SlimConfig.sspm_context_mode),
        ),
        "sspm_global_context_mode": str(
            values.get("sspm_global_context_mode", SlimConfig.sspm_global_context_mode),
        ),
        "state_memory_mode": str(values.get("state_memory_mode", SlimConfig.state_memory_mode)),
        "max_exact_states": int(values.get("max_exact_states", SlimConfig.max_exact_states)),
        "min_inactive_events": int(
            values.get("min_inactive_events", SlimConfig.min_inactive_events),
        ),
        "prototype_count": int(values.get("prototype_count", SlimConfig.prototype_count)),
        "prototype_update_alpha": float(
            values.get("prototype_update_alpha", SlimConfig.prototype_update_alpha),
        ),
        "action_count": int(values.get("action_count", SlimConfig.action_count)),
        "latent_dim_policy": str(
            values.get("latent_dim_policy", SlimConfig.latent_dim_policy),
        ),
        "semantic_embedding_method": str(
            values.get("semantic_embedding_method", SlimConfig.semantic_embedding_method),
        ),
        "theia_netflow_policy": str(
            values.get("theia_netflow_policy", SlimConfig.theia_netflow_policy),
        ),
        "word2vec_window": int(values.get("word2vec_window", SlimConfig.word2vec_window)),
        "word2vec_min_count": int(
            values.get("word2vec_min_count", SlimConfig.word2vec_min_count),
        ),
        "word2vec_sg": int(values.get("word2vec_sg", SlimConfig.word2vec_sg)),
        "word2vec_negative": int(
            values.get("word2vec_negative", SlimConfig.word2vec_negative),
        ),
        "word2vec_epochs": int(values.get("word2vec_epochs", SlimConfig.word2vec_epochs)),
        "word2vec_workers": int(values.get("word2vec_workers", SlimConfig.word2vec_workers)),
        "word2vec_seed": int(values.get("word2vec_seed", SlimConfig.word2vec_seed)),
        "word2vec_oov_policy": str(
            values.get("word2vec_oov_policy", SlimConfig.word2vec_oov_policy),
        ),
        "doc2vec_window": int(values.get("doc2vec_window", SlimConfig.doc2vec_window)),
        "doc2vec_min_count": int(
            values.get("doc2vec_min_count", SlimConfig.doc2vec_min_count),
        ),
        "doc2vec_dm": int(values.get("doc2vec_dm", SlimConfig.doc2vec_dm)),
        "doc2vec_negative": int(
            values.get("doc2vec_negative", SlimConfig.doc2vec_negative),
        ),
        "doc2vec_epochs": int(values.get("doc2vec_epochs", SlimConfig.doc2vec_epochs)),
        "doc2vec_workers": int(values.get("doc2vec_workers", SlimConfig.doc2vec_workers)),
        "doc2vec_seed": int(values.get("doc2vec_seed", SlimConfig.doc2vec_seed)),
        "doc2vec_infer_epochs": int(
            values.get("doc2vec_infer_epochs", SlimConfig.doc2vec_infer_epochs),
        ),
        "doc2vec_infer_alpha": float(
            values.get("doc2vec_infer_alpha", SlimConfig.doc2vec_infer_alpha),
        ),
        "process_semantics": _effective_process_semantic_fingerprint(
            dataset,
            process_semantic_config,
        ),
        "tail_normalization": TAIL_NORMALIZATION_VERSION,
    }
    payload.update(_fingerprint_split_metadata(values, split_metadata))
    return payload


def _legacy_event_mode_fingerprint_payload(
    args_or_dict: object,
    split_metadata: Mapping[str, Any] | None = None,
    process_semantic_config: ProcessSemanticConfig | None = None,
) -> dict[str, Any]:
    values = _config_values(args_or_dict)
    payload = model_fingerprint_payload(
        args_or_dict,
        split_metadata=split_metadata,
        process_semantic_config=process_semantic_config,
    )
    payload.pop("cache_scope", None)
    payload["event_score_mode"] = str(
        values.get("event_score_mode", SlimConfig.event_score_mode),
    )
    return payload


def _effective_process_semantic_fingerprint(
    dataset: str,
    process_cfg: ProcessSemanticConfig | None,
) -> dict[str, Any]:
    if process_cfg is None or str(process_cfg.rules_version).lower() == "legacy":
        return {"process_semantic_rules_version": "legacy"}
    return {
        "process_semantic_rules_version": str(process_cfg.rules_version),
        "dataset_os_profile": resolve_dataset_profile(dataset, process_cfg),
        "process_nll_max_tokens": int(process_cfg.process_nll_max_tokens),
        "process_residual_max_tokens": int(process_cfg.process_residual_max_tokens),
        "path_parent_depth": int(process_cfg.path_parent_depth),
        "package_namespace_segments": int(process_cfg.package_namespace_segments),
        "package_component_index": int(process_cfg.package_component_index),
        "file_nll_max_tokens": int(process_cfg.file_nll_max_tokens),
        "semantic_sketch_latent_dim": int(process_cfg.semantic_sketch_latent_dim),
        "semantic_sketch_max_tokens": int(process_cfg.semantic_sketch_max_tokens),
    }


def cache_path(cache_dir: str | os.PathLike[str], dataset: object, fingerprint: object) -> Path:
    """Return the deterministic precompute cache path for a dataset and fingerprint."""
    dataset_text = str(dataset).strip() or "unknown"
    safe_dataset = re.sub(r"[^A-Za-z0-9_.-]+", "_", dataset_text).strip("._-")
    if not safe_dataset:
        safe_dataset = "unknown"
    fingerprint_text = str(fingerprint).strip()
    if not fingerprint_text:
        raise ValueError("fingerprint must not be empty")
    return Path(cache_dir) / f"{safe_dataset}_{fingerprint_text}.pkl"


def leakage_contract() -> dict[str, bool]:
    """Return the cache leakage contract for train/validation-only artifacts."""
    return {
        "contains_train_artifacts": True,
        "contains_validation_unlabeled_calibration": True,
        "contains_test_scores": False,
        "contains_test_labels": False,
        "contains_test_rankings": False,
        "ground_truth_used": False,
    }


def _cache_mode_writes_base_cache(cache_mode: str) -> bool:
    return str(cache_mode) in {"write", "auto", "force"}


def _cache_info_payload(
    *,
    cache_scope: str = "train_validation_base_scores",
    cache_path: str = "",
    cache_fingerprint: str = "",
    cache_hit: bool = False,
    cache_mode: str = "off",
    event_score_mode_in_fingerprint: bool = False,
    validation_event_scores_derived_at_runtime: bool = True,
    validation_paired_raw_scores_cached: bool = False,
    legacy_event_mode_cache: bool = False,
    train_validation_reused_from_cache: bool = False,
    train_rows_processed: int = 0,
    validation_rows_processed: int = 0,
    validation_event_score_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return normalized cache metadata for eval JSON."""
    return {
        "cache_scope": str(cache_scope),
        "cache_path": str(cache_path),
        "cache_fingerprint": str(cache_fingerprint),
        "cache_hit": bool(cache_hit),
        "cache_mode": str(cache_mode),
        "event_score_mode_in_fingerprint": bool(event_score_mode_in_fingerprint),
        "node_pool_score_mode_in_fingerprint": False,
        "validation_event_scores_derived_at_runtime": bool(
            validation_event_scores_derived_at_runtime,
        ),
        "validation_paired_raw_scores_cached": bool(validation_paired_raw_scores_cached),
        "legacy_event_mode_cache": bool(legacy_event_mode_cache),
        "train_validation_reused_from_cache": bool(train_validation_reused_from_cache),
        "train_rows_processed": int(train_rows_processed),
        "validation_rows_processed": int(validation_rows_processed),
        "validation_event_score_summary": dict(validation_event_score_summary or {}),
        "mode": str(cache_mode),
        "hit": bool(cache_hit),
        "path": str(cache_path),
        "fingerprint": str(cache_fingerprint),
    }


def build_cache_payload(
    args_or_dict: object,
    semantic: SlimSemanticNLL,
    model: SSPMLowRankModel,
    validation_semantic_scores: Sequence[float],
    validation_residual_scores: Sequence[float],
    train_count: int,
    validation_count: int,
    split_metadata: Mapping[str, Any] | None = None,
    process_semantic_config: ProcessSemanticConfig | None = None,
    embedder: ResidualEmbedder | None = None,
) -> dict[str, Any]:
    """Build a label-free train/validation precompute cache payload."""
    semantic_raw = np.asarray(validation_semantic_scores, dtype=np.float32)
    residual_raw = np.asarray(validation_residual_scores, dtype=np.float32)
    if semantic_raw.shape != residual_raw.shape:
        raise ValueError("paired validation score arrays must have the same length")
    if int(validation_count) != int(semantic_raw.size):
        raise ValueError("validation_count must equal paired score length")
    fingerprint_payload = model_fingerprint_payload(
        args_or_dict,
        split_metadata=split_metadata,
        process_semantic_config=process_semantic_config,
    )
    if embedder is None:
        cfg = SlimConfig(**_config_values(args_or_dict))
        embedder = build_residual_embedder(
            _make_residual_embedding_config(cfg, process_semantic_config),
        )
        embedder.fit([])
    payload = {
        "schema": CACHE_SCHEMA_VERSION,
        "method": METHOD_VERSION,
        "cache_scope": "train_validation_base_scores",
        "dataset": fingerprint_payload["dataset"],
        "fingerprint_payload": fingerprint_payload,
        "leakage_contract": leakage_contract(),
        "semantic": semantic.state_dict(),
        "model": model.state_dict(),
        "embedder": embedder.state_dict(),
        "validation_semantic_scores": semantic_raw,
        "validation_residual_scores": residual_raw,
        "validation_semantic_sorted": _compact_sorted_scores(semantic_raw),
        "validation_residual_sorted": _compact_sorted_scores(residual_raw),
        "train_count": int(train_count),
        "validation_count": int(validation_count),
    }
    validate_cache_payload(payload)
    return payload


def write_cache(path: str | os.PathLike[str], payload: Mapping[str, Any]) -> None:
    """Atomically write a validated precompute cache payload with pickle."""
    validate_cache_payload(payload)
    cache_file = Path(path)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = cache_file.with_name(
        f".{cache_file.name}.{os.getpid()}.{time.time_ns()}.tmp",
    )
    try:
        with tmp_file.open("wb") as handle:
            pickle.dump(dict(payload), handle, protocol=pickle.HIGHEST_PROTOCOL)
            handle.flush()
            os.fsync(handle.fileno())
        with tmp_file.open("rb") as handle:
            written_payload = pickle.load(handle)
        if not isinstance(written_payload, dict):
            raise TypeError("cache payload must be a dict")
        validate_cache_payload(written_payload)
        os.replace(tmp_file, cache_file)
    finally:
        if tmp_file.exists():
            tmp_file.unlink()


def read_cache(
    path: str | os.PathLike[str],
    expected_fingerprint_payload: Mapping[str, Any] | None = None,
    expected_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Read and validate a precompute cache payload from pickle."""
    with Path(path).open("rb") as handle:
        payload = pickle.load(handle)
    if not isinstance(payload, dict):
        raise TypeError("cache payload must be a dict")
    validate_cache_payload(payload)
    if payload.get("schema") != CACHE_SCHEMA_VERSION:
        raise ValueError("cache schema mismatch")
    if payload.get("method") != METHOD_VERSION:
        raise ValueError("cache method mismatch")
    if expected_fingerprint_payload is not None:
        expected_payload = dict(expected_fingerprint_payload)
        actual_payload = payload.get("fingerprint_payload")
        if actual_payload != expected_payload:
            raise ValueError(
                f"cache fingerprint payload mismatch for {path}: "
                f"expected={expected_payload!r} actual={actual_payload!r}",
            )
    if expected_fingerprint is not None:
        actual_fingerprint = stable_json_hash(payload.get("fingerprint_payload", {}))
        if actual_fingerprint != str(expected_fingerprint):
            raise ValueError(
                f"cache fingerprint mismatch for {path}: "
                f"expected={expected_fingerprint} actual={actual_fingerprint}",
            )
    return payload


def _is_legacy_event_mode_cache(payload: Mapping[str, Any]) -> bool:
    """Return true for pre-base-cache payloads that cached event-mode scores."""
    return (
        payload.get("cache_scope") in {None, "", "legacy_event_mode_cache"}
        and "validation_event_sorted" in payload
        and "validation_semantic_scores" not in payload
    )


def _legacy_cache_event_score_mode(payload: Mapping[str, Any]) -> str:
    fingerprint_payload = payload.get("fingerprint_payload", {})
    if isinstance(fingerprint_payload, Mapping):
        return str(fingerprint_payload.get("event_score_mode", ""))
    return str(payload.get("event_score_mode", ""))


def _restore_cache_artifacts(
    payload: Mapping[str, Any],
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None = None,
) -> dict[str, Any]:
    """Restore train/validation cache artifacts and drop the source payload reference."""
    semantic = SlimSemanticNLL.from_state_dict(payload["semantic"])
    model = SSPMLowRankModel.from_state_dict(payload["model"])
    embedder = build_residual_embedder(_make_residual_embedding_config(config, process_cfg))
    if payload.get("cache_scope") == "train_validation_base_scores":
        validation_semantic_scores = np.asarray(
            payload["validation_semantic_scores"],
            dtype=np.float32,
        )
        validation_residual_scores = np.asarray(
            payload["validation_residual_scores"],
            dtype=np.float32,
        )
        validation_semantic_sorted = _compact_sorted_scores(
            payload.get("validation_semantic_sorted", validation_semantic_scores),
        )
        validation_residual_sorted = _compact_sorted_scores(
            payload.get("validation_residual_sorted", validation_residual_scores),
        )
        restored = {
            "semantic": semantic,
            "model": model,
            "embedder": embedder,
            "validation_semantic_scores": validation_semantic_scores,
            "validation_residual_scores": validation_residual_scores,
            "validation_semantic_sorted": validation_semantic_sorted,
            "validation_residual_sorted": validation_residual_sorted,
            "semantic_scores": validation_semantic_sorted,
            "residual_scores": validation_residual_sorted,
            "train_count": int(payload.get("train_count", 0)),
            "validation_count": int(payload.get("validation_count", 0)),
            "cache_scope": "train_validation_base_scores",
            "payload": None,
            "released_payload": True,
        }
        payload = None
        return restored
    restored = {
        "semantic": semantic,
        "model": model,
        "embedder": embedder,
        "semantic_scores": _compact_sorted_scores(payload["validation_semantic_sorted"]),
        "residual_scores": _compact_sorted_scores(payload["validation_residual_sorted"]),
        "event_scores": _compact_sorted_scores(payload["validation_event_sorted"]),
        "train_count": int(payload.get("train_count", 0)),
        "validation_count": int(payload.get("validation_count", 0)),
        "cache_scope": "legacy_event_mode_cache",
        "payload": None,
        "released_payload": True,
    }
    payload = None
    return restored


def validate_cache_payload(payload: Mapping[str, Any]) -> None:
    """Reject cache payloads containing test scores, labels, rankings, or ground truth."""
    if not isinstance(payload, Mapping):
        raise TypeError("cache payload must be a mapping")
    _validate_cache_payload_recursive(payload, ())
    _validate_base_cache_payload(payload)
    _validate_cache_state_shapes(payload)


def _validate_base_cache_payload(payload: Mapping[str, Any]) -> None:
    if payload.get("cache_scope") != "train_validation_base_scores":
        return
    for key in _BASE_CACHE_FORBIDDEN_KEYS:
        if key in payload:
            raise ValueError(f"base cache must not contain {key}")
    semantic_scores = np.asarray(payload.get("validation_semantic_scores"), dtype=np.float32)
    residual_scores = np.asarray(payload.get("validation_residual_scores"), dtype=np.float32)
    if semantic_scores.size == 0 or residual_scores.size == 0:
        raise ValueError("base cache paired validation scores must not be empty")
    if semantic_scores.shape != residual_scores.shape:
        raise ValueError("base cache paired validation score shapes differ")
    if not bool(np.all(np.isfinite(semantic_scores))) or not bool(
        np.all(np.isfinite(residual_scores)),
    ):
        raise ValueError("base cache paired validation scores must be finite")
    if int(payload.get("validation_count", -1)) != int(semantic_scores.size):
        raise ValueError("validation_count mismatch")
    semantic_sorted = np.asarray(
        payload.get("validation_semantic_sorted", _compact_sorted_scores(semantic_scores)),
        dtype=np.float32,
    )
    residual_sorted = np.asarray(
        payload.get("validation_residual_sorted", _compact_sorted_scores(residual_scores)),
        dtype=np.float32,
    )
    if semantic_sorted.shape != semantic_scores.shape:
        raise ValueError("validation_semantic_sorted shape mismatch")
    if residual_sorted.shape != residual_scores.shape:
        raise ValueError("validation_residual_sorted shape mismatch")
    if not np.array_equal(semantic_sorted, _compact_sorted_scores(semantic_scores)):
        raise ValueError("validation_semantic_sorted does not match raw scores")
    if not np.array_equal(residual_sorted, _compact_sorted_scores(residual_scores)):
        raise ValueError("validation_residual_sorted does not match raw scores")


def _validate_cache_payload_recursive(value: Any, path: tuple[str, ...]) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key)
            key_norm = normalize_piece(key_text, max_len=120)
            current_path = (*path, key_text)
            if key_norm in _CACHE_FORBIDDEN_KEYS:
                raise ValueError(f"cache payload must not contain {'.'.join(current_path)}")
            if key_norm in _CACHE_SAFETY_FLAG_KEYS and bool(item):
                raise ValueError(f"cache payload has unsafe true flag {'.'.join(current_path)}")
            _validate_cache_payload_recursive(item, current_path)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _validate_cache_payload_recursive(item, (*path, str(index)))


def _validate_cache_state_shapes(payload: Mapping[str, Any]) -> None:
    if "semantic" in payload:
        _validate_semantic_state(payload["semantic"])
    if "model" in payload:
        _validate_sspm_state(payload["model"])


def _validate_semantic_state(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise TypeError("cache semantic must be an explicit state dict")
    required = {"smoothing", "context_counts", "joint_counts", "value_counts"}
    missing = sorted(required - set(value))
    if missing:
        raise ValueError(f"cache semantic state missing keys: {missing}")
    for key in ["context_counts", "joint_counts", "value_counts"]:
        if not isinstance(value[key], Mapping):
            raise TypeError(f"cache semantic {key} must be a mapping")


def _validate_sspm_state(value: Any) -> None:
    if not isinstance(value, Mapping):
        raise TypeError("cache model must be an explicit state dict")
    required = {"config", "c1", "c2", "bias"}
    missing = sorted(required - set(value))
    if missing:
        raise ValueError(f"cache model state missing keys: {missing}")
    blocked = {"node_to_slot", "state_array", "_state_array", "global_state"}
    present = sorted(blocked.intersection(value))
    if present:
        raise ValueError(f"cache model state contains online state keys: {present}")
    _reject_nested_online_model_state(value, ())


def _reject_nested_online_model_state(value: Any, path: tuple[str, ...]) -> None:
    blocked = {"node_to_slot", "state_array", "_state_array", "global_state"}
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key)
            current_path = (*path, key_text)
            if key_text in blocked:
                joined = ".".join(current_path)
                raise ValueError(f"cache model state contains online state key: {joined}")
            _reject_nested_online_model_state(item, current_path)
    elif isinstance(value, list | tuple):
        for index, item in enumerate(value):
            _reject_nested_online_model_state(item, (*path, str(index)))


def _checked_sorted_scores(sorted_scores: Sequence[float]) -> list[float]:
    scores = [float(score) for score in sorted_scores]
    if not scores:
        raise ValueError("validation scores must not be empty")
    if not all(math.isfinite(score) for score in scores):
        raise ValueError("validation scores must be finite")
    if any(scores[index] > scores[index + 1] for index in range(len(scores) - 1)):
        scores = sorted(scores)
    return scores


def _compact_sorted_scores(values: Sequence[float]) -> np.ndarray:
    array = np.asarray(list(values), dtype=np.float32)
    if array.size == 0:
        return np.asarray([0.0], dtype=np.float32)
    if not bool(np.all(np.isfinite(array))):
        raise ValueError("validation scores must be finite")
    array.sort()
    return array


def _counter_tree_to_lists(tree: Mapping[str, Counter[Any]]) -> dict[str, list[list[Any]]]:
    return {
        str(name): [[key, int(count)] for key, count in counter.items()]
        for name, counter in tree.items()
    }


def _counter_tree_from_lists(
    payload: Mapping[str, Sequence[Sequence[Any]]],
) -> dict[str, Counter[Any]]:
    restored: dict[str, Counter[Any]] = {}
    for name in NLL_FIELD_NAMES:
        counter = Counter()
        for item in payload.get(name, []):
            if len(item) != 2:
                raise ValueError(f"invalid counter item for {name}")
            key, count = item
            counter[_restore_counter_key(key)] = int(count)
        restored[name] = counter
    return restored


def _restore_counter_key(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(_restore_counter_key(item) for item in value)
    return value


def _int_list(values: Any) -> list[int]:
    if values is None:
        return []
    if isinstance(values, str):
        return _parse_int_list(values)
    out: list[int] = []
    for value in values:
        out.append(int(value))
    return out


def _config_values(args_or_dict: object) -> dict[str, Any]:
    if isinstance(args_or_dict, Mapping):
        values = dict(args_or_dict)
    elif is_dataclass(args_or_dict) and not isinstance(args_or_dict, type):
        values = asdict(args_or_dict)
    elif isinstance(args_or_dict, argparse.Namespace):
        values = vars(args_or_dict).copy()
    else:
        values = {}
        for field in SlimConfig.__dataclass_fields__:
            if hasattr(args_or_dict, field):
                values[field] = getattr(args_or_dict, field)
    if "sspm_epochs" not in values and "sspm_train_epochs" in values:
        values["sspm_epochs"] = values["sspm_train_epochs"]
    return values


def _cache_sorted_scores(scores: Sequence[float]) -> list[float]:
    return [float(score) for score in _compact_sorted_scores(scores)]


def _relation_name(relation_id: int) -> str:
    for name, value in RELATIONS.items():
        if int(value) == int(relation_id):
            return name
    return "other"


def synthetic_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return small train/validation/test netflow rows for smoke validation."""
    train = [
        _synthetic_row(1, 1, 101, 201, "128.55.12.10", "80", "benign"),
        _synthetic_row(2, 2, 101, 202, "128.55.12.11", "80", "benign"),
        _synthetic_row(3, 3, 102, 203, "128.55.12.12", "443", "benign"),
        _synthetic_row(4, 4, 102, 204, "128.55.12.13", "443", "benign"),
    ]
    validation = [
        _synthetic_row(101, 101, 101, 205, "128.55.12.14", "80", "benign"),
        _synthetic_row(102, 102, 102, 206, "128.55.12.15", "443", "benign"),
        _synthetic_row(103, 103, 103, 207, "128.55.12.16", "80", "benign"),
    ]
    test = [
        _synthetic_row(201, 201, 101, 208, "128.55.12.17", "80", "benign"),
        _synthetic_row(202, 202, 102, 209, "203.0.113.77", "4444", "suspicious"),
        _synthetic_row(203, 203, 102, 210, "198.51.100.44", "5555", "malicious"),
        _synthetic_row(204, 204, 103, 211, "128.55.12.18", "443", "benign"),
    ]
    return train, validation, test


def run_synthetic_smoke(config: SlimConfig) -> Path:
    """Run the label-safe synthetic slim causal semantics smoke pipeline."""
    started = time.perf_counter()
    timing = _empty_timing()
    memory_profile = _empty_memory_profile()
    process_cfg = _load_process_config(config)
    process_audit = (
        ProcessSemanticAudit(config.dataset, process_cfg, labels_used=False)
        if config.process_semantic_audit
        else None
    )
    train_rows, validation_rows, test_rows = synthetic_rows()
    train_rows = _limit_rows(train_rows, config.max_train_events)
    validation_rows = _limit_rows(validation_rows, config.max_ref_events)
    test_rows = _limit_rows(test_rows, config.max_test_events)
    test_label_rows = test_rows
    test_rows = None
    output_dir = Path(config.result_root) / config.out_tag
    output_dir.mkdir(parents=True, exist_ok=True)
    memory_profile["rss_after_node_map_mb"] = _current_rss_mb()

    nll = SlimSemanticNLL()
    embedder = build_residual_embedder(_make_residual_embedding_config(config, process_cfg))
    sspm = SSPMLowRankModel(_make_sspm_config(config, process_cfg))
    train_contexts: list[np.ndarray] = []
    train_targets: list[np.ndarray] = []
    phase_started = time.perf_counter()
    train_sentences = [
        _residual_tokens_for_row(row, config, process_cfg)
        for row in train_rows
    ]
    embedder.fit(train_sentences)
    for row in train_rows:
        _observe_process_semantic_audit(
            process_audit,
            "train",
            row,
            config.dataset,
            process_cfg,
            config.max_tokens_per_node,
        )
        fields = row_fields(
            row,
            config.max_tokens_per_node,
            dataset=config.dataset,
            process_semantic_config=process_cfg,
        )
        nll.update(fields)
        z = _encode_row(embedder, row, config, process_cfg)
        train_contexts.append(sspm.make_context(fields))
        train_targets.append(z)
        sspm.update_states(fields, z)
    if train_contexts:
        sspm_training = sspm.train_batch(
            np.stack(train_contexts),
            np.stack(train_targets),
            log_prefix=f"[SSPM][{config.dataset}]",
        )
    else:
        sspm_training = {}
    sspm.training_stats = sspm_training
    timing["train_seconds"] = float(time.perf_counter() - phase_started)
    memory_profile["rss_after_train_mb"] = _current_rss_mb()

    semantic_validation: list[float] = []
    residual_validation: list[float] = []
    sspm.reset_state()
    phase_started = time.perf_counter()
    for row in validation_rows:
        _observe_process_semantic_audit(
            process_audit,
            "validation",
            row,
            config.dataset,
            process_cfg,
            config.max_tokens_per_node,
        )
        fields = row_fields(
            row,
            config.max_tokens_per_node,
            dataset=config.dataset,
            process_semantic_config=process_cfg,
        )
        z = _encode_row(embedder, row, config, process_cfg)
        semantic_score = _semantic_score(nll, fields)
        residual_score = sspm.residual_score(sspm.predict(fields), z)
        semantic_validation.append(semantic_score)
        residual_validation.append(residual_score)
        sspm.update_states(fields, z)
    horizon = config.expected_alert_horizon_events or max(len(test_label_rows), 1)
    event_calibration = derive_event_calibration(
        semantic_validation,
        residual_validation,
        config.event_score_mode,
        config.expected_event_alert_budget,
        horizon,
        threshold_mode=config.event_threshold_mode,
        fixed_quantile=config.event_threshold_quantile,
    )
    semantic_scores = event_calibration.semantic_sorted
    residual_scores = event_calibration.residual_sorted
    event_scores = event_calibration.event_sorted
    threshold = event_calibration.threshold
    validation_event_score_summary = event_calibration.summary
    timing["validation_seconds"] = float(time.perf_counter() - phase_started)
    memory_profile["rss_after_validation_mb"] = _current_rss_mb()

    memory_profile["rss_before_test_cleanup_mb"] = _current_rss_mb()
    train_contexts.clear()
    train_targets.clear()
    semantic_validation = None
    residual_validation = None
    event_calibration = None
    event_scores = None
    train_rows = None
    validation_rows = None
    _finish_test_phase_cleanup(
        memory_profile,
        released_payload=False,
        node_map_mode="synthetic_no_db_node_maps",
        released_train_validation=True,
    )
    stream_outputs = _score_test_stream(
        config,
        nll,
        embedder,
        sspm,
        _label_free_rows(test_label_rows),
        semantic_scores,
        residual_scores,
        threshold,
        process_cfg=process_cfg,
        process_audit=process_audit,
        output_dir=output_dir,
        collect_in_memory=_task6_collect_in_memory_outputs(config),
        initial_test_peak_rss_mb=memory_profile["rss_after_test_cleanup_mb"],
    )
    timing["test_scoring_seconds"] = float(stream_outputs.get("test_scoring_seconds", 0.0))
    memory_profile["rss_test_peak_mb"] = float(stream_outputs.get("rss_test_peak_mb", 0.0))
    phase_started = time.perf_counter()
    stream_outputs["event_labels_by_event"] = _labels_from_rows(test_label_rows)
    stream_outputs["node_labels_by_node"] = _node_labels_from_rows(
        test_label_rows,
        config.max_tokens_per_node,
        dataset=config.dataset,
        process_semantic_config=process_cfg,
    )
    stream_outputs.update(_embedding_eval_metadata(config, embedder))
    timing["label_attach_seconds"] = float(time.perf_counter() - phase_started)
    memory_profile["rss_after_label_attach_mb"] = _current_rss_mb()
    memory_profile["state_slots"] = _safe_state_slots(sspm)
    memory_profile["state_array_mb"] = _safe_state_array_mb(sspm)
    elapsed = max(time.perf_counter() - started, 1e-9)
    eval_payload = _eval_payload(
        config,
        stream_outputs,
        sspm,
        elapsed,
        len(test_label_rows),
        timing,
        memory_profile,
    )
    eval_payload["validation_event_score_summary"] = validation_event_score_summary
    _write_process_semantic_audit_outputs(output_dir, process_audit)
    _write_outputs(output_dir, stream_outputs, eval_payload)
    return output_dir / "eval_causal_semantics_slim.json"


def run_db(args: argparse.Namespace, config: SlimConfig) -> Path:
    """Run the DB streaming slim pipeline with label-free scoring."""
    started = time.perf_counter()
    timing = _empty_timing()
    memory_profile = _empty_memory_profile()
    output_dir = Path(config.result_root) / config.out_tag
    output_dir.mkdir(parents=True, exist_ok=True)
    process_cfg = _load_process_config(config)
    process_audit = (
        ProcessSemanticAudit(config.dataset, process_cfg, labels_used=False)
        if config.process_semantic_audit
        else None
    )
    db_cfg = _cfg_for_dataset(config.dataset)
    db_cfg.database.host = os.getenv("CLAD_DB_HOST", "localhost")
    db_cfg.database.user = os.getenv("CLAD_DB_USER", "postgres")
    db_cfg.database.password = os.getenv("CLAD_DB_PASSWORD", "")
    db_cfg.database.port = int(os.getenv("CLAD_DB_PORT", "5432"))
    cur, conn = init_database_connection(db_cfg)
    cache_info: dict[str, Any] = _cache_info_payload(
        cache_mode=str(config.precompute_cache_mode),
    )
    train_seconds = 0.0
    validation_seconds = 0.0
    evaluation_label_seconds = 0.0
    train_count = 0
    validation_count = 0
    cache_payload_released = False
    stream_status = _db_stream_status(config.db_stream_mode, "python_lookup", "")
    train_artifact_count = 0
    validation_artifact_count = 0
    try:
        phase_started = time.perf_counter()
        node_maps = build_node_maps(cur)
        timing["node_map_seconds"] = float(time.perf_counter() - phase_started)
        memory_profile["rss_after_node_map_mb"] = _current_rss_mb()
        split_metadata = _resolve_db_split_metadata(config, db_cfg)
        year_month = str(split_metadata["year_month"])
        train_days = list(split_metadata["train_days"])
        val_days = list(split_metadata["validation_days"])
        test_days = list(split_metadata["test_days"])
        event_filter = use_event_type_filter(db_cfg)
        fingerprint_payload = model_fingerprint_payload(
            config,
            split_metadata=split_metadata,
            process_semantic_config=process_cfg,
        )
        fingerprint = stable_json_hash(fingerprint_payload)
        legacy_fingerprint_payload = _legacy_event_mode_fingerprint_payload(
            config,
            split_metadata=split_metadata,
            process_semantic_config=process_cfg,
        )
        legacy_fingerprint = stable_json_hash(legacy_fingerprint_payload)
        cache_mode = str(config.precompute_cache_mode)
        cache_info.update(
            _cache_info_payload(
                cache_fingerprint=fingerprint,
                cache_mode=cache_mode,
            ),
        )
        cache_file: Path | None = None
        legacy_cache_file: Path | None = None
        if config.precompute_cache_dir:
            cache_file = cache_path(config.precompute_cache_dir, config.dataset, fingerprint)
            legacy_cache_file = cache_path(
                config.precompute_cache_dir,
                config.dataset,
                legacy_fingerprint,
            )
            cache_info["cache_path"] = str(cache_file)
            cache_info["path"] = str(cache_file)
        payload = None
        attempted_base_cache = False
        if cache_mode in {"read", "auto"} and cache_file is not None and cache_file.exists():
            attempted_base_cache = True
            phase_started = time.perf_counter()
            try:
                payload = read_cache(
                    cache_file,
                    expected_fingerprint_payload=fingerprint_payload,
                    expected_fingerprint=fingerprint,
                )
            except Exception as exc:
                if cache_mode != "auto":
                    raise
                timing["cache_read_seconds"] += float(time.perf_counter() - phase_started)
                cache_info["invalid_cache_reason"] = str(exc)
                payload = None
            else:
                timing["cache_read_seconds"] += float(time.perf_counter() - phase_started)
                cache_info["hit"] = True
                cache_info["cache_hit"] = True
        if (
            payload is None
            and cache_mode in {"read", "auto"}
            and legacy_cache_file is not None
            and legacy_cache_file.exists()
        ):
            phase_started = time.perf_counter()
            try:
                payload = read_cache(
                    legacy_cache_file,
                    expected_fingerprint_payload=legacy_fingerprint_payload,
                    expected_fingerprint=legacy_fingerprint,
                )
            except Exception as exc:
                if cache_mode != "auto":
                    raise
                timing["cache_read_seconds"] += float(time.perf_counter() - phase_started)
                cache_info["invalid_legacy_cache_reason"] = str(exc)
                payload = None
            else:
                timing["cache_read_seconds"] += float(time.perf_counter() - phase_started)
                cache_info["cache_path"] = str(legacy_cache_file)
                cache_info["path"] = str(legacy_cache_file)
                cache_info["cache_fingerprint"] = legacy_fingerprint
                cache_info["fingerprint"] = legacy_fingerprint
                cache_info["hit"] = True
                cache_info["cache_hit"] = True
        elif cache_mode == "read" and not attempted_base_cache:
            raise FileNotFoundError(f"precompute cache not found: {cache_file}")
        if payload is not None:
            is_legacy_cache = _is_legacy_event_mode_cache(payload)
            if (
                is_legacy_cache
                and _legacy_cache_event_score_mode(payload) != config.event_score_mode
            ):
                reason = "legacy event-mode cache does not match event_score_mode"
                if cache_mode != "auto":
                    raise ValueError(reason)
                cache_info["invalid_cache_reason"] = reason
                payload = None
        if payload is not None:
            is_legacy_cache = _is_legacy_event_mode_cache(payload)
            restored = _restore_cache_artifacts(payload, config, process_cfg)
            semantic = restored["semantic"]
            model = restored["model"]
            embedder = restored["embedder"]
            if is_legacy_cache:
                semantic_scores = restored["semantic_scores"]
                residual_scores = restored["residual_scores"]
                event_scores = restored["event_scores"]
                train_artifact_count = int(restored["train_count"])
                validation_artifact_count = int(restored["validation_count"])
                horizon = config.expected_alert_horizon_events or max(config.max_test_events, 1)
                threshold = event_threshold_from_budget(
                    event_scores,
                    config.expected_event_alert_budget,
                    horizon,
                )
                validation_event_score_summary = {
                    "count": int(len(event_scores)),
                    "min": float(np.min(event_scores)),
                    "max": float(np.max(event_scores)),
                    "mean": float(np.mean(event_scores)),
                    "std": float(np.std(event_scores)),
                    "threshold": float(threshold),
                }
                cache_info.update(
                    _cache_info_payload(
                        cache_scope="legacy_event_mode_cache",
                        cache_path=str(legacy_cache_file or ""),
                        cache_fingerprint=legacy_fingerprint,
                        cache_hit=True,
                        cache_mode=cache_mode,
                        event_score_mode_in_fingerprint=True,
                        validation_event_scores_derived_at_runtime=False,
                        validation_paired_raw_scores_cached=False,
                        legacy_event_mode_cache=True,
                        train_validation_reused_from_cache=True,
                        train_rows_processed=0,
                        validation_rows_processed=0,
                        validation_event_score_summary=validation_event_score_summary,
                    ),
                )
            else:
                train_artifact_count = int(restored["train_count"])
                validation_artifact_count = int(restored["validation_count"])
                horizon = config.expected_alert_horizon_events or max(config.max_test_events, 1)
                event_calibration = derive_event_calibration(
                    restored["validation_semantic_scores"],
                    restored["validation_residual_scores"],
                    config.event_score_mode,
                    config.expected_event_alert_budget,
                    horizon,
                    semantic_sorted=restored["validation_semantic_sorted"],
                    residual_sorted=restored["validation_residual_sorted"],
                    threshold_mode=config.event_threshold_mode,
                    fixed_quantile=config.event_threshold_quantile,
                )
                semantic_scores = event_calibration.semantic_sorted
                residual_scores = event_calibration.residual_sorted
                event_scores = event_calibration.event_sorted
                threshold = event_calibration.threshold
                validation_event_score_summary = event_calibration.summary
                cache_info.update(
                    _cache_info_payload(
                        cache_scope="train_validation_base_scores",
                        cache_path=str(cache_file or ""),
                        cache_fingerprint=fingerprint,
                        cache_hit=True,
                        cache_mode=cache_mode,
                        validation_event_scores_derived_at_runtime=True,
                        validation_paired_raw_scores_cached=True,
                        legacy_event_mode_cache=False,
                        train_validation_reused_from_cache=True,
                        train_rows_processed=0,
                        validation_rows_processed=0,
                        validation_event_score_summary=validation_event_score_summary,
                    ),
                )
            train_count = 0
            validation_count = 0
            payload = restored["payload"]
            cache_payload_released = bool(restored["released_payload"])
            restored = None
            memory_profile["rss_after_train_mb"] = _current_rss_mb()
            memory_profile["rss_after_validation_mb"] = memory_profile["rss_after_train_mb"]
        else:
            phase_started = time.perf_counter()
            semantic, model, embedder, train_count = train_from_stream(
                stream_dataset_rows(
                    conn,
                    year_month,
                    train_days,
                    node_maps,
                    event_filter,
                    config.fetch_size,
                    config.max_train_events,
                    abnormal_nodes=set(),
                ),
                config,
                process_cfg,
                process_audit,
            )
            train_seconds = float(time.perf_counter() - phase_started)
            timing["train_seconds"] = train_seconds
            memory_profile["rss_after_train_mb"] = _current_rss_mb()
            phase_started = time.perf_counter()
            calibration = calibrate_from_stream(
                stream_dataset_rows(
                    conn,
                    year_month,
                    val_days,
                    node_maps,
                    event_filter,
                    config.fetch_size,
                    config.max_ref_events,
                    abnormal_nodes=set(),
                ),
                config,
                semantic,
                model,
                embedder,
                process_cfg,
                process_audit,
            )
            (
                validation_semantic_scores,
                validation_residual_scores,
                validation_count,
            ) = calibration
            horizon = config.expected_alert_horizon_events or max(config.max_test_events, 1)
            event_calibration = derive_event_calibration(
                validation_semantic_scores,
                validation_residual_scores,
                config.event_score_mode,
                config.expected_event_alert_budget,
                horizon,
                threshold_mode=config.event_threshold_mode,
                fixed_quantile=config.event_threshold_quantile,
            )
            semantic_scores = event_calibration.semantic_sorted
            residual_scores = event_calibration.residual_sorted
            event_scores = event_calibration.event_sorted
            threshold = event_calibration.threshold
            validation_event_score_summary = event_calibration.summary
            train_artifact_count = int(train_count)
            validation_artifact_count = int(validation_count)
            validation_seconds = float(time.perf_counter() - phase_started)
            timing["validation_seconds"] = validation_seconds
            memory_profile["rss_after_validation_mb"] = _current_rss_mb()
            cache_info.update(
                _cache_info_payload(
                    cache_scope="train_validation_base_scores",
                    cache_path=str(cache_file or ""),
                    cache_fingerprint=fingerprint,
                    cache_hit=False,
                    cache_mode=cache_mode,
                    validation_event_scores_derived_at_runtime=True,
                    validation_paired_raw_scores_cached=bool(
                        _cache_mode_writes_base_cache(cache_mode) and cache_file is not None,
                    ),
                    legacy_event_mode_cache=False,
                    train_validation_reused_from_cache=False,
                    train_rows_processed=train_count,
                    validation_rows_processed=validation_count,
                    validation_event_score_summary=validation_event_score_summary,
                ),
            )
            if _cache_mode_writes_base_cache(cache_mode) and cache_file is not None:
                phase_started = time.perf_counter()
                write_cache(
                    cache_file,
                    build_cache_payload(
                        config,
                        semantic,
                        model,
                        validation_semantic_scores,
                        validation_residual_scores,
                        train_count,
                        validation_count,
                        split_metadata=split_metadata,
                        process_semantic_config=process_cfg,
                        embedder=embedder,
                    ),
                )
                timing["cache_write_seconds"] += float(time.perf_counter() - phase_started)
        validation_semantic_scores = None
        validation_residual_scores = None
        event_calibration = None
        event_scores = None
        memory_profile["rss_before_test_cleanup_mb"] = _current_rss_mb()
        test_node_maps = _test_scoring_node_maps(node_maps)
        node_maps = None
        payload = None
        calibration = None
        test_rows = stream_dataset_rows_slim(
            conn,
            year_month,
            test_days,
            test_node_maps,
            event_filter,
            config.fetch_size,
            config.max_test_events,
            config.db_stream_mode,
            abnormal_nodes=set(),
            stream_status=stream_status,
        )
        if stream_status.get("db_stream_mode_actual") == "temp_table":
            node_map_mode = "db_temp_table_compact_stream"
        else:
            node_map_mode = "db_scoring_view_without_uuid2index_rebuild_for_eval"
        test_node_maps = None
        _finish_test_phase_cleanup(
            memory_profile,
            released_payload=cache_payload_released,
            node_map_mode=node_map_mode,
            released_train_validation=True,
        )
        stream_outputs = _score_test_stream(
            config,
            semantic,
            embedder,
            model,
            test_rows,
            semantic_scores,
            residual_scores,
            threshold,
            process_cfg=process_cfg,
            process_audit=process_audit,
            output_dir=output_dir,
            collect_in_memory=_task6_collect_in_memory_outputs(config),
            initial_test_peak_rss_mb=memory_profile["rss_after_test_cleanup_mb"],
        )
        stream_outputs = dict(stream_outputs)
        stream_outputs["db_stream_status"] = dict(stream_status)
        timing["test_scoring_seconds"] = float(stream_outputs.get("test_scoring_seconds", 0.0))
        memory_profile["rss_test_peak_mb"] = float(stream_outputs.get("rss_test_peak_mb", 0.0))
        label_started = time.perf_counter()
        alert_event_indices = _alert_event_indices(stream_outputs)
        test_node_maps = None
        eval_node_maps = build_node_maps(cur)
        abnormal_nodes = load_ground_truth_indices_readonly(db_cfg, eval_node_maps["uuid2index"])
        event_labels_by_event = collect_event_labels(
            stream_dataset_rows(
                conn,
                year_month,
                test_days,
                eval_node_maps,
                event_filter,
                config.fetch_size,
                config.max_test_events,
                abnormal_nodes=abnormal_nodes,
            ),
            alert_event_indices,
        )
        malicious_pair_audit_path = output_dir / "malicious_abnormal_pair_residual_tokens.csv"
        malicious_pair_count = _write_malicious_pair_audit_csv(
            malicious_pair_audit_path,
            stream_dataset_rows(
                conn,
                year_month,
                test_days,
                eval_node_maps,
                event_filter,
                config.fetch_size,
                config.max_test_events,
                abnormal_nodes=abnormal_nodes,
            ),
            abnormal_nodes,
            config,
            process_cfg,
        )
        eval_node_maps = None
        gc.collect()
        stream_outputs["event_labels_by_event"] = event_labels_by_event
        stream_outputs["node_labels_by_node"] = {
            int(node_id): "malicious"
            for node_id in abnormal_nodes
        }
        stream_outputs.update(_embedding_eval_metadata(config, embedder))
        residual_semantic_examples = dict(stream_outputs.get("residual_semantic_examples", {}))
        _write_csv(
            output_dir / "residual_semantic_examples.csv",
            _flatten_residual_examples(residual_semantic_examples),
            RESIDUAL_EXAMPLE_FIELDS,
        )
        stream_outputs["residual_semantic_audit_outputs"] = {
            "residual_semantic_examples_csv": str(output_dir / "residual_semantic_examples.csv"),
            "malicious_abnormal_pair_residual_tokens_csv": str(malicious_pair_audit_path),
            "malicious_abnormal_pair_rows": int(malicious_pair_count),
        }
        evaluation_label_seconds = float(time.perf_counter() - label_started)
        timing["label_attach_seconds"] = evaluation_label_seconds
        memory_profile["rss_after_label_attach_mb"] = _current_rss_mb()
        memory_profile["state_slots"] = _safe_state_slots(model)
        memory_profile["state_array_mb"] = _safe_state_array_mb(model)
        elapsed = max(time.perf_counter() - started, 1e-9)
        test_count = int(stream_outputs.get("test_count", 0))
        eval_payload = _eval_payload(
            config,
            stream_outputs,
            model,
            elapsed,
            test_count,
            timing,
            memory_profile,
            split_metadata=split_metadata,
        )
        eval_payload.update(
            {
                "dataset": str(config.dataset),
                "out_tag": str(config.out_tag),
                "cache": cache_info,
                "train_seconds": float(timing["train_seconds"]),
                "validation_seconds": float(timing["validation_seconds"]),
                "evaluation_label_seconds": float(timing["label_attach_seconds"]),
                "train_events": int(train_artifact_count),
                "validation_events": int(validation_artifact_count),
                "test_events": int(test_count),
                "validation_event_score_summary": validation_event_score_summary,
            },
        )
        audit_skipped_reason = ""
        train_audit_available = True
        validation_audit_available = True
        if bool(cache_info.get("hit", False)):
            audit_skipped_reason = "base_cache_hit_skips_train_validation_stream"
            train_audit_available = False
            validation_audit_available = False
        _write_process_semantic_audit_outputs(
            output_dir,
            process_audit,
            train_available=train_audit_available,
            validation_available=validation_audit_available,
            test_available=True,
            skipped_reason=audit_skipped_reason,
        )
        _write_outputs(output_dir, stream_outputs, eval_payload)
        return output_dir / "eval_causal_semantics_slim.json"
    finally:
        cur.close()
        conn.close()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the slim causal semantics runner."""
    parser = argparse.ArgumentParser(description="Slim causal semantics synthetic smoke runner.")
    parser.add_argument("--dataset", default=SlimConfig.dataset)
    parser.add_argument("--out_tag", default=SlimConfig.out_tag)
    parser.add_argument("--result_root", default=SlimConfig.result_root)
    parser.add_argument("--max_train_events", type=int, default=SlimConfig.max_train_events)
    parser.add_argument("--max_ref_events", type=int, default=SlimConfig.max_ref_events)
    parser.add_argument("--max_test_events", type=int, default=SlimConfig.max_test_events)
    parser.add_argument("--max_tokens_per_node", type=int, default=SlimConfig.max_tokens_per_node)
    parser.add_argument(
        "--expected_event_alert_budget",
        type=float,
        default=SlimConfig.expected_event_alert_budget,
    )
    parser.add_argument(
        "--expected_alert_horizon_events",
        type=int,
        default=SlimConfig.expected_alert_horizon_events,
    )
    parser.add_argument(
        "--event_threshold_mode",
        choices=sorted(EVENT_THRESHOLD_MODES),
        default=SlimConfig.event_threshold_mode,
    )
    parser.add_argument(
        "--event_threshold_quantile",
        type=float,
        default=SlimConfig.event_threshold_quantile,
    )
    parser.add_argument("--latent_dim", type=int, default=SlimConfig.latent_dim)
    parser.add_argument(
        "--latent_dim_policy",
        choices=("fixed", "auto_vocab"),
        default=SlimConfig.latent_dim_policy,
    )
    parser.add_argument("--rank", type=int, default=SlimConfig.rank)
    parser.add_argument("--sspm_batch_size", type=int, default=SlimConfig.sspm_batch_size)
    parser.add_argument("--sspm_learning_rate", type=float, default=SlimConfig.sspm_learning_rate)
    parser.add_argument("--sspm_l2", type=float, default=SlimConfig.sspm_l2)
    parser.add_argument(
        "--sspm_epochs",
        "--sspm_train_epochs",
        dest="sspm_epochs",
        type=int,
        default=SlimConfig.sspm_epochs,
    )
    parser.add_argument(
        "--sspm_early_stop_min_delta",
        type=float,
        default=SlimConfig.sspm_early_stop_min_delta,
    )
    parser.add_argument(
        "--sspm_early_stop_patience",
        type=int,
        default=SlimConfig.sspm_early_stop_patience,
    )
    parser.add_argument(
        "--sspm_context_mode",
        choices=("with_action", "no_action"),
        default=SlimConfig.sspm_context_mode,
    )
    parser.add_argument(
        "--sspm_global_context_mode",
        choices=("with_global", "no_global"),
        default=SlimConfig.sspm_global_context_mode,
    )
    parser.add_argument(
        "--state_memory_mode",
        choices=("unbounded", "bounded"),
        default=SlimConfig.state_memory_mode,
    )
    parser.add_argument("--max_exact_states", type=int, default=SlimConfig.max_exact_states)
    parser.add_argument(
        "--min_inactive_events",
        type=int,
        default=SlimConfig.min_inactive_events,
    )
    parser.add_argument("--prototype_count", type=int, default=SlimConfig.prototype_count)
    parser.add_argument(
        "--prototype_update_alpha",
        type=float,
        default=SlimConfig.prototype_update_alpha,
    )
    parser.add_argument("--action_count", type=int, default=SlimConfig.action_count)
    parser.add_argument("--confirmed_weight", type=float, default=SlimConfig.confirmed_weight)
    parser.add_argument(
        "--max_recent_events_per_node",
        type=int,
        default=SlimConfig.max_recent_events_per_node,
    )
    parser.add_argument(
        "--online_confirm_window_events",
        type=int,
        default=SlimConfig.online_confirm_window_events,
    )
    parser.add_argument(
        "--online_confirm_window_seconds",
        type=float,
        default=SlimConfig.online_confirm_window_seconds,
    )
    parser.add_argument("--fetch_size", type=int, default=SlimConfig.fetch_size)
    parser.add_argument("--synthetic_smoke", action="store_true")
    parser.add_argument("--print_summary", action="store_true")
    parser.add_argument("--precompute_cache_dir", default=SlimConfig.precompute_cache_dir)
    parser.add_argument(
        "--precompute_cache_mode",
        default="off",
        choices=("off", "read", "write", "auto", "force"),
        help="Use train/validation-only precompute cache artifacts.",
    )
    parser.add_argument(
        "--progress_interval_events",
        type=int,
        default=SlimConfig.progress_interval_events,
    )
    parser.add_argument(
        "--db_stream_mode",
        choices=sorted(DB_STREAM_MODES),
        default=SlimConfig.db_stream_mode,
    )
    parser.add_argument(
        "--event_score_mode",
        choices=sorted(EVENT_SCORE_MODES),
        default=SlimConfig.event_score_mode,
    )
    parser.add_argument(
        "--semantic_embedding_method",
        choices=("hash_sketch", "word2vec", "doc2vec"),
        default=SlimConfig.semantic_embedding_method,
    )
    parser.add_argument("--word2vec_window", type=int, default=SlimConfig.word2vec_window)
    parser.add_argument("--word2vec_min_count", type=int, default=SlimConfig.word2vec_min_count)
    parser.add_argument("--word2vec_sg", type=int, default=SlimConfig.word2vec_sg)
    parser.add_argument("--word2vec_negative", type=int, default=SlimConfig.word2vec_negative)
    parser.add_argument("--word2vec_epochs", type=int, default=SlimConfig.word2vec_epochs)
    parser.add_argument("--word2vec_workers", type=int, default=SlimConfig.word2vec_workers)
    parser.add_argument("--word2vec_seed", type=int, default=SlimConfig.word2vec_seed)
    parser.add_argument(
        "--word2vec_oov_policy",
        choices=("unk", "zero"),
        default=SlimConfig.word2vec_oov_policy,
    )
    parser.add_argument("--doc2vec_window", type=int, default=SlimConfig.doc2vec_window)
    parser.add_argument("--doc2vec_min_count", type=int, default=SlimConfig.doc2vec_min_count)
    parser.add_argument("--doc2vec_dm", type=int, default=SlimConfig.doc2vec_dm)
    parser.add_argument("--doc2vec_negative", type=int, default=SlimConfig.doc2vec_negative)
    parser.add_argument("--doc2vec_epochs", type=int, default=SlimConfig.doc2vec_epochs)
    parser.add_argument("--doc2vec_workers", type=int, default=SlimConfig.doc2vec_workers)
    parser.add_argument("--doc2vec_seed", type=int, default=SlimConfig.doc2vec_seed)
    parser.add_argument(
        "--doc2vec_infer_epochs",
        type=int,
        default=SlimConfig.doc2vec_infer_epochs,
    )
    parser.add_argument(
        "--doc2vec_infer_alpha",
        type=float,
        default=SlimConfig.doc2vec_infer_alpha,
    )
    parser.add_argument(
        "--theia_netflow_policy",
        choices=("scope_port", "fixed"),
        default=SlimConfig.theia_netflow_policy,
    )
    parser.add_argument(
        "--node_pool_score_mode",
        choices=sorted(NODE_POOL_SCORE_MODES),
        default=SlimConfig.node_pool_score_mode,
    )
    parser.add_argument(
        "--node_pool_topk_values",
        default=SlimConfig.node_pool_topk_values,
    )
    parser.add_argument("--slim_split_override", action="store_true")
    parser.add_argument("--compat_in_memory_outputs", action="store_true")
    parser.add_argument(
        "--process_semantics_config",
        default=SlimConfig.process_semantics_config,
    )
    parser.add_argument("--process_semantic_audit", action="store_true")
    parser.add_argument("--write_legacy_eval_alias", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def config_from_args(args: argparse.Namespace) -> SlimConfig:
    """Build a SlimConfig from parsed CLI arguments."""
    values = {
        field: getattr(args, field)
        for field in SlimConfig.__dataclass_fields__
        if hasattr(args, field)
    }
    return SlimConfig(**values)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the requested slim causal semantics pipeline."""
    args = parse_args(argv)
    config = config_from_args(args)
    if config.synthetic_smoke:
        eval_path = run_synthetic_smoke(config)
    else:
        eval_path = run_db(args, config)
    if config.print_summary:
        _compact_print_summary(eval_path)
    return 0


def _compact_print_summary(
    eval_path: str | Path,
    payload: Mapping[str, Any] | None = None,
) -> None:
    if payload is None:
        with Path(eval_path).open(encoding="utf-8") as handle:
            payload = json.load(handle)
    runtime = dict(payload.get("runtime", {}))
    timing = dict(payload.get("timing", {}))
    memory = dict(payload.get("memory", {}))
    metrics = payload.get("primary_online_metrics", {})
    metrics = metrics if isinstance(metrics, Mapping) else {}
    event_alerts = metrics.get("event_alerts", {})
    confirmed_alerts = metrics.get("confirmed_event_alerts", {})
    node_topk = metrics.get("node_pool_topk", {})
    event_alerts = event_alerts if isinstance(event_alerts, Mapping) else {}
    confirmed_alerts = confirmed_alerts if isinstance(confirmed_alerts, Mapping) else {}
    node_topk = node_topk if isinstance(node_topk, Mapping) else {}
    top1000 = node_topk.get("top1000", {})
    top3000 = node_topk.get("top3000", {})
    top1000 = top1000 if isinstance(top1000, Mapping) else {}
    top3000 = top3000 if isinstance(top3000, Mapping) else {}
    config = payload.get("config", {})
    config = config if isinstance(config, Mapping) else {}
    summary = {
        "out_json": str(eval_path),
        "method_name": payload.get("method_name", ""),
        "method_version": payload.get("method_version", ""),
        "dataset": str(config.get("dataset", payload.get("dataset", ""))),
        "out_tag": str(config.get("out_tag", payload.get("out_tag", ""))),
        "event_score_mode": str(config.get("event_score_mode", "")),
        "node_pool_score_mode": str(config.get("node_pool_score_mode", "")),
        "event_alerts": {
            "tp": int(event_alerts.get("tp", 0)),
            "fp": int(event_alerts.get("fp", 0)),
            "count": int(event_alerts.get("count", 0)),
            "precision": float(event_alerts.get("precision", event_alerts.get("ratio", 0.0))),
        },
        "confirmed_event_alerts": {
            "tp": int(confirmed_alerts.get("tp", 0)),
            "fp": int(confirmed_alerts.get("fp", 0)),
            "count": int(confirmed_alerts.get("count", 0)),
            "precision": float(
                confirmed_alerts.get("precision", confirmed_alerts.get("ratio", 0.0)),
            ),
        },
        "node_pool_topk": {
            "top1000_tp": int(top1000.get("tp", 0)),
            "top3000_tp": int(top3000.get("tp", 0)),
        },
        "runtime": {
            "test_scoring_seconds": float(timing.get("test_scoring_seconds", 0.0)),
            "throughput_events_per_second": float(
                runtime.get("throughput_events_per_second", 0.0),
            ),
        },
        "memory": {
            "rss_after_test_cleanup_mb": float(memory.get("rss_after_test_cleanup_mb", 0.0)),
            "rss_test_peak_mb": float(memory.get("rss_test_peak_mb", 0.0)),
            "state_array_mb": float(memory.get("state_array_mb", 0.0)),
        },
    }
    print(json.dumps(summary, indent=2, sort_keys=True))


def _synthetic_row(
    event_index: int,
    seconds: int,
    src_idx: int,
    dst_idx: int,
    dst_addr: str,
    dst_port: str,
    label: str,
) -> dict[str, Any]:
    return {
        "event_index": int(event_index),
        "timestamp_ns": int(seconds) * 1_000_000_000,
        "src_idx": int(src_idx),
        "dst_idx": int(dst_idx),
        "action": "EVENT_SENDTO",
        "object_type": "netflow",
        "text": f"netflow to {dst_addr}:{dst_port}",
        "src_summary": "process curl client",
        "dst_summary": f"netflow {dst_addr}",
        "dst_addr": dst_addr,
        "dst_port": dst_port,
        "label": label,
    }


def _limit_rows(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    if int(limit) <= 0:
        return rows
    return rows[: int(limit)]


def _label_free_rows(rows: Sequence[Mapping[str, Any]]) -> Iterator[dict[str, Any]]:
    for row in rows:
        safe_row = dict(row)
        safe_row.pop("label", None)
        yield safe_row


def _encode_row(
    embedder: ResidualEmbedder,
    row: Mapping[str, Any],
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None = None,
) -> np.ndarray:
    tokens = _residual_tokens_for_row(row, config, process_cfg)
    return embedder.encode(tokens)


def _residual_projection(tokens: Sequence[str], latent_dim: int) -> tuple[str, str]:
    """Return signed hash projection text and sparse normalized vector for audit output."""
    dim = int(latent_dim)
    if dim <= 0:
        raise ValueError("latent_dim must be positive")
    vector = np.zeros((dim,), dtype=np.float32)
    projection: list[str] = []
    for token in tokens:
        bucket = stable_hash(token, seed=0) % dim
        sign = 1.0 if (stable_hash(token, seed=17) & 1) == 0 else -1.0
        vector[bucket] += np.float32(sign)
        projection.append(f"{token}=>{bucket}:{'+1' if sign > 0 else '-1'}")
    norm = float(np.linalg.norm(vector))
    if norm > 0.0:
        vector /= np.float32(norm)
    nonzero = " ".join(
        f"{index}:{float(value):.6g}"
        for index, value in enumerate(vector)
        if float(value) != 0.0
    )
    return " ".join(projection), nonzero


def _residual_example_group(row_or_fields: Mapping[str, Any]) -> str:
    """Return the audit group for process interactions, or an empty string."""
    src_kind = str(row_or_fields.get("src_kind", "")).lower()
    dst_kind = str(row_or_fields.get("dst_kind", "")).lower()
    kinds = {src_kind, dst_kind}
    if "process" not in kinds:
        return ""
    if "file" in kinds:
        return "process_file"
    if "netflow" in kinds:
        return "process_netflow"
    if src_kind == "process" and dst_kind == "process":
        return "process_process"
    return ""


def _residual_audit_base_row(
    row: Mapping[str, Any],
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
    group: str = "",
) -> dict[str, Any]:
    """Build a bounded residual-token audit row from runtime-visible fields only."""
    fields = row_fields(
        row,
        config.max_tokens_per_node,
        dataset=config.dataset,
        process_semantic_config=process_cfg,
        theia_netflow_policy=config.theia_netflow_policy,
    )
    text = residual_text(
        row,
        dataset=config.dataset,
        process_semantic_config=process_cfg,
        max_tokens_per_node=config.max_tokens_per_node,
        theia_netflow_policy=config.theia_netflow_policy,
    )
    tokens = list(SemanticSketchSlim._text_tokens(text))
    latent_dim = int(config.latent_dim)
    projection, nonzero = _residual_projection(tokens, latent_dim)
    return {
        "dataset": str(config.dataset),
        "group": group,
        "event_index": int(row.get("event_index", -1)),
        "timestamp_ns": int(row.get("timestamp_ns", 0)),
        "src_idx": int(row.get("src_idx", -1)),
        "dst_idx": int(row.get("dst_idx", -1)),
        "src_kind": str(row.get("src_kind", "")),
        "dst_kind": str(row.get("dst_kind", "")),
        "action": str(fields.get("action", "")),
        "object_type": str(fields.get("object_type", "")),
        "src_role": fields["src_role"],
        "dst_role": fields["dst_role"],
        "residual_text": text,
        "hash_tokens": " ".join(tokens),
        "token_count": int(len(tokens)),
        "token_projection": projection,
        "nonzero_vector": nonzero,
        "latent_dim": latent_dim,
    }


def _collect_residual_semantic_examples(
    rows,
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
    per_group: int = 5,
) -> dict[str, list[dict[str, Any]]]:
    """Collect label-free process/file/netflow residual examples for eval JSON."""
    limit = max(int(per_group), 0)
    examples: dict[str, list[dict[str, Any]]] = {
        group: []
        for group in RESIDUAL_EXAMPLE_GROUPS
    }
    if limit == 0:
        return examples
    for row in rows:
        group = _residual_example_group(row)
        if not group or len(examples[group]) >= limit:
            continue
        audit_row = _residual_audit_base_row(row, config, process_cfg, group=group)
        audit_row.pop("label", None)
        examples[group].append(
            {field: audit_row.get(field, "") for field in RESIDUAL_EXAMPLE_FIELDS}
        )
        if all(len(items) >= limit for items in examples.values()):
            break
    return examples


def _flatten_residual_examples(
    examples: Mapping[str, Sequence[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """Flatten grouped residual examples for CSV writing."""
    rows: list[dict[str, Any]] = []
    for group in RESIDUAL_EXAMPLE_GROUPS:
        for row in examples.get(group, []):
            materialized = {field: row.get(field, "") for field in RESIDUAL_EXAMPLE_FIELDS}
            materialized["group"] = group
            rows.append(materialized)
    return rows


def _malicious_pair_audit_row(
    row: Mapping[str, Any],
    abnormal_nodes: set[int],
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
) -> dict[str, Any] | None:
    """Return a GT-only audit row when both surface event nodes are abnormal."""
    src_idx = int(row.get("src_idx", -1))
    dst_idx = int(row.get("dst_idx", -1))
    if src_idx not in abnormal_nodes or dst_idx not in abnormal_nodes:
        return None
    base = _residual_audit_base_row(row, config, process_cfg)
    base.pop("group", None)
    base["event_label"] = _label_name(row.get("label", "malicious"))
    base["both_nodes_abnormal"] = True
    return {field: base.get(field, "") for field in MALICIOUS_PAIR_AUDIT_FIELDS}


def _semantic_score(nll: SlimSemanticNLL, fields: Mapping[str, Any]) -> float:
    scores = nll.score(fields)
    return float(np.mean([scores[name] for name in NLL_FIELD_NAMES]))


def _embedding_eval_metadata(config: SlimConfig, embedder: ResidualEmbedder) -> dict[str, Any]:
    """Return label-free residual embedding and latent-dimension metadata."""
    stats = dict(embedder.stats())
    train_vocab_size = int(stats.get("train_vocab_size", 0))
    selected_latent_dim = int(stats.get("latent_dim", _effective_latent_dim(config, None)))
    return {
        "semantic_embedding": stats,
        "vocab_stats": {
            "train_vocab_size": train_vocab_size,
            "train_sentence_count": int(stats.get("train_sentence_count", 0)),
        },
        "latent_dim_selection": {
            "policy": str(config.latent_dim_policy),
            "configured_latent_dim": int(config.latent_dim),
            "selected_latent_dim": selected_latent_dim,
            "train_vocab_size": train_vocab_size,
        },
    }


def _combined_tail_scores(
    semantic_scores: Sequence[float],
    residual_scores: Sequence[float],
) -> list[float]:
    return _validation_event_scores_from_raw(semantic_scores, residual_scores, "sem_res")


def _validation_event_scores_from_raw(
    semantic_scores: Sequence[float],
    residual_scores: Sequence[float],
    mode: str,
) -> list[float]:
    length = min(len(semantic_scores), len(residual_scores))
    if length <= 0:
        return [0.0]
    sem_sorted = _compact_sorted_scores(semantic_scores)
    residual_sorted = _compact_sorted_scores(residual_scores)
    out = []
    for index in range(length):
        semantic_tail = _empirical_tail_score_compact(semantic_scores[index], sem_sorted)
        residual_tail = _empirical_tail_score_compact(residual_scores[index], residual_sorted)
        out.append(_event_score_from_tails(semantic_tail, residual_tail, mode))
    return sorted(out or [0.0])


def _event_score_from_tails(
    semantic_tail: float,
    residual_tail: float,
    mode: str,
) -> float:
    if mode == "sem_only":
        return float(semantic_tail)
    if mode == "res_only":
        return float(residual_tail)
    if mode == "sem_res":
        return 0.5 * float(semantic_tail) + 0.5 * float(residual_tail)
    raise ValueError(f"unknown event_score_mode: {mode}")


def _empty_timing() -> dict[str, float]:
    return {
        "node_map_seconds": 0.0,
        "cache_read_seconds": 0.0,
        "cache_write_seconds": 0.0,
        "train_seconds": 0.0,
        "validation_seconds": 0.0,
        "test_scoring_seconds": 0.0,
        "label_attach_seconds": 0.0,
        "csv_write_seconds": 0.0,
        "stream_csv_write_seconds": 0.0,
        "post_stream_output_seconds": 0.0,
    }


def _empty_memory_profile() -> dict[str, Any]:
    return {
        "rss_after_node_map_mb": 0.0,
        "rss_after_train_mb": 0.0,
        "rss_after_validation_mb": 0.0,
        "rss_before_test_cleanup_mb": 0.0,
        "rss_after_test_cleanup_mb": 0.0,
        "rss_test_peak_mb": 0.0,
        "rss_after_label_attach_mb": 0.0,
        "state_slots": 0,
        "state_array_mb": 0.0,
        "process_peak_rss_mb": 0.0,
        "test_cleanup_applied": False,
        "test_cleanup_released_payload": False,
        "test_cleanup_released_train_validation": False,
        "test_cleanup_gc_collected": 0,
        "test_node_map_mode": "",
    }


def _finish_test_phase_cleanup(
    memory_profile: dict[str, Any],
    *,
    released_payload: bool,
    node_map_mode: str,
    released_train_validation: bool,
) -> None:
    memory_profile["test_cleanup_gc_collected"] = int(gc.collect())
    memory_profile["rss_after_test_cleanup_mb"] = _current_rss_mb()
    memory_profile["test_cleanup_applied"] = True
    memory_profile["test_cleanup_released_payload"] = bool(released_payload)
    memory_profile["test_cleanup_released_train_validation"] = bool(
        released_train_validation,
    )
    memory_profile["test_node_map_mode"] = str(node_map_mode)


def _profiling_row(
    phase: str,
    processed_events: int,
    started_at: float,
    event_alert_count: int,
    confirmed_alert_count: int,
    node_pool_size: int,
    pending_size: int,
    sspm: SSPMLowRankModel,
    current_rss_mb: float | None = None,
    test_phase_peak_rss_mb: float | None = None,
) -> dict[str, Any]:
    elapsed = max(time.perf_counter() - started_at, 1e-9)
    current_rss = _current_rss_mb() if current_rss_mb is None else float(current_rss_mb)
    test_peak = current_rss if test_phase_peak_rss_mb is None else float(
        test_phase_peak_rss_mb,
    )
    state_stats = (
        sspm.state_memory_stats()
        if hasattr(sspm, "state_memory_stats")
        else {}
    )
    return {
        "phase": str(phase),
        "processed_events": int(processed_events),
        "elapsed_seconds": float(elapsed),
        "throughput_events_per_second": float(processed_events / elapsed),
        "current_rss_mb": current_rss,
        "peak_rss_mb": _safe_peak_rss_mb(),
        "test_phase_peak_rss_mb": test_peak,
        "event_alert_count": int(event_alert_count),
        "confirmed_alert_count": int(confirmed_alert_count),
        "node_pool_size": int(node_pool_size),
        "pending_size": int(pending_size),
        "state_slots": _safe_state_slots(sspm),
        "state_array_mb": _safe_state_array_mb(sspm),
        "state_metadata_mb": float(state_stats.get("state_metadata_mb", 0.0)),
        "state_eviction_count": int(state_stats.get("eviction_count", 0)),
        "state_overflow_count": int(state_stats.get("overflow_count", 0)),
        "state_prototype_hit_count": int(state_stats.get("prototype_hit_count", 0)),
    }


def _emit_profile_row(
    profile_writer: StreamingCsvWriter | None,
    row: Mapping[str, Any],
    verbose: bool = False,
) -> None:
    if profile_writer is not None:
        profile_writer.write_row(row)
        profile_writer.flush()
    _verbose(verbose, json.dumps(dict(row), sort_keys=True))


def _verbose(enabled: bool, message: str) -> None:
    if enabled:
        print(message, file=sys.stderr, flush=True)


def _stream_csv_write_seconds(*writers: StreamingCsvWriter | None) -> float:
    return float(sum(float(writer.write_seconds) for writer in writers if writer is not None))


def _task6_collect_in_memory_outputs(config: SlimConfig) -> bool:
    return bool(config.compat_in_memory_outputs)


def _score_test_stream(
    config: SlimConfig,
    nll: SlimSemanticNLL,
    embedder: ResidualEmbedder,
    sspm: SSPMLowRankModel,
    test_rows,
    semantic_scores: Sequence[float],
    residual_scores: Sequence[float],
    threshold: float,
    process_cfg: ProcessSemanticConfig | None = None,
    process_audit: ProcessSemanticAudit | None = None,
    output_dir: Path | None = None,
    collect_in_memory: bool | None = None,
    initial_test_peak_rss_mb: float | None = None,
) -> dict[str, Any]:
    scoring_started = time.perf_counter()
    if collect_in_memory is None:
        collect_in_memory = bool(config.compat_in_memory_outputs)
    sspm.reset_state()
    event_alerts_raw: list[dict[str, Any]] | None = [] if collect_in_memory else None
    confirmed_raw: list[dict[str, Any]] | None = [] if collect_in_memory else None
    checkpoints_raw: list[dict[str, Any]] | None = [] if collect_in_memory else None
    node_pool: dict[int, dict[str, Any]] = {}
    pending: deque[dict[str, Any]] = deque()
    sem_sorted = _compact_sorted_scores(semantic_scores)
    residual_sorted = _compact_sorted_scores(residual_scores)
    test_count = 0
    event_alert_count = 0
    confirmed_alert_count = 0
    checkpoint_count = 0
    last_checkpoint_written_stream_pos: int | None = None
    checkpoint_interval = max(int(config.online_confirm_window_events), 1)
    progress_interval = int(config.progress_interval_events)
    residual_semantic_examples: dict[str, list[dict[str, Any]]] = {
        group: []
        for group in RESIDUAL_EXAMPLE_GROUPS
    }
    threshold_controller: AdaptiveRateThresholdController | None = None
    if str(config.event_threshold_mode) == "adaptive_rate":
        target_rate = float(config.expected_event_alert_budget) / float(
            max(int(config.expected_alert_horizon_events), 1),
        )
        threshold_controller = AdaptiveRateThresholdController(
            initial_threshold=float(threshold),
            target_rate=target_rate,
        )
    raw_paths: dict[str, Path] = {}
    if initial_test_peak_rss_mb is None:
        test_phase_peak_rss_mb = _current_rss_mb()
    else:
        test_phase_peak_rss_mb = float(initial_test_peak_rss_mb)
    _stage_log(config, "test_scoring_start")
    with ExitStack() as stack:
        event_writer = None
        confirmed_writer = None
        checkpoint_writer = None
        profile_writer = None
        if output_dir is not None:
            raw_paths = _raw_output_paths(Path(output_dir))
            event_writer = stack.enter_context(
                StreamingCsvWriter(raw_paths["events"], EVENT_RAW_FIELDS),
            )
            confirmed_writer = stack.enter_context(
                StreamingCsvWriter(raw_paths["confirmed"], CONFIRMED_EVENT_RAW_FIELDS),
            )
            checkpoint_writer = stack.enter_context(
                StreamingCsvWriter(raw_paths["checkpoints"], CHECKPOINT_RAW_FIELDS),
            )
            profile_writer = stack.enter_context(
                StreamingCsvWriter(raw_paths["profiling"], PROFILING_FIELDS),
        )
        for stream_pos, row in enumerate(test_rows):
            test_count = int(stream_pos) + 1
            if process_cfg is not None:
                _observe_process_semantic_audit(
                    process_audit,
                    "test",
                    row,
                    config.dataset,
                    process_cfg,
                    config.max_tokens_per_node,
                )
            fields = row_fields(
                row,
                config.max_tokens_per_node,
                dataset=config.dataset,
                process_semantic_config=process_cfg,
            )
            example_group = _residual_example_group(row)
            if example_group and len(residual_semantic_examples[example_group]) < 5:
                residual_semantic_examples[example_group].append(
                    _residual_audit_base_row(
                        row,
                        config,
                        process_cfg,
                        group=example_group,
                    ),
                )
            z = _encode_row(embedder, row, config, process_cfg)
            semantic_score = _semantic_score(nll, fields)
            residual_score = sspm.residual_score(sspm.predict(fields), z)
            semantic_tail = _empirical_tail_score_compact(semantic_score, sem_sorted)
            residual_tail = _empirical_tail_score_compact(residual_score, residual_sorted)
            event_score = _event_score_from_tails(
                semantic_tail,
                residual_tail,
                config.event_score_mode,
            )
            current_threshold = (
                threshold_controller.threshold if threshold_controller is not None else threshold
            )
            alerted = bool(event_score >= current_threshold)
            if alerted:
                alert = _raw_event_alert(
                    row,
                    fields,
                    stream_pos,
                    event_score,
                    current_threshold,
                )
                alert["threshold_basis"] = f"validation_{config.event_threshold_mode}"
                alert.update(
                    {
                        "semantic_tail": semantic_tail,
                        "residual_tail": residual_tail,
                        "semantic_score": semantic_score,
                        "residual_score": residual_score,
                    },
                )
                event_alert_count += 1
                if event_writer is not None:
                    event_writer.write_row(alert)
                if event_alerts_raw is not None:
                    event_alerts_raw.append(alert)
                pending.append(alert)
                alert_node_ids = {int(fields["info_src"]), int(fields["info_dst"])}
                for node_id in {int(fields["info_src"]), int(fields["info_dst"])}:
                    _add_node_pool_alert(node_pool, node_id, alert, config)
            else:
                alert_node_ids = set()
            if threshold_controller is not None:
                threshold_controller.observe(alerted=alerted)
            confirmed = _confirmed_alerts_deque(
                pending,
                row,
                stream_pos,
                config.online_confirm_window_events,
                config.online_confirm_window_seconds,
            )
            for confirmed_alert in confirmed:
                for node_id in {
                    int(confirmed_alert["info_src"]),
                    int(confirmed_alert["info_dst"]),
                }:
                    _add_node_pool_confirmed(node_pool, node_id, confirmed_alert, config)
                if confirmed_writer is not None:
                    confirmed_writer.write_row(confirmed_alert)
            confirmed_alert_count += len(confirmed)
            if confirmed_raw is not None:
                confirmed_raw.extend(confirmed)
            sspm.update_states(fields, z)
            for node_id in alert_node_ids:
                sspm.mark_risk_node(int(node_id))
            should_checkpoint = (
                stream_pos == 0
                or (stream_pos + 1) % checkpoint_interval == 0
            )
            if should_checkpoint:
                checkpoint = _node_checkpoint(stream_pos, node_pool)
                if checkpoint_writer is not None:
                    checkpoint_writer.write_row(checkpoint)
                if checkpoints_raw is not None:
                    checkpoints_raw.append(checkpoint)
                last_checkpoint_written_stream_pos = int(checkpoint["stream_pos"])
                checkpoint_count += 1
            if progress_interval > 0 and test_count % progress_interval == 0:
                current_rss_mb = _current_rss_mb()
                test_phase_peak_rss_mb = max(test_phase_peak_rss_mb, current_rss_mb)
                _stage_log(
                    config,
                    "test_scoring_progress",
                    count=test_count,
                    event_alerts=event_alert_count,
                    confirmed_alerts=confirmed_alert_count,
                    node_pool=len(node_pool),
                )
                _emit_profile_row(
                    profile_writer,
                    _profiling_row(
                        "test_scoring",
                        test_count,
                        scoring_started,
                        event_alert_count,
                        confirmed_alert_count,
                        len(node_pool),
                        len(pending),
                        sspm,
                        current_rss_mb=current_rss_mb,
                        test_phase_peak_rss_mb=test_phase_peak_rss_mb,
                    ),
                    verbose=config.verbose,
                )
        final_stream_pos = test_count - 1
        if (
            final_stream_pos >= 0
            and (
                last_checkpoint_written_stream_pos is None
                or last_checkpoint_written_stream_pos != final_stream_pos
            )
        ):
            final_checkpoint = _node_checkpoint(final_stream_pos, node_pool)
            if checkpoint_writer is not None:
                checkpoint_writer.write_row(final_checkpoint)
            if checkpoints_raw is not None:
                checkpoints_raw.append(final_checkpoint)
            checkpoint_count += 1
        end_current_rss_mb = _current_rss_mb()
        test_phase_peak_rss_mb = max(test_phase_peak_rss_mb, end_current_rss_mb)
        _emit_profile_row(
            profile_writer,
            _profiling_row(
                "test_scoring_end",
                test_count,
                scoring_started,
                event_alert_count,
                confirmed_alert_count,
                len(node_pool),
                len(pending),
                sspm,
                current_rss_mb=end_current_rss_mb,
                test_phase_peak_rss_mb=test_phase_peak_rss_mb,
            ),
            verbose=config.verbose,
        )
        _stage_log(
            config,
            "test_scoring_end",
            count=test_count,
            event_alerts=event_alert_count,
            confirmed_alerts=confirmed_alert_count,
            node_pool=len(node_pool),
        )
    stream_csv_write_seconds = _stream_csv_write_seconds(
        event_writer,
        confirmed_writer,
        checkpoint_writer,
        profile_writer,
    )
    final_nodes_raw = _final_node_pool(node_pool, config)
    test_phase_peak_rss_mb = max(test_phase_peak_rss_mb, _current_rss_mb())
    test_scoring_seconds = float(time.perf_counter() - scoring_started)
    stream_outputs: dict[str, Any] = {
        "test_count": int(test_count),
        "final_nodes_raw": final_nodes_raw,
        "threshold": threshold,
        "raw_outputs_streamed": output_dir is not None,
        "output_dir": str(output_dir) if output_dir is not None else "",
        "raw_output_paths": {key: str(path) for key, path in raw_paths.items()},
        "event_alert_count": int(event_alert_count),
        "confirmed_alert_count": int(confirmed_alert_count),
        "checkpoint_count": int(checkpoint_count),
        "residual_semantic_examples": residual_semantic_examples,
        "test_scoring_seconds": test_scoring_seconds,
        "stream_csv_write_seconds": stream_csv_write_seconds,
        "threshold_controller": (
            threshold_controller.summary()
            if threshold_controller is not None
            else {
                "mode": str(config.event_threshold_mode),
                "initial_threshold": float(threshold),
                "final_threshold": float(threshold),
            }
        ),
        "compat_in_memory_outputs_active": bool(collect_in_memory),
        "rss_test_peak_mb": float(test_phase_peak_rss_mb),
        "process_peak_rss_mb": _safe_peak_rss_mb(),
    }
    if collect_in_memory:
        stream_outputs.update(
            {
                "event_alerts_raw": event_alerts_raw or [],
                "confirmed_raw": confirmed_raw or [],
                "checkpoints_raw": checkpoints_raw or [],
            },
        )
    return stream_outputs


def _raw_event_alert(
    row: Mapping[str, Any],
    fields: Mapping[str, Any],
    stream_pos: int,
    event_score: float,
    threshold: float,
) -> dict[str, Any]:
    return {
        "stream_pos": int(stream_pos),
        "event_index": int(row["event_index"]),
        "timestamp_ns": int(row["timestamp_ns"]),
        "src_idx": int(row["src_idx"]),
        "dst_idx": int(row["dst_idx"]),
        "info_src": int(fields["info_src"]),
        "info_dst": int(fields["info_dst"]),
        "action": fields["action"],
        "object_type": fields["object_type"],
        "dst_role": fields["dst_role"],
                    "event_score": float(event_score),
                    "threshold": float(threshold),
                    "threshold_basis": "validation_expected_budget",
                }


def _add_node_pool_alert(
    node_pool: dict[int, dict[str, Any]],
    node_id: int,
    alert: Mapping[str, Any],
    config: SlimConfig,
) -> None:
    state = node_pool.setdefault(
        int(node_id),
        {
            "node_id": int(node_id),
            "candidate_scores": [],
            "confirmed_scores": [],
            "residual_scores": [],
            "chains": set(),
            "action_peer_pairs": set(),
            "candidate_event_count": 0,
            "confirmed_event_count": 0,
        },
    )
    state["candidate_scores"].append(float(alert["event_score"]))
    state["candidate_event_count"] += 1
    state["residual_scores"].append(float(alert["residual_score"]))
    state["chains"].add((int(alert["info_src"]), int(alert["info_dst"])))
    if int(node_id) == int(alert["info_src"]):
        peer_role = str(alert.get("dst_role", "unknown"))
    else:
        peer_role = str(alert.get("object_type", "unknown"))
    state["action_peer_pairs"].add((str(alert.get("action", "")), peer_role))
    _refresh_node_pool_score(state, config)


def _add_node_pool_confirmed(
    node_pool: dict[int, dict[str, Any]],
    node_id: int,
    alert: Mapping[str, Any],
    config: SlimConfig,
) -> None:
    state = node_pool.get(int(node_id))
    if state is None:
        return
    state["confirmed_scores"].append(float(alert["event_score"]))
    state["confirmed_event_count"] += 1
    _refresh_node_pool_score(state, config)


def _node_pool_score(
    state: Mapping[str, Any],
    mode: str,
    confirmed_weight: float,
) -> float:
    candidate_mass = float(state.get("candidate_mass", 0.0))
    confirmed_mass = float(state.get("confirmed_mass", 0.0))
    base_conf = candidate_mass + float(confirmed_weight) * confirmed_mass
    if mode == "base":
        return candidate_mass
    if mode == "base_conf":
        return base_conf
    if mode == "base_conf_repeat":
        chains = max(len(state.get("chains", ())), 1)
        repeated = float(state.get("candidate_event_count", 0)) / float(chains)
        return base_conf + math.log1p(max(repeated, 0.0))
    if mode == "base_conf_chain":
        chains = len(state.get("chains", ()))
        return base_conf + math.log1p(max(chains, 0))
    residual_bonus = math.log1p(max(float(state.get("residual_mass", 0.0)), 0.0))
    chains = len(state.get("chains", ()))
    chain_bonus = math.log1p(max(chains, 0))
    assoc_bonus = math.log1p(max(len(state.get("action_peer_pairs", ())), 0))
    repeated = float(state.get("candidate_event_count", 0)) / float(max(chains, 1))
    repeat_bonus = math.log1p(max(repeated, 0.0))
    if mode == "base_conf_residual":
        return base_conf + residual_bonus
    if mode == "base_conf_repeat_chain":
        return base_conf + repeat_bonus + chain_bonus
    if mode == "base_conf_residual_repeat_chain":
        return base_conf + residual_bonus + repeat_bonus + chain_bonus
    if mode == "pool_base":
        return candidate_mass
    if mode == "pool_base_adaptive":
        return candidate_mass + residual_bonus
    if mode == "pool_base_assoc":
        return candidate_mass + assoc_bonus
    if mode == "pool_base_chain":
        return candidate_mass + chain_bonus
    if mode == "pool_base_adaptive_assoc_chain":
        return candidate_mass + residual_bonus + assoc_bonus + chain_bonus
    raise ValueError(f"unknown node_pool_score_mode: {mode}")


def _refresh_node_pool_score(state: dict[str, Any], config: SlimConfig) -> None:
    top_m = max(int(config.max_recent_events_per_node), 1)
    candidate_top = sorted(state["candidate_scores"], reverse=True)[:top_m]
    confirmed_top = sorted(state["confirmed_scores"], reverse=True)[:top_m]
    residual_top = sorted(state["residual_scores"], reverse=True)[:top_m]
    state["candidate_scores"] = candidate_top
    state["confirmed_scores"] = confirmed_top
    state["residual_scores"] = residual_top
    state["candidate_mass"] = float(sum(candidate_top))
    state["confirmed_mass"] = float(sum(confirmed_top))
    state["residual_mass"] = float(sum(residual_top))
    state["association_support"] = int(len(state.get("action_peer_pairs", ())))
    state["adaptive_memory_deviation"] = float(math.log1p(max(state["residual_mass"], 0.0)))
    state["compact_chain_support"] = float(
        math.log1p(max(len(state.get("chains", ())), 0)),
    )
    state["node_score"] = _node_pool_score(
        state,
        config.node_pool_score_mode,
        config.confirmed_weight,
    )


def _confirmed_alerts(
    pending: deque[dict[str, Any]],
    row: Mapping[str, Any],
    stream_pos: int,
    window_events: int,
    window_seconds: float,
) -> list[dict[str, Any]]:
    return _confirmed_alerts_deque(
        pending,
        row,
        stream_pos,
        window_events,
        window_seconds,
    )


def _confirmed_alerts_deque(
    pending: deque[dict[str, Any]],
    row: Mapping[str, Any],
    stream_pos: int,
    window_events: int,
    window_seconds: float,
) -> list[dict[str, Any]]:
    now_ns = int(row["timestamp_ns"])
    confirmed: list[dict[str, Any]] = []
    max_age_ns = int(float(window_seconds) * 1_000_000_000.0)
    event_limit = int(window_events)
    while pending:
        alert = pending[0]
        age_events = int(stream_pos) - int(alert["stream_pos"])
        age_ns = now_ns - int(alert["timestamp_ns"])
        if age_events > event_limit or age_ns > max_age_ns:
            pending.popleft()
            continue
        if age_events <= 0 or age_ns < 0:
            break
        confirmed.append(dict(alert, confirmed_stream_pos=int(stream_pos)))
        pending.popleft()
    return confirmed


def _node_checkpoint(
    stream_pos: int,
    node_pool: Mapping[int, Mapping[str, Any]],
) -> dict[str, Any]:
    best = max(
        node_pool.values(),
        key=lambda item: float(item.get("node_score", 0.0)),
        default=None,
    )
    if best is None:
        return {"stream_pos": int(stream_pos), "node_id": "", "node_score": 0.0, "pool_size": 0}
    return {
        "stream_pos": int(stream_pos),
        "node_id": int(best["node_id"]),
        "node_score": float(best["node_score"]),
        "pool_size": int(len(node_pool)),
    }


def _raw_output_paths(output_dir: Path) -> dict[str, Path]:
    return {
        "events": output_dir / "online_event_alerts.raw.csv",
        "confirmed": output_dir / "online_confirmed_event_alerts.raw.csv",
        "checkpoints": output_dir / "node_pool_checkpoints.raw.csv",
        "final_nodes": output_dir / "final_node_pool_alerts.raw.csv",
        "profiling": output_dir / "profiling.csv",
    }


def _output_policy() -> dict[str, bool]:
    return {
        "default_outputs_are_minimal": True,
        "raw_outputs_are_label_free": True,
        "evaluated_outputs_are_post_stream": True,
        "forensic_outputs_disabled_by_default": True,
        "debug_outputs_disabled_by_default": True,
    }


def _outputs_schema(output_dir: Path, config: SlimConfig) -> dict[str, str]:
    debug_audit_json = ""
    debug_audit_csv = ""
    if config.process_semantic_audit:
        debug_audit_json = str(output_dir / "debug_process_semantic_audit.json")
        debug_audit_csv = str(output_dir / "debug_process_semantic_audit.csv")
    legacy_eval_alias = ""
    if config.write_legacy_eval_alias:
        legacy_eval_alias = str(output_dir / "eval_causal_semantics.json")
    return {
        "eval_json": str(output_dir / "eval_causal_semantics_slim.json"),
        "online_event_alerts_raw_csv": str(output_dir / "online_event_alerts.raw.csv"),
        "online_confirmed_event_alerts_raw_csv": str(
            output_dir / "online_confirmed_event_alerts.raw.csv",
        ),
        "final_node_pool_alerts_raw_csv": str(output_dir / "final_node_pool_alerts.raw.csv"),
        "node_pool_checkpoints_raw_csv": str(output_dir / "node_pool_checkpoints.raw.csv"),
        "online_event_alerts_csv": str(output_dir / "online_event_alerts.csv"),
        "online_confirmed_event_alerts_csv": str(
            output_dir / "online_confirmed_event_alerts.csv",
        ),
        "final_node_pool_alerts_csv": str(output_dir / "final_node_pool_alerts.csv"),
        "node_pool_checkpoints_csv": str(output_dir / "node_pool_checkpoints.csv"),
        "profiling_csv": str(output_dir / "profiling.csv"),
        "legacy_eval_alias_json": legacy_eval_alias,
        "debug_process_semantic_audit_json": debug_audit_json,
        "debug_process_semantic_audit_csv": debug_audit_csv,
        "forensic_event_score_trace_csv": "",
        "forensic_ranked_events_csv": "",
        "debug_online_event_score_trace_csv": "",
    }


def _iter_csv_rows(path: Path) -> Iterator[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"required raw CSV not found: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            yield row


def _raw_path_from_stream_outputs(
    stream_outputs: Mapping[str, Any],
    path_key: str,
) -> Path | None:
    raw_paths = stream_outputs.get("raw_output_paths", {})
    if isinstance(raw_paths, Mapping) and raw_paths.get(path_key):
        return Path(str(raw_paths[path_key]))
    output_dir = str(stream_outputs.get("output_dir", ""))
    if output_dir:
        return _raw_output_paths(Path(output_dir))[path_key]
    return None


def _alert_event_indices(stream_outputs: Mapping[str, Any]) -> set[int]:
    event_indices: set[int] = set()
    for key in ("event_alerts_raw", "confirmed_raw"):
        for row in stream_outputs.get(key, []):
            event_indices.add(int(row["event_index"]))
    if event_indices or not bool(stream_outputs.get("raw_outputs_streamed", False)):
        return event_indices
    for path_key in ("events", "confirmed"):
        raw_path = _raw_path_from_stream_outputs(stream_outputs, path_key)
        if raw_path is None:
            continue
        for row in _iter_csv_rows(raw_path):
            event_indices.add(int(row["event_index"]))
    return event_indices


def collect_event_labels(
    rows,
    event_indices: set[int],
) -> dict[int, Any]:
    labels: dict[int, Any] = {}
    needed = set(int(value) for value in event_indices)
    if not needed:
        return labels
    for row in rows:
        event_index = int(row["event_index"])
        if event_index in needed:
            labels[event_index] = row.get("label", "benign")
            if len(labels) >= len(needed):
                break
    return labels


def _labels_from_rows(rows: Sequence[Mapping[str, Any]]) -> dict[int, Any]:
    return {
        int(row["event_index"]): row.get("label", "benign")
        for row in rows
    }


def _node_labels_from_rows(
    rows: Sequence[Mapping[str, Any]],
    max_tokens_per_node: int,
    dataset: str = "SYNTHETIC",
    process_semantic_config: ProcessSemanticConfig | None = None,
) -> dict[int, str]:
    labels: dict[int, str] = {}
    for row in rows:
        label = row.get("label", "benign")
        if not _is_attack_label(label):
            continue
        fields = row_fields(
            row,
            max_tokens_per_node,
            dataset=dataset,
            process_semantic_config=process_semantic_config,
        )
        for node_id in {int(fields["info_src"]), int(fields["info_dst"])}:
            labels[node_id] = _label_name(label)
    return labels


def _final_node_pool(
    node_pool: Mapping[int, Mapping[str, Any]],
    config: SlimConfig,
) -> list[dict[str, Any]]:
    rows = []
    for state in node_pool.values():
        residual_scores = list(state["residual_scores"])
        candidate_count = int(state["candidate_event_count"])
        confirmed_count = int(state["confirmed_event_count"])
        rows.append(
            {
                "node_id": int(state["node_id"]),
                "node_score": float(state.get("node_score", 0.0)),
                "candidate_mass": float(state["candidate_mass"]),
                "confirmed_mass": float(state["confirmed_mass"]),
                "residual_mass": float(state.get("residual_mass", 0.0)),
                "confirmed_weight": float(config.confirmed_weight),
                "residual_max": float(max(residual_scores, default=0.0)),
                "residual_mean": float(np.mean(residual_scores)) if residual_scores else 0.0,
                "association_support": int(state.get("association_support", 0)),
                "adaptive_memory_deviation": float(
                    state.get("adaptive_memory_deviation", 0.0),
                ),
                "compact_chain_support": float(state.get("compact_chain_support", 0.0)),
                "chain_diversity_pool": int(len(state["chains"])),
                "repeated_consistency": float(
                    candidate_count / max(len(state["chains"]), 1),
                ),
                "candidate_event_count": candidate_count,
                "confirmed_event_count": confirmed_count,
            },
        )
    return sorted(
        rows,
        key=lambda item: (-float(item["node_score"]), int(item["node_id"])),
    )


def _write_outputs(
    output_dir: Path,
    stream_outputs: Mapping[str, Any],
    eval_payload: Mapping[str, Any],
) -> None:
    csv_started = time.perf_counter()
    event_labels_by_event = dict(stream_outputs.get("event_labels_by_event", {}))
    node_labels_by_node = dict(stream_outputs.get("node_labels_by_node", {}))
    final_nodes_raw = list(stream_outputs.get("final_nodes_raw", []))
    raw_outputs_streamed = bool(stream_outputs.get("raw_outputs_streamed", False))
    compat_in_memory_active = bool(stream_outputs.get("compat_in_memory_outputs_active", False))
    evaluated_outputs_are_disk_backed = raw_outputs_streamed and not compat_in_memory_active
    if not raw_outputs_streamed:
        raw_events = list(stream_outputs.get("event_alerts_raw", []))
        confirmed_raw = list(stream_outputs.get("confirmed_raw", []))
        checkpoints_raw = list(stream_outputs.get("checkpoints_raw", []))
        _write_csv(output_dir / "online_event_alerts.raw.csv", raw_events, EVENT_RAW_FIELDS)
        _write_csv(
            output_dir / "online_confirmed_event_alerts.raw.csv",
            confirmed_raw,
            CONFIRMED_EVENT_RAW_FIELDS,
        )
        _write_csv(
            output_dir / "node_pool_checkpoints.raw.csv",
            checkpoints_raw,
            CHECKPOINT_RAW_FIELDS,
        )
    _write_csv(output_dir / "final_node_pool_alerts.raw.csv", final_nodes_raw, NODE_RAW_FIELDS)
    if evaluated_outputs_are_disk_backed:
        evaluation_summary = _write_evaluated_outputs_from_raw(
            output_dir,
            event_labels_by_event,
            final_nodes_raw,
            node_labels_by_node,
        )
    else:
        raw_events = list(stream_outputs.get("event_alerts_raw", []))
        confirmed_raw = list(stream_outputs.get("confirmed_raw", []))
        checkpoints_raw = list(stream_outputs.get("checkpoints_raw", []))
        _write_csv(
            output_dir / "online_event_alerts.csv",
            _attach_event_labels(raw_events, event_labels_by_event),
            EVENT_EVAL_FIELDS,
        )
        _write_csv(
            output_dir / "online_confirmed_event_alerts.csv",
            _attach_event_labels(confirmed_raw, event_labels_by_event),
            CONFIRMED_EVENT_EVAL_FIELDS,
        )
        _write_csv(
            output_dir / "node_pool_checkpoints.csv",
            _attach_checkpoint_labels(checkpoints_raw, node_labels_by_node),
            CHECKPOINT_EVAL_FIELDS,
        )
        _write_csv(
            output_dir / "final_node_pool_alerts.csv",
            _attach_node_labels(final_nodes_raw, node_labels_by_node),
            NODE_EVAL_FIELDS,
        )
        evaluation_summary = {
            "event_alerts": _event_metrics(raw_events, event_labels_by_event),
            "confirmed_event_alerts": _event_metrics(confirmed_raw, event_labels_by_event),
        }
    evaluation_summary = dict(evaluation_summary)
    evaluation_summary["node_pool_topk"] = _node_pool_topk_metrics(
        final_nodes_raw,
        node_labels_by_node,
        _node_pool_topk_values_from_payload(eval_payload),
    )
    payload_to_write = _payload_with_post_stream_output_seconds(
        eval_payload,
        time.perf_counter() - csv_started,
    )
    payload_to_write["primary_online_metrics"] = dict(evaluation_summary)
    output_mode = dict(payload_to_write.get("output_mode", {}))
    output_mode["evaluated_outputs_are_disk_backed"] = bool(evaluated_outputs_are_disk_backed)
    output_mode["compat_in_memory_outputs_active"] = bool(compat_in_memory_active)
    if evaluated_outputs_are_disk_backed:
        disk_backed_status = "active"
    elif compat_in_memory_active:
        disk_backed_status = "compat_in_memory"
    else:
        disk_backed_status = "in_memory_no_stream"
    output_mode["disk_backed_evaluated_csv_status"] = disk_backed_status
    output_mode["csv_write_seconds_scope"] = (
        "stream_csv_write_seconds + post_stream_output_seconds"
    )
    payload_to_write["output_mode"] = output_mode
    leakage_check = dict(payload_to_write.get("leakage_check", {}))
    leakage_check["task6_keeps_eval_rows_in_memory"] = bool(compat_in_memory_active)
    leakage_check["post_stream_evaluation_from_raw_csv"] = bool(evaluated_outputs_are_disk_backed)
    payload_to_write["leakage_check"] = leakage_check
    eval_path = output_dir / "eval_causal_semantics_slim.json"
    with eval_path.open("w", encoding="utf-8") as handle:
        json.dump(payload_to_write, handle, indent=2, sort_keys=True)
        handle.write("\n")
    payload_config = payload_to_write.get("config", {})
    if isinstance(payload_config, Mapping) and payload_config.get("write_legacy_eval_alias"):
        with (output_dir / "eval_causal_semantics.json").open("w", encoding="utf-8") as handle:
            json.dump(payload_to_write, handle, indent=2, sort_keys=True)
            handle.write("\n")


def _write_process_semantic_audit_outputs(
    output_dir: Path,
    audit: ProcessSemanticAudit | None,
    train_available: bool = True,
    validation_available: bool = True,
    test_available: bool = True,
    skipped_reason: str = "",
) -> None:
    if audit is None:
        return
    with (output_dir / "debug_process_semantic_audit.json").open(
        "w",
        encoding="utf-8",
    ) as handle:
        json.dump(
            audit.to_json_summary(
                train_available=train_available,
                validation_available=validation_available,
                test_available=test_available,
                skipped_reason=skipped_reason,
            ),
            handle,
            indent=2,
            sort_keys=True,
        )
        handle.write("\n")
    _write_csv(
        output_dir / "debug_process_semantic_audit.csv",
        audit.csv_rows(),
        PROCESS_AUDIT_FIELDS,
    )


def _write_evaluated_outputs_from_raw(
    output_dir: Path,
    event_labels_by_event: Mapping[int, Any],
    final_nodes_raw: Sequence[Mapping[str, Any]],
    node_labels_by_node: Mapping[int, Any],
) -> dict[str, Any]:
    paths = _raw_output_paths(output_dir)
    event_metrics = _write_evaluated_event_csv_from_raw(
        paths["events"],
        output_dir / "online_event_alerts.csv",
        event_labels_by_event,
        EVENT_EVAL_FIELDS,
    )
    confirmed_metrics = _write_evaluated_event_csv_from_raw(
        paths["confirmed"],
        output_dir / "online_confirmed_event_alerts.csv",
        event_labels_by_event,
        CONFIRMED_EVENT_EVAL_FIELDS,
    )
    _write_evaluated_checkpoints_from_raw(
        paths["checkpoints"],
        output_dir / "node_pool_checkpoints.csv",
        node_labels_by_node,
    )
    _write_csv(
        output_dir / "final_node_pool_alerts.csv",
        _attach_node_labels(final_nodes_raw, node_labels_by_node),
        NODE_EVAL_FIELDS,
    )
    return {
        "event_alerts": event_metrics,
        "confirmed_event_alerts": confirmed_metrics,
    }


def _write_evaluated_event_csv_from_raw(
    raw_path: Path,
    output_path: Path,
    labels_by_event: Mapping[int, Any],
    fieldnames: Sequence[str],
) -> dict[str, Any]:
    tp = 0
    fp = 0
    with StreamingCsvWriter(output_path, fieldnames) as writer:
        for row in _iter_csv_rows(raw_path):
            evaluated = _evaluated_event_row(row, labels_by_event)
            if bool(evaluated["is_correct_event_alert"]):
                tp += 1
            else:
                fp += 1
            writer.write_row(evaluated)
    return _event_metrics_from_counts(tp, fp)


def _write_evaluated_checkpoints_from_raw(
    raw_path: Path,
    output_path: Path,
    labels_by_node: Mapping[int, Any],
) -> None:
    with StreamingCsvWriter(output_path, CHECKPOINT_EVAL_FIELDS) as writer:
        for row in _iter_csv_rows(raw_path):
            writer.write_row(_evaluated_checkpoint_row(row, labels_by_node))


def _write_malicious_pair_audit_csv(
    output_path: Path,
    rows,
    abnormal_nodes: set[int],
    config: SlimConfig,
    process_cfg: ProcessSemanticConfig | None,
) -> int:
    """Write post-stream GT abnormal-pair residual token audit rows."""
    count = 0
    try:
        with StreamingCsvWriter(output_path, MALICIOUS_PAIR_AUDIT_FIELDS) as writer:
            for row in rows:
                audit_row = _malicious_pair_audit_row(row, abnormal_nodes, config, process_cfg)
                if audit_row is None:
                    continue
                writer.write_row(audit_row)
                count += 1
    except AttributeError as exc:
        if "cursor" not in str(exc):
            raise
    return count


def _write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    fieldnames: Sequence[str],
) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def _payload_with_post_stream_output_seconds(
    eval_payload: Mapping[str, Any],
    post_stream_output_seconds: float,
) -> dict[str, Any]:
    payload = dict(eval_payload)
    timing = _empty_timing()
    timing.update(dict(payload.get("timing", {})))
    timing.pop("post_stream_csv_write_seconds", None)
    timing["post_stream_output_seconds"] = float(
        timing["post_stream_output_seconds"],
    ) + float(post_stream_output_seconds)
    timing["csv_write_seconds"] = (
        float(timing["stream_csv_write_seconds"])
        + float(timing["post_stream_output_seconds"])
    )
    payload["timing"] = timing
    return payload


def _attach_event_labels(
    rows: Sequence[Mapping[str, Any]],
    labels_by_event: Mapping[int, Any],
) -> list[dict[str, Any]]:
    return [_evaluated_event_row(row, labels_by_event) for row in rows]


def _attach_checkpoint_labels(
    rows: Sequence[Mapping[str, Any]],
    labels_by_node: Mapping[int, Any] | None = None,
) -> list[dict[str, Any]]:
    return [_evaluated_checkpoint_row(row, labels_by_node or {}) for row in rows]


def _attach_node_labels(
    rows: Sequence[Mapping[str, Any]],
    labels_by_node: Mapping[int, Any] | None = None,
) -> list[dict[str, Any]]:
    return [_evaluated_node_row(row, labels_by_node or {}) for row in rows]


def _evaluated_event_row(
    row: Mapping[str, Any],
    labels_by_event: Mapping[int, Any],
) -> dict[str, Any]:
    label = labels_by_event.get(int(row["event_index"]), "benign")
    return dict(
        row,
        event_label=label,
        is_correct_event_alert=_is_attack_label(label),
    )


def _evaluated_checkpoint_row(
    row: Mapping[str, Any],
    labels_by_node: Mapping[int, Any] | None = None,
) -> dict[str, Any]:
    return _evaluated_node_row(row, labels_by_node or {})


def _evaluated_node_row(
    row: Mapping[str, Any],
    labels_by_node: Mapping[int, Any],
) -> dict[str, Any]:
    node_id = _node_id_from_row(row)
    label = labels_by_node.get(node_id, "benign") if node_id is not None else "benign"
    return dict(
        row,
        node_label=_label_name(label),
        is_correct_node_alert=_is_attack_label(label),
    )


def _node_id_from_row(row: Mapping[str, Any]) -> int | None:
    text = str(row.get("node_id", "")).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _eval_payload(
    config: SlimConfig,
    stream_outputs: Mapping[str, Any],
    sspm: SSPMLowRankModel,
    elapsed_seconds: float,
    test_count: int,
    timing: Mapping[str, float] | None = None,
    memory: Mapping[str, Any] | None = None,
    split_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    event_labels_by_event = stream_outputs.get("event_labels_by_event", {})
    event_metrics = _event_metrics(
        stream_outputs.get("event_alerts_raw", []),
        event_labels_by_event,
    )
    confirmed_metrics = _event_metrics(
        stream_outputs.get("confirmed_raw", []),
        event_labels_by_event,
    )
    payload_timing = _empty_timing()
    if timing is not None:
        payload_timing.update({key: float(value) for key, value in dict(timing).items()})
    payload_timing["stream_csv_write_seconds"] = float(
        stream_outputs.get("stream_csv_write_seconds", payload_timing["stream_csv_write_seconds"]),
    )
    payload_timing["csv_write_seconds"] = (
        float(payload_timing["stream_csv_write_seconds"])
        + float(payload_timing["post_stream_output_seconds"])
    )
    payload_memory = _final_memory_profile(memory, sspm)
    compat_in_memory_active = bool(
        stream_outputs.get("compat_in_memory_outputs_active", config.compat_in_memory_outputs),
    )
    disk_backed_eval = bool(stream_outputs.get("raw_outputs_streamed", False)) and (
        not compat_in_memory_active
    )
    if disk_backed_eval:
        disk_backed_status = "active"
    elif compat_in_memory_active:
        disk_backed_status = "compat_in_memory"
    else:
        disk_backed_status = "in_memory_no_stream"
    stream_status = stream_outputs.get("db_stream_status")
    if isinstance(stream_status, Mapping):
        db_stream_status = _db_stream_status(
            str(stream_status.get("db_stream_mode_requested", config.db_stream_mode)),
            str(
                stream_status.get(
                    "db_stream_mode_actual",
                    stream_status.get("db_stream_mode", "python_lookup"),
                ),
            ),
            str(
                stream_status.get(
                    "db_stream_mode_fallback_reason",
                    stream_status.get("db_stream_fallback_reason", ""),
                ),
            ),
        )
    else:
        default_actual = "not_applicable" if config.synthetic_smoke else "python_lookup"
        db_stream_status = _db_stream_status(config.db_stream_mode, default_actual, "")
    output_dir_text = str(stream_outputs.get("output_dir", ""))
    outputs = _outputs_schema(Path(output_dir_text), config) if output_dir_text else {}
    payload = {
        "method_name": "causal_semantics_slim",
        "method_version": METHOD_VERSION,
        "config": asdict(config),
        "residual_method": "sspm",
        "labels_attached_after_streaming": True,
        "raw_outputs_are_label_free": True,
        "ground_truth_used_only_for_evaluation": True,
        "output_mode": {
            "raw_outputs_streamed_to_disk": bool(stream_outputs.get("raw_outputs_streamed", False)),
            "compat_in_memory_outputs_config": bool(config.compat_in_memory_outputs),
            "compat_in_memory_outputs_active": compat_in_memory_active,
            "evaluated_outputs_are_disk_backed": disk_backed_eval,
            "disk_backed_evaluated_csv_status": disk_backed_status,
            "csv_write_seconds_scope": (
                "stream_csv_write_seconds + post_stream_output_seconds"
            ),
        },
        "primary_online_metrics": {
            "event_alerts": event_metrics,
            "confirmed_event_alerts": confirmed_metrics,
        },
        "runtime": {
            "elapsed_seconds": float(elapsed_seconds),
            "events_scored": int(test_count),
            "throughput_events_per_second": float(test_count / elapsed_seconds),
        },
        "semantic_embedding": dict(stream_outputs.get("semantic_embedding", {})),
        "vocab_stats": dict(stream_outputs.get("vocab_stats", {})),
        "latent_dim_selection": dict(stream_outputs.get("latent_dim_selection", {})),
        "residual_semantic_examples": dict(
            stream_outputs.get("residual_semantic_examples", {}),
        ),
        "residual_semantic_audit_outputs": dict(
            stream_outputs.get("residual_semantic_audit_outputs", {}),
        ),
        "sspm_context": {
            "context_mode": str(config.sspm_context_mode),
            "global_context_mode": str(config.sspm_global_context_mode),
            "action_count": int(config.action_count),
            "context_dim": int(sspm.context_dim),
        },
        "sspm_training": dict(getattr(sspm, "training_stats", {}) or {}),
        "threshold_controller": dict(stream_outputs.get("threshold_controller", {})),
        "timing": payload_timing,
        "memory": payload_memory,
        "leakage_check": {
            "test_labels_used_before_scoring": False,
            "labels_attached_after_streaming": True,
            "raw_outputs_are_label_free": True,
            "ground_truth_used_only_for_evaluation": True,
            "training_uses_train_rows_only": True,
            "validation_calibration_uses_no_labels": True,
            "test_labels_loaded_after_streaming_only": True,
            "raw_outputs_have_no_label_columns": True,
            "task6_keeps_eval_rows_in_memory": compat_in_memory_active,
        },
        "output_policy": _output_policy(),
        "outputs": outputs,
    }
    payload.update(db_stream_status)
    payload.update(_eval_split_metadata(config, split_metadata))
    return payload


def _event_metrics(
    alerts: Sequence[Mapping[str, Any]],
    labels_by_event: Mapping[int, Any],
) -> dict[str, Any]:
    tp = 0
    fp = 0
    for alert in alerts:
        label = labels_by_event.get(int(alert["event_index"]), "benign")
        if _is_attack_label(label):
            tp += 1
        else:
            fp += 1
    return _event_metrics_from_counts(tp, fp)


def _event_metrics_from_counts(tp: int, fp: int) -> dict[str, Any]:
    total = int(tp) + int(fp)
    return {
        "tp": int(tp),
        "fp": int(fp),
        "ratio": float(tp / total) if total else 0.0,
        "count": int(total),
    }


def _node_pool_topk_metrics(
    rows: Sequence[Mapping[str, Any]],
    labels_by_node: Mapping[int, Any],
    topk_values: Sequence[int],
) -> dict[str, dict[str, Any]]:
    sorted_rows = sorted(rows, key=_node_pool_sort_key)
    metrics: dict[str, dict[str, Any]] = {}
    for raw_topk in topk_values:
        topk = int(raw_topk)
        if topk <= 0:
            continue
        selected = sorted_rows[:topk]
        tp = 0
        fp = 0
        for row in selected:
            node_id = _node_id_from_row(row)
            label = labels_by_node.get(node_id, "benign") if node_id is not None else "benign"
            if _is_attack_label(label):
                tp += 1
            else:
                fp += 1
        count = int(tp + fp)
        ratio = float(tp / count) if count else 0.0
        metrics[f"top{topk}"] = {
            "k": int(topk),
            "alert_count_at_k": count,
            "count": count,
            "tp": int(tp),
            "fp": int(fp),
            "precision": ratio,
            "ratio": ratio,
        }
    return metrics


def _node_pool_sort_key(row: Mapping[str, Any]) -> tuple[float, int]:
    node_id = _node_id_from_row(row)
    sort_node_id = int(node_id) if node_id is not None else sys.maxsize
    return (-_node_score_from_row(row), sort_node_id)


def _node_score_from_row(row: Mapping[str, Any]) -> float:
    try:
        return float(row.get("node_score", 0.0))
    except (TypeError, ValueError):
        return 0.0


def _node_pool_topk_values_from_payload(eval_payload: Mapping[str, Any]) -> list[int]:
    config_payload = eval_payload.get("config", {})
    if isinstance(config_payload, Mapping):
        raw_values = config_payload.get(
            "node_pool_topk_values",
            SlimConfig.node_pool_topk_values,
        )
    else:
        raw_values = SlimConfig.node_pool_topk_values
    return _parse_int_list(str(raw_values))


def _label_name(label: Any) -> str:
    text = str(label).strip()
    if _is_attack_label(label):
        lowered = text.lower()
        if lowered in {"suspicious", "malicious"}:
            return lowered
        return "malicious"
    return "benign"


def _is_attack_label(label: Any) -> bool:
    text = str(label).strip().lower()
    if text in {"1", "2", "suspicious", "malicious", "true"}:
        return True
    if isinstance(label, int | np.integer):
        return int(label) in {1, 2}
    return False


def _peak_rss_mb() -> float | None:
    try:
        import resource
    except ImportError:
        return None
    usage = resource.getrusage(resource.RUSAGE_SELF)
    scale = 1024.0 if sys.platform != "darwin" else 1024.0 * 1024.0
    return float(usage.ru_maxrss / scale)


def _safe_peak_rss_mb() -> float:
    peak = _peak_rss_mb()
    if peak is None:
        return 0.0
    return float(peak)


def _current_rss_mb() -> float:
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as handle:
            pages = int(handle.read().split()[1])
        return float(pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024))
    except (OSError, IndexError, ValueError):
        return 0.0


def _safe_state_slots(sspm: Any) -> int:
    try:
        return int(getattr(sspm, "state_slots"))
    except (AttributeError, TypeError, ValueError):
        node_to_slot = getattr(sspm, "node_to_slot", {})
        try:
            return int(len(node_to_slot))
        except TypeError:
            return 0
    return 0


def _safe_state_array_mb(sspm: Any) -> float:
    try:
        return float(getattr(sspm, "state_array_mb"))
    except (AttributeError, TypeError, ValueError):
        state_array = getattr(sspm, "state_array", getattr(sspm, "_state_array", None))
        nbytes = getattr(state_array, "nbytes", 0)
        try:
            return float(nbytes) / (1024.0 * 1024.0)
        except (TypeError, ValueError):
            return 0.0


def _final_memory_profile(
    memory: Mapping[str, Any] | None,
    sspm: SSPMLowRankModel,
) -> dict[str, Any]:
    profile = _empty_memory_profile()
    if memory is not None:
        profile.update(dict(memory))
    profile["state_slots"] = _safe_state_slots(sspm)
    profile["state_array_mb"] = _safe_state_array_mb(sspm)
    if hasattr(sspm, "state_memory_stats"):
        profile["state_memory"] = dict(sspm.state_memory_stats())
    profile.pop("peak_rss_mb", None)
    profile["process_peak_rss_mb"] = _safe_peak_rss_mb()
    if float(profile.get("rss_test_peak_mb", 0.0)) <= 0.0:
        profile["rss_test_peak_mb"] = max(
            float(profile.get("rss_after_test_cleanup_mb", 0.0)),
            _current_rss_mb(),
        )
    return profile


def _parse_int_list(value: str) -> list[int]:
    values: list[int] = []
    for raw in str(value).split(","):
        text = raw.strip()
        if not text:
            continue
        parsed = int(text)
        if parsed > 0:
            values.append(parsed)
    return values


if __name__ == "__main__":
    raise SystemExit(main())
