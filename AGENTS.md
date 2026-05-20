# AGENTS.md Description

## Role

This repository is a streaming log/threat detection redeploy artifact. Codex should make reviewable changes and preserve online inference, leakage-free evaluation, and explainable alerts.

If the `Using-Superpowers` skill is available, use it before non-trivial tasks: clarify the goal, scope, constraints, and acceptance criteria before making changes.

## Repository Structure

- Active code: `core/scripts/tflr_light/`
- Shell runners: `core/scripts/run/`
- Main configuration: `core/configs/tflr_cssm_unified.yaml`
- Method and environment notes: `core/docs/`, especially `core/docs/settings/`
- Result outputs: `core/outputs/results/`
- Reference outputs: `refs/outputs/`

Unless the user explicitly requests otherwise, treat `refs/outputs/` as read-only reference data.

## Metric Contract

- Primary online output: `online_event_alerts.csv`.
- Event TP: suspicious or malicious event alert.
- Event FP: benign event alert.
- Node alerts are staged pool outputs accumulated from emitted online event alerts.
- Node-pool inspection may use stream-end top-k diagnostics.
- Ground truth may be used only after streaming inference is complete, for evaluation and reporting.

## Core Rules

1. **Streaming Inference**
   - Score events in arrival order or timestamp order.
   - Use only current and past information.
   - Before alert generation, do not use future events, full-test statistics, or full-test sorting.

2. **No Leakage**
   - During training, thresholding, feature design, model selection, calibration, or filtering, do not use test labels, attack windows, ground-truth malicious entities, test rankings, or test performance.
   - Runtime-visible fields may be used as raw event fields, such as process names, paths, commands, remote IPs, and filenames.
   - Do not hardcode attack strings, dataset-specific rescue rules, or shortcuts derived from labels.

3. **Explainable Alerts**
   - Alerts should include the score, threshold/ranking basis, triggering event/entity, and available main contributing components.
   - Black-box components may be used, but the final alert must remain auditable.

4. **Changes**
   - Prefer reviewable diffs.
   - Do not perform unrelated refactoring, formatting, deletion, or rewriting.

5. **Evaluation Safety**
   - Evaluation scripts are high-risk files. Any change involving label loading, matching, filtering, top-k, thresholding, aggregation, or metric computation must be explained separately.
   - Ground truth may be used only after streaming inference is complete, for evaluation and reporting.


## Common Commands

Environment setup: if there is no currently usable environment, create the `clad` environment:

```bash
conda create -n clad python=3.12
conda activate clad
pip install numpy pandas psycopg2 pyyaml
```

Smoke run:

```bash
cd core
python scripts/tflr_light/run_tflr_cssm_unified.py --dataset CLEARSCOPE_E3 --out_tag CSSM_SMOKE --max_test_events 1000
```

Optional bounded run:

```bash
cd core
python scripts/tflr_light/run_tflr_cssm_unified.py --dataset CLEARSCOPE_E3 --out_tag CSSM_SMOKE --max_train_events 1000 --max_ref_events 1000 --max_test_events 1000
```

Full E3 validation:

```bash
cd core
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

Runner behavior can be controlled with `PYTHON_BIN`, `DATASETS`, `OUT_SUFFIX`, `RESULT_ROOT`, and `SKIP_EXISTING=1`.

## Validation

Do not assume a pytest suite exists by default. Prefer bounded smoke runs before full experiments.

Check generated results:

- `eval_*.json`
- `online_event_alerts.csv`
- `online_node_alerts.csv`

## Coding Style

- Python: 4-space indentation, use type hints where possible, use `snake_case` for functions, and `UPPER_SNAKE_CASE` for constants.
- CLI scripts should preserve the existing path initialization style.
- Shell scripts should use `#!/usr/bin/env bash` and `set -euo pipefail`.

## Secrets and Outputs

Database configuration can be controlled through `CLAD_DB_HOST`, `CLAD_DB_USER`, `CLAD_DB_PASSWORD`, and `CLAD_DB_PORT`.

Secrets should be kept in shell environment variables and not written into code, configuration, markdown, or committed outputs. Do not commit private credentials, `.env` files, private hostnames/IPs, sensitive raw logs, or large temporary archives.

## Agent Workflow

For non-trivial tasks:

1. First clarify the goal, scope, constraints, and acceptance criteria.
2. Read this file and relevant project files.
3. Identify the files involved and propose a plan.
4. Check streaming, leakage, explainability, and evaluation risks.
5. Implement the necessary changes.
6. Run a smoke check when feasible.
7. Report changed files, commands run, checked outputs, remaining risks, and the next step.

Before the final response, confirm that online inference, no leakage, explainability, and result reproducibility are still preserved.