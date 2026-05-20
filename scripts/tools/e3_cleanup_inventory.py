#!/usr/bin/env python3
"""Build an E3 cleanup inventory without moving files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


E3_DATASETS = ("CLEARSCOPE_E3", "CADETS_E3", "THEIA_E3")
DEFAULT_RESULT_ROOT = Path("outputs/results/tflr_light")
DEFAULT_DIAGNOSTIC_JSON = Path("outputs/diagnostics/e3_cleanup_inventory.json")
DEFAULT_MANIFEST = Path("docs/CLEANUP_MANIFEST.md")
EXCLUDED_BEST_TAG_PARTS = ("_SMOKE", "TINY_SMOKE", "WRAPPER_SMOKE", "FASTCHECK")
CANONICAL_ONLINE_TAGS = {
    dataset: f"{dataset}_CAUSAL_SEMANTICS_BUDGET1000_1P2M" for dataset in E3_DATASETS
}
REFERENCE_RESULT_TAGS = {
    "CLEARSCOPE_E3_CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M",
    "CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL",
    "CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL",
    "CADETS_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL",
    "CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL",
    "CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL",
    "THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL",
    "THEIA_E3_TFLR_INTRINSIC_FIRST_FULL",
    "THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL",
}


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return float(default)
    if isinstance(value, (int, float)):
        return float(value)
    return float(default)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_read_error": str(exc), "_path": str(path)}


def dataset_from_tag(tag: str) -> str:
    for dataset in E3_DATASETS:
        if tag.startswith(dataset):
            return dataset
    return ""


def is_best_eligible_tag(tag: str) -> bool:
    return not any(part in tag for part in EXCLUDED_BEST_TAG_PARTS)


def archive_path_for(path: str, cleanup_date: str) -> str:
    relative = str(Path(path))
    return str(Path(f"archive/cleanup_{cleanup_date}") / relative)


def online_metrics_from_eval(data: dict[str, Any]) -> dict[str, Any]:
    primary = data.get("primary_online_metrics", {})
    immediate = primary.get("immediate_candidate_alerts", {})
    event = immediate.get("event_alerts", primary.get("event_alerts", {}))
    node = immediate.get("node_alerts", primary.get("node_alerts", {}))
    return {
        "correct_event_alerts": int(_number(event.get("correct_event_alerts"))),
        "false_event_alerts": int(_number(event.get("false_event_alerts"))),
        "num_event_alerts": int(_number(event.get("num_alerts"))),
        "correct_alert_ratio": _number(event.get("correct_alert_ratio")),
        "node_tp_after_attack_start": int(_number(node.get("tp_after_attack_start"))),
        "node_fp_strict": int(_number(node.get("fp_strict"))),
        "node_fp_relaxed": int(_number(node.get("fp_relaxed"))),
        "node_num_alerts": int(_number(node.get("num_alerts"))),
    }


def offline_metrics_from_eval(data: dict[str, Any]) -> dict[str, Any]:
    row = data.get("best_under_fp_target") or data.get("best") or {}
    relaxed = row.get("relaxed_node", {})
    strict = row.get("strict_node", {})
    return {
        "topk": int(_number(row.get("topk"))),
        "tp": int(_number(relaxed.get("tp"))),
        "fp": int(_number(relaxed.get("fp"))),
        "precision": _number(relaxed.get("precision")),
        "recall": _number(relaxed.get("recall")),
        "strict_tp": int(_number(strict.get("tp"))),
        "strict_fp": int(_number(strict.get("fp"))),
    }


def select_best_online(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not entries:
        return None
    return max(
        entries,
        key=lambda item: (
            item["metrics"].get("correct_event_alerts", 0),
            -item["metrics"].get("false_event_alerts", 0),
            item["metrics"].get("correct_alert_ratio", 0.0),
            item.get("tag", ""),
        ),
    )


def select_best_offline(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not entries:
        return None
    return max(
        entries,
        key=lambda item: (
            item["metrics"].get("tp", 0),
            -item["metrics"].get("fp", 0),
            item["metrics"].get("precision", 0.0),
            item.get("tag", ""),
        ),
    )


def scan_result_root(result_root: Path) -> dict[str, Any]:
    online_entries: list[dict[str, Any]] = []
    offline_entries: list[dict[str, Any]] = []
    result_dirs: list[str] = []
    for result_dir in sorted(path for path in result_root.iterdir() if path.is_dir()):
        tag = result_dir.name
        dataset = dataset_from_tag(tag)
        if not dataset:
            continue
        result_dirs.append(str(result_dir))
        causal_eval = result_dir / "eval_causal_semantics.json"
        tflr_eval = result_dir / "eval_tflr_lowrank.json"
        if causal_eval.exists():
            data = _read_json(causal_eval)
            online_entries.append(
                {
                    "dataset": dataset,
                    "tag": tag,
                    "path": str(result_dir),
                    "eval_json": str(causal_eval),
                    "best_eligible": is_best_eligible_tag(tag),
                    "metrics": online_metrics_from_eval(data),
                }
            )
        if tflr_eval.exists():
            data = _read_json(tflr_eval)
            offline_entries.append(
                {
                    "dataset": dataset,
                    "tag": tag,
                    "path": str(result_dir),
                    "eval_json": str(tflr_eval),
                    "best_eligible": is_best_eligible_tag(tag),
                    "metrics": offline_metrics_from_eval(data),
                }
            )

    best_online: dict[str, Any] = {}
    best_offline: dict[str, Any] = {}
    canonical_online: dict[str, Any] = {}
    reference_results: dict[str, Any] = {}
    keep_dirs: set[str] = set()
    for dataset in E3_DATASETS:
        canonical_tag = CANONICAL_ONLINE_TAGS[dataset]
        canonical_entry = next(
            (entry for entry in online_entries if entry["tag"] == canonical_tag),
            None,
        )
        if canonical_entry is not None:
            canonical_online[dataset] = canonical_entry
            keep_dirs.add(canonical_entry["path"])
        online_best = select_best_online(
            [
                entry
                for entry in online_entries
                if entry["dataset"] == dataset and entry.get("best_eligible", True)
            ]
        )
        offline_best = select_best_offline(
            [
                entry
                for entry in offline_entries
                if entry["dataset"] == dataset and entry.get("best_eligible", True)
            ]
        )
        if online_best is not None:
            best_online[dataset] = online_best
            keep_dirs.add(online_best["path"])
        if offline_best is not None:
            best_offline[dataset] = offline_best
            keep_dirs.add(offline_best["path"])

    for entry in online_entries + offline_entries:
        if entry["tag"] in REFERENCE_RESULT_TAGS:
            reference_results[entry["tag"]] = entry
            keep_dirs.add(entry["path"])

    archive_candidates = []
    for path in result_dirs:
        if path not in keep_dirs:
            archive_candidates.append(
                {
                    "path": path,
                    "action": "archive",
                    "category": "result_dir",
                    "reason": "E3 result directory not selected as online or offline best",
                }
            )

    return {
        "result_root": str(result_root),
        "online_entries": online_entries,
        "offline_entries": offline_entries,
        "canonical_online": canonical_online,
        "reference_results": reference_results,
        "best_online": best_online,
        "best_offline": best_offline,
        "keep_result_dirs": sorted(keep_dirs),
        "archive_candidates": archive_candidates,
    }


def add_static_archive_candidates(inventory: dict[str, Any]) -> None:
    candidates = inventory.setdefault("archive_candidates", [])
    for root in (
        "ground_truth/E5-CADETS",
        "ground_truth/E5-CLEARSCOPE",
        "ground_truth/E5-THEIA",
    ):
        if Path(root).exists():
            candidates.append(
                {
                    "path": root,
                    "action": "archive",
                    "category": "e5_ground_truth",
                    "reason": "E5 is background-only for the cleaned E3 repository",
                }
            )
    for path in sorted(Path(".").rglob("__pycache__")):
        if "archive" in path.parts:
            continue
        candidates.append(
            {
                "path": str(path),
                "action": "archive",
                "category": "generated_python_cache",
                "reason": "generated cache is not part of source or reproduction",
            }
        )
    if Path("logs").exists():
        candidates.append(
            {
                "path": "logs",
                "action": "archive",
                "category": "logs",
                "reason": "logs are process artifacts; selected metrics remain in eval JSON/CSV outputs",
            }
        )


def write_manifest(inventory: dict[str, Any], path: Path) -> None:
    lines = [
        "# Cleanup Manifest",
        "",
        "This manifest is generated by `scripts/tools/e3_cleanup_inventory.py`.",
        "It records candidate keep/archive decisions before archival.",
        "",
        "## Selected Online Results",
        "",
        "These are metric-best online diagnostics among non-smoke completed outputs.",
        "",
    ]
    for dataset, entry in sorted(inventory.get("best_online", {}).items()):
        metrics = entry["metrics"]
        lines.append(
            f"- `{dataset}`: `{entry['tag']}`; "
            f"event TP={metrics['correct_event_alerts']}, "
            f"event FP={metrics['false_event_alerts']}, "
            f"ratio={metrics['correct_alert_ratio']:.6f}"
        )
    lines.extend(["", "## Canonical Online Baseline", ""])
    for dataset, entry in sorted(inventory.get("canonical_online", {}).items()):
        metrics = entry["metrics"]
        lines.append(
            f"- `{dataset}`: `{entry['tag']}`; "
            f"event TP={metrics['correct_event_alerts']}, "
            f"event FP={metrics['false_event_alerts']}, "
            f"pooled node TP={metrics['node_tp_after_attack_start']}, "
            f"pooled strict FP={metrics['node_fp_strict']}"
        )
    lines.extend(["", "## Selected Offline Results", ""])
    for dataset, entry in sorted(inventory.get("best_offline", {}).items()):
        metrics = entry["metrics"]
        lines.append(
            f"- `{dataset}`: `{entry['tag']}`; "
            f"relaxed node TP={metrics['tp']}, FP={metrics['fp']}, "
            f"precision={metrics['precision']:.6f}, topk={metrics['topk']}"
        )
    lines.extend(["", "## Retained Reference Results", ""])
    for tag, entry in sorted(inventory.get("reference_results", {}).items()):
        metrics = entry["metrics"]
        if "correct_event_alerts" in metrics:
            summary = (
                f"event TP={metrics['correct_event_alerts']}, "
                f"event FP={metrics['false_event_alerts']}"
            )
        else:
            summary = (
                f"relaxed node TP={metrics['tp']}, FP={metrics['fp']}, "
                f"topk={metrics['topk']}"
            )
        lines.append(f"- `{tag}`: {summary}")
    lines.extend(["", "## Keep Result Directories", ""])
    for keep_dir in inventory.get("keep_result_dirs", []):
        lines.append(f"- `{keep_dir}`")
    lines.extend(["", "## Archive Candidates", ""])
    for item in inventory.get("archive_candidates", []):
        lines.append(
            f"- `{item['path']}` -> `{item['action']}` "
            f"({item.get('category', 'unknown')}): {item.get('reason', '')}"
        )
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result_root", default=str(DEFAULT_RESULT_ROOT))
    parser.add_argument("--output_json", default=str(DEFAULT_DIAGNOSTIC_JSON))
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result_root = Path(args.result_root)
    if not result_root.exists():
        raise SystemExit(f"result root does not exist: {result_root}")
    inventory = scan_result_root(result_root)
    add_static_archive_candidates(inventory)
    output_json = Path(args.output_json)
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(inventory, indent=2, sort_keys=True), encoding="utf-8")
    write_manifest(inventory, Path(args.manifest))
    print(
        json.dumps(
            {
                "output_json": str(output_json),
                "manifest": str(args.manifest),
                "keep_result_dirs": len(inventory.get("keep_result_dirs", [])),
                "archive_candidates": len(inventory.get("archive_candidates", [])),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
