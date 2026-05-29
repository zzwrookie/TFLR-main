# Run OFSM Full Experiment On Remote

This package contains code, configs, docs, runners, and residual Word2Vec pkl files
needed to run the CADETS_E3 Phase3D Stream-Train + Checkpoint Fanout OFSM ablation.
It also includes Phase3E node/action semantic modules and precompute references. It excludes
`outputs/results`, database dumps, local logs, and secrets.

Only a small docs allowlist is packaged. The full `docs/` tree is intentionally excluded
because older local notes can contain private environment details.

## Upload And Unpack

```bash
scp dist/ofsm_full_experiment_YYYYMMDD_HHMMSS.tar.gz user@remote:/path/to/work/
mkdir -p /path/to/work/TFLR-main
tar -xzf /path/to/work/ofsm_full_experiment_YYYYMMDD_HHMMSS.tar.gz \
  -C /path/to/work/TFLR-main
cd /path/to/work/TFLR-main
```

## Environment And Database

```bash
conda activate clad
python -c "import numpy,pandas,psycopg2,yaml; print('deps-ok')"

export CLAD_DB_HOST=localhost
export CLAD_DB_USER=postgres
export CLAD_DB_PORT=5433
read -rsp "CLAD_DB_PASSWORD: " CLAD_DB_PASSWORD
echo
export CLAD_DB_PASSWORD
```

Do not write the database password into scripts, markdown, or config files.

## Preflight

```bash
RSS_PROFILE_MODE=deploy_light \
SSPM_TRAIN_DATA_MODE=stream_event \
bash scripts/run/remote_preflight_ofsm.sh
```

The preflight runs only dry-run runner checks for Phase3D and Phase3E. It does not launch
Phase3E precompute, train, inference, or database scans.

## Phase3E Precompute Boundary

The package includes the Phase3E runner:

```text
scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh
```

Use dry-run to inspect the command without touching the database:

```bash
DRY_RUN=1 \
STAGE=precompute \
bash scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh
```

The Phase3E runner intentionally rejects `STAGE=train_base`, `STAGE=infer_ablation`,
and `STAGE=all` until post-precompute approval. The Python
`--phase3e_precompute_only` path now runs real database precompute and writes compact
node/action semantic artifacts without starting training or inference.

Expected Phase3E artifact references are:

```text
outputs/cache/phase3e/node_embeddings/<DATASET>_latent64/node_embeddings.npy
outputs/cache/phase3e/node_embeddings/<DATASET>_latent64/node_id_to_idx.pkl
outputs/cache/phase3e/node_embeddings/<DATASET>_latent64/node_embedding_meta.json
outputs/cache/phase3e/action_embeddings/<DATASET>_latent64/action_embeddings.npy
outputs/cache/phase3e/action_embeddings/<DATASET>_latent64/action_id_to_name.json
outputs/cache/phase3e/action_embeddings/<DATASET>_latent64/action_embedding_meta.json
outputs/cache/phase3e/event_indices/<DATASET>/event_index_train.memmap
outputs/cache/phase3e/event_indices/<DATASET>/event_index_validation.memmap
outputs/cache/phase3e/event_indices/<DATASET>/event_index_test.memmap
outputs/cache/phase3e/event_indices/<DATASET>/event_index_meta.json
outputs/cache/phase3e/x_context/<DATASET>/X_context_ema_fixed.memmap
outputs/cache/phase3e/x_context/<DATASET>/X_context_s4d_complex_node.memmap
outputs/reports/phase3e_residual_word2vec_node_action_coverage_audit.json
```

## Stage A: Train Base Checkpoints

This trains only four base checkpoints with stream-event training:

- `E2_BASE_FULL`
- `E3_BASE_FULL`
- `E4_BASE_FULL`
- `E5_BASE_FULL`

```bash
STAGE=train_base \
RSS_PROFILE_MODE=deploy_light \
SSPM_TRAIN_DATA_MODE=stream_event \
bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh
```

## Stage B: Checkpoint Fanout Inference

This runs thirteen OFSM ablations with `SSPM_TRAIN_MODE=load_and_infer`. These runs
load the four base checkpoints and do not repeat SSPM training.

```bash
STAGE=infer_ablation \
RUN_ONLY=ALL \
RSS_PROFILE_MODE=deploy_light \
SSPM_TRAIN_DATA_MODE=stream_event \
bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh
```

## Full Phase3D Run

```bash
mkdir -p outputs/results/nohup_logs
nohup bash -c '
  export STAGE=all
  export RUN_ONLY=ALL
  export RSS_PROFILE_MODE=deploy_light
  export SSPM_TRAIN_DATA_MODE=stream_event
  bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh
' > outputs/results/nohup_logs/cadets_e3_phase3d_full_$(date +%Y%m%d_%H%M%S).log 2>&1 &
echo $! > outputs/results/nohup_logs/cadets_e3_phase3d_full.pid
```

## Output Paths

Base checkpoints are written under:

```text
outputs/models/sspm_phase3d/
```

Inference outputs are written under:

```text
outputs/results/tflr_light/CADETS_E3_E2_NONE
outputs/results/tflr_light/CADETS_E3_E2_OFSM_TIME_DOMAIN_T098
outputs/results/tflr_light/CADETS_E3_E2_OFSM_RANDOM
outputs/results/tflr_light/CADETS_E3_E2_OFSM_FOURIER_T085
outputs/results/tflr_light/CADETS_E3_E2_OFSM_FOURIER_T090
outputs/results/tflr_light/CADETS_E3_E2_OFSM_FOURIER_T095
outputs/results/tflr_light/CADETS_E3_E2_OFSM_FOURIER_T098
outputs/results/tflr_light/CADETS_E3_E3_NONE
outputs/results/tflr_light/CADETS_E3_E3_OFSM_FOURIER_T098
outputs/results/tflr_light/CADETS_E3_E4_NONE
outputs/results/tflr_light/CADETS_E3_E4_OFSM_FOURIER_T098
outputs/results/tflr_light/CADETS_E3_E5_NONE
outputs/results/tflr_light/CADETS_E3_E5_OFSM_FOURIER_T098
```

## Comparison CSVs

```bash
bash scripts/run/collect_ofsm_results.sh
```

Outputs:

- `outputs/results/tflr_light/ofsm_ablation_e2_comparison.csv`
- `outputs/results/tflr_light/ofsm_model_ablation_comparison.csv`
- `outputs/results/tflr_light/ofsm_threshold_e2_comparison.csv`

Phase3E-aware comparison columns include `target_mode`, `train_backend`,
`infer_backend`, `node_embedding_path`, `action_embedding_path`, `event_index_path`,
and `x_context_path` when present in `metrics.json`.

## Dataset Override

```bash
DATASET=THEIA_E3 \
PRETRAINED_RESIDUAL_EMBEDDER_PATH=outputs/models/residual_word2vec/THEIA_E3_model.pkl \
STAGE=train_base \
RSS_PROFILE_MODE=deploy_light \
SSPM_TRAIN_DATA_MODE=stream_event \
bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh
```

If the requested residual Word2Vec pkl is missing, the runner fails fast.
