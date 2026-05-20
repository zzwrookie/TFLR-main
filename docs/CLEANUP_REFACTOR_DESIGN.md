# Cleanup Refactor Design

## Goal

This cleanup refactor targets the current repository root:

```text
/home/zhanzhongwei/TFLR-main
```

The goal is to make the project independently readable, reproducible, and
deployable for the current E3 paper direction without deleting recoverable
history prematurely.

The cleanup must preserve two runnable lines:

- the online `CAUSAL_SEMANTICS` line for event alerts and final node-pool
  reporting;
- the historical E3 offline best line for reproducible node ranking and
  forensic comparison.

## Non-Goals

This cleanup does not directly optimize model performance, tune thresholds, or
launch 1.2M/full experiments. It also does not make E5 runnable. E5 remains as
background attack-report material only.

## Scope

### In Scope

- root source tree cleanup;
- current E3 online and offline result selection;
- run-script cleanup;
- documentation reduction;
- output, log, checkpoint, and deployment-artifact archival;
- modularization design for the two retained main entry points;
- no-DB synthetic smoke support for future validation.

### Out of Scope

- full reruns;
- new detection ideas;
- test-label-based threshold tuning;
- direct deletion before archival;
- making old failed branches part of the main pipeline.

## Retained Main Entry Points

The cleaned repository should retain exactly two main Python entry points:

```text
scripts/tflr_light/causal_semantics.py
scripts/tflr_light/run_tflr_light_db_lowrank.py
```

`causal_semantics.py` is the online line. It produces event-level online alerts
and final node-pool reports.

`run_tflr_light_db_lowrank.py` is the historical offline best line. It preserves
the ability to reproduce selected E3 node-ranking or forensic reports.

Other diagnostic or failed branches should not stay in the main entry points.
Representative experiments may move to `experiments/`; noisy, redundant, or
confirmed weak branches should move to `archive/cleanup_YYYYMMDD/`.

## Expected Target Layout

```text
TFLR-main/
  AGENTS.md
  readme.md

  config/
  configs/

  scripts/
    tflr_light/
      causal_semantics.py
      run_tflr_light_db_lowrank.py
      db_stream_utils.py
      eval_utils.py
    run/
      run_causal_semantics_e3.sh
      run_tflr_lowrank_e3_best.sh

  tflr_light/
    common.py
    semantic.py
    lowrank.py
    chain_profile.py
    causal_state.py
    causal_scoring.py
    node_pool.py

  experiments/
    README.md
    selected_failed_branches/

  docs/
    METHOD.md
    RESULTS.md
    DEPLOYMENT.md
    CLEANUP_MANIFEST.md
    EXPERIMENT_LOG.md

  outputs/
    results/tflr_light/
    diagnostics/

  ground_truth/
    E3-CADETS/
    E3-CLEARSCOPE/
    E3-THEIA/

  redeploy_artifacts/

  archive/
    cleanup_YYYYMMDD/
      MANIFEST.md
      uncertain/
```

This is the desired end state. The implementation may reach it in phases.

## Result Retention Policy

### Online Results

Keep only results needed to reproduce and explain the selected online E3 line:

- `eval*.json`;
- `online_event_alerts.csv`;
- `final_node_pool_alerts.csv`;
- small diagnostics needed for method selection or paper claims.

The primary online metric is event-level alert performance. A true-positive
event alert is a suspicious or malicious event alert. A false-positive event
alert is a benign event alert.

Node-pool outputs are staged cumulative reports built from emitted online event
alerts. They may be reported as final test-stream node-pool diagnostics, but
they must not be described as immediate event alerts.

### Offline Results

Keep only selected historical E3 best results for node ranking or forensic
comparison:

- `eval*.json`;
- ranked node CSVs or equivalent final ranking outputs;
- minimal command/config notes needed to rerun.

Offline node ranking is not the same metric as online event alerting. The final
documents must keep these metrics separate.

### Archived Results

Move redundant, failed, weak, or superseded outputs to:

```text
archive/cleanup_YYYYMMDD/
```

Do not directly delete outputs during the first cleanup pass.

## Best-Method Selection Rule

If current documents and actual `eval*.json` or CSV outputs disagree, select the
best methods by rescanning the machine-readable outputs using a unified metric
contract.

The cleanup manifest must record when a new scan overrides an older written
conclusion.

Online and offline best methods are selected separately:

- online: event alert TP/FP, precision, delay, throughput, RSS, and node-pool
  auxiliary results;
- offline: node top-k or ranked-node metrics.

## Code Refactor Policy

The two main entry points must keep their CLI compatibility unless a parameter
is clearly deprecated and documented.

The preferred refactor is to split large scripts into small modules:

- CLI and orchestration stay in the entry-point scripts;
- semantic construction stays in `tflr_light/semantic.py`;
- low-rank residual code stays in `tflr_light/lowrank.py`;
- streaming state moves to `tflr_light/causal_state.py`;
- event scoring and evidence scoring move to `tflr_light/causal_scoring.py`;
- final node-pool accumulation moves to `tflr_light/node_pool.py`.

The low-rank residual path must not be removed from the online line unless a
later controlled ablation proves it is unnecessary. It is part of current
`CAUSAL_SEMANTICS` reproducibility.

## Experiment Branch Policy

Branches such as multiview behavior, grouped encoder, LTPNM/RCG, STEPS,
trace-only audit, and broad ablation scripts should not remain mixed into the
main entry points.

Only a small number of representative branches with future research value may
remain under:

```text
experiments/
```

Everything else should be archived with a reason in the manifest.

## Documentation Policy

Keep durable documentation only:

- final method description;
- final results and metric contract;
- deployment notes;
- cleanup manifest;
- concise experiment log entries for code, output, model-selection, and
  archival decisions.

Long process notes, repeated summaries, failed-roadmap notes, and old drafts
should be archived unless they are needed to support the paper or reproduce a
selected method.

## E3 and E5 Policy

E3 must remain runnable:

```text
ground_truth/E3-CADETS/
ground_truth/E3-CLEARSCOPE/
ground_truth/E3-THEIA/
```

E5 does not need runnable reproduction in this cleanup. E5 attack reports may
stay as background documentation, while `ground_truth/E5-*` should be archived
with recoverable original paths.

## Redeploy Artifacts Policy

Keep the latest deployment tarball and result summary. Archive old or duplicate
deployment packages.

Do not use `redeploy_artifacts/` as the main source of truth for this cleanup.
The source of truth is the cleaned repository root.

## Archive Policy

The first cleanup pass is archival, not destructive deletion.

Archived files must preserve their original relative paths under:

```text
archive/cleanup_YYYYMMDD/
```

The archive must include a manifest with:

- original path;
- archived path;
- category;
- reason;
- whether it is required for selected online or offline reproduction;
- whether it is uncertain.

Uncertain files should first go through reference scanning and smoke checks. If
still uncertain, place them under:

```text
archive/cleanup_YYYYMMDD/uncertain/
```

## Validation Plan

The cleanup is accepted only after these lightweight checks pass:

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v
PYTHONDONTWRITEBYTECODE=1 python scripts/tflr_light/causal_semantics.py --help
PYTHONDONTWRITEBYTECODE=1 python scripts/tflr_light/run_tflr_light_db_lowrank.py --help
```

Add a no-database synthetic smoke path for the online entry point. The intended
shape is:

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/tflr_light/causal_semantics.py \
  --dataset SYNTHETIC_E3_SMOKE \
  --out_tag SYNTHETIC_SMOKE \
  --synthetic_smoke \
  --max_test_events 1000
```

Real PostgreSQL smoke checks remain useful, but they must not be the only basic
acceptance check because database service state should not block structural
cleanup validation.

## Leakage and Streaming Check

The cleanup must preserve the existing project contract:

- score events in stream order;
- use only current and past events during inference;
- do not use test labels, attack windows, full-test rankings, or full-test
  statistics before alert generation;
- load ground truth only after inference completes, for evaluation and
  reporting;
- keep alert outputs explainable with score, threshold or ranking basis,
  entity/event identity, and component evidence when available.

## Approval State

This design was approved by the user on 2026-05-15 before implementation.

