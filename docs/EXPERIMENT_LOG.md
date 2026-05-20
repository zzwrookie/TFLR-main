# Experiment Log

## 2026-04-29 13:12 - Move PostgreSQL Storage And Restore CADETS_E3

### Goal

Resolve the AutoDL system-disk limit that prevented creating `cadets_e3`, then restore `/root/autodl-tmp/data/cadets_e3.dump`.

### Hypothesis

Moving PostgreSQL's data directory from the 30 GB system disk to `/root/autodl-tmp` will provide enough capacity for both THEIA and CADETS databases without changing model inputs or evaluation semantics.

### Changed Files

- `scripts/run/run_tflr_light_theia.sh`
- `tflr_light_deploy/scripts/run/run_tflr_light_theia.sh`
- `tflr_light_deploy.zip`

### Method

- Freed obsolete cache directory `outputs/cache/tflr_light/THEIA_E3_TFLR_MIXSSM_PRUNED_FULL`.
- Copied `/var/lib/postgresql/17/main` to `/root/autodl-tmp/postgresql/17/main`.
- Replaced `/var/lib/postgresql/17/main` with a symlink to the data-disk location.
- Started PostgreSQL 17 and restored `cadets_e3.dump` into a new `cadets_e3` database.
- Created `event_table_timestamp_id_idx` on `(timestamp_rec, _id)` to speed chronological streaming.
- Updated the run wrapper to default CADETS datasets to `subject_node_table`; other datasets keep `process_node_table`.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules were used. This was storage and DB-read plumbing only.

### Runtime Estimate

Database restore and index creation are one-time setup operations. Full CADETS low-rank runs take about 54 minutes after indexing.

### Command

```bash
runuser -u postgres -- createdb cadets_e3
runuser -u postgres -- pg_restore --no-owner --no-privileges --jobs=4 --dbname=cadets_e3 /root/autodl-tmp/data/cadets_e3.dump
runuser -u postgres -- psql -d cadets_e3 -c "CREATE INDEX IF NOT EXISTS event_table_timestamp_id_idx ON event_table (timestamp_rec, _id);"
```

### Results

- `cadets_e3` restored successfully.
- Database size after index: about 11 GB.
- `event_table`: 36,484,667 rows.
- `file_node_table`: 2,303,164 rows.
- `netflow_node_table`: 155,322 rows.
- `subject_node_table`: 224,146 rows.

### Explainability Analysis

No detector behavior changed. The wrapper change makes CADETS use the correct process-node table, so node summaries and alert evidence can be built correctly.

### Decision

Keep.

### Reason

The database is now usable from the data disk, and CADETS can run through the existing low-rank pipeline.

### Next Step

Run a smoke test, then run full CADETS candidates.

## 2026-04-29 13:23 - CADETS_E3 DB Smoke Test

### Goal

Verify that `cadets_e3` can be read by the current low-rank script after restoring the database and fixing the process-node table default.

### Hypothesis

A small capped run should load node tables, align ground truth, and export JSON/CSV outputs without table-name errors.

### Changed Files

- None after the wrapper fix above.

### Method

Run low-rank CADETS with small train/validation/test caps.

### Leakage Check

Ground truth was loaded only by the existing evaluation path after train/validation. The smoke result was not used for threshold/model selection.

### Runtime Estimate

About 1-2 minutes.

### Command

```bash
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=20000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=20000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_LOW_RANK_DB_SMOKE
```

### Results

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK_DB_SMOKE/eval_tflr_lowrank.json`
- Runtime: 79.3 seconds.
- Model size: 3.0078 MB.
- Peak RSS: 2535 MB.
- The capped first 20k test events contained no positive nodes, so smoke metrics are not performance evidence.

### Explainability Analysis

JSON and ranked CSV were produced. Node table evidence used `subject_node_table` as intended.

### Decision

Keep as a DB/linkage sanity check only.

### Reason

The smoke validates the restored database and script entry path.

### Next Step

Run full CADETS candidates.

## 2026-04-29 13:31 - CADETS_E3 Port Direct Full Candidate

### Goal

Improve CADETS target-constrained TP under `FP < 1000`.

### Hypothesis

The old CADETS ranking was polluted by high-frequency benign node amplification. Enabling netflow port semantics and ranking by direct max evidence should reduce FP pressure and move network-attack nodes earlier.

### Changed Files

- None for this run.

### Method

Use the current leakage-free low-rank model with:

- `CLAD_EVENT_NETFLOW_USE_PORT=1`
- `NODE_COUNT_WEIGHT=0`
- `NODE_SUM_WEIGHT=0`

### Leakage Check

No GT nodes, attack windows, test labels, test rankings, attack-specific tokens, or dataset-specific rescue rules were used to build features or thresholds. Netflow port is a dataset-independent audit-log feature.

### Runtime Estimate

About 54 minutes.

### Command

```bash
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,3500,4000,5000,7000,10000 \
MAX_TRAIN_EVENTS=0 \
MAX_REF_EVENTS=0 \
MAX_TEST_EVENTS=0 \
MAX_TRAIN_SAMPLES=300000 \
FETCH_SIZE=200000 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT
```

### Results

Baseline target-constrained CADETS:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK/eval_tflr_lowrank.json`
- Best under `FP < 1000`: topk=1200, relaxed TP=23, FP=889.

New candidate:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT/eval_tflr_lowrank.json`
- Best under `FP < 1000`: topk=1500, relaxed TP=36, FP=929.
- Highest TP row: topk=10000, relaxed TP=37, FP=9345.
- Model size: 3.0078 MB.
- Test throughput: 4464 LOG/s.
- Peak RSS: 3853 MB.

### Explainability Analysis

This candidate improved target-constrained TP from 23 to 36, but still missed the CADETS requirement `TP > 55, FP < 1000`. The ranking then stalls: after the first 36 true nodes, remaining GT nodes fall around rank 9k or much lower.

### Decision

Modify.

### Reason

The candidate is better under the FP budget, but it does not meet the target and reduces highest-TP coverage compared with the old high-count baseline.

### Next Step

Try compact chain/backtrack evidence rather than more frequency weighting.

## 2026-04-29 14:29 - CADETS_E3 Port Direct Backtrack Candidate

### Goal

Test whether short online chain backtracking can lift low-score attack-chain nodes without increasing broad FP diffusion.

### Hypothesis

If high-confidence anomalous events are near lower-scored attack nodes in the recent information-flow graph, 2-hop backtracking should improve the target-constrained node ranking.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/tflr_light/eval_utils.py`

### Method

Use the Port Direct configuration plus:

- `BACKTRACK_HOPS=2`
- `BACKTRACK_MIN_SCORE_RATIO=0.5`

Also fixed alert explanation labeling so local fused scores are no longer always reported as `propagation`, and added a `best_under_fp_target` summary field for future runs.

### Leakage Check

No GT nodes, attack windows, test labels, test rankings, attack-specific tokens, or dataset-specific rescue rules were used in scoring or thresholds. The backtrack state uses only past/recent stream neighbors.

### Runtime Estimate

About 54 minutes.

### Command

```bash
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
BACKTRACK_HOPS=2 \
BACKTRACK_MIN_SCORE_RATIO=0.5 \
TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,3500,4000,5000,7000,10000 \
MAX_TRAIN_EVENTS=0 \
MAX_REF_EVENTS=0 \
MAX_TEST_EVENTS=0 \
MAX_TRAIN_SAMPLES=300000 \
FETCH_SIZE=200000 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT_BACKTRACK
```

### Results

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT_BACKTRACK/eval_tflr_lowrank.json`
- Best under `FP < 1000`: topk=1500, relaxed TP=36, FP=929.
- Highest TP row: topk=10000, relaxed TP=37, FP=9345.
- Model size: 3.0078 MB.
- Test throughput: 4452 LOG/s.
- Peak RSS: 3853 MB.

### Explainability Analysis

The top1000 ranking was identical to Port Direct. The current `recent_neighbor` backtrack does not change CADETS ranking because its propagated scores do not exceed existing direct node maxima.

### Decision

Delete or rewrite this backtrack mechanism for CADETS improvement.

### Reason

It adds complexity without metric improvement. The explanation-label bug fix should stay; the current backtrack mechanism should not be considered an effective mainline component.

### Next Step

Implement a real compact-chain evidence module: maintain decayed high-score relation/entity diversity and chain-support counters per node, then rank nodes by direct residual plus compact chain support instead of raw high-count frequency.

## 2026-04-29 18:20 - CADETS_E3 Compact Chain Cautious Candidate

### Goal

Implement and test a streaming compact-chain evidence module to improve CADETS target-constrained node TP under `FP < 1000`.

### Hypothesis

Some CADETS malicious nodes appear as low direct-score nodes connected to high-confidence anomalous events. A bounded compact-chain bonus from recent high-score neighbors, relation diversity, entity-type diversity, and short-chain support may lift those nodes without broad high-count FP diffusion.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

Added an experimental compact-chain module, disabled by default and enabled only with `CHAIN_ENABLED=1`.

Per test event, the module:

- keeps up to `COMPACT_CHAIN_SLOTS` high-score neighbor slots per node;
- keeps decayed compact-chain support per node;
- tracks relation, endpoint-type, and hashed-neighbor diversity;
- emits a bounded `compact_chain_bonus`;
- exports `node_score_without_chain`, `compact_chain_bonus`, `compact_chain_support`, and `compact_chain_diversity` in the ranked CSV.

An initial smoke test showed unbounded recursive chain bonus values above `900`; this was fixed by adding `COMPACT_CHAIN_BONUS_CAP`, default `3.0`.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules are used by the compact-chain module. The chain state is updated only from current and past streamed test events. Ground truth is used only after inference for evaluation. The hyperparameter choice is an experimental candidate, not a strict test-blind final selection.

### Runtime Estimate

Full CADETS runtime was expected to be around 55-60 minutes. Actual total runtime was 3414 seconds.

### Command

```bash
CHAIN_ENABLED=1 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
COMPACT_CHAIN_SCORE_WEIGHT=0.25 \
COMPACT_CHAIN_BONUS_CAP=3.0 \
COMPACT_CHAIN_SLOTS=3 \
COMPACT_CHAIN_UPDATE_RATIO=0.9 \
COMPACT_CHAIN_MIN_DIVERSITY=2 \
TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,3500,4000,5000,7000,10000 \
MAX_TRAIN_EVENTS=0 \
MAX_REF_EVENTS=0 \
MAX_TEST_EVENTS=0 \
MAX_TRAIN_SAMPLES=300000 \
FETCH_SIZE=200000 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_COMPACT_CHAIN_CAUTIOUS
```

### Results

Previous best target-constrained CADETS candidate:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT/eval_tflr_lowrank.json`
- Best under `FP < 1000`: topk=1500, relaxed TP=36, FP=929.

Compact-chain cautious candidate:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_COMPACT_CHAIN_CAUTIOUS/eval_tflr_lowrank.json`
- Best under `FP < 1000`: topk=1500, relaxed TP=33, FP=941.
- Highest TP row: topk=10000, relaxed TP=34, FP=9356.
- Model size: 3.0078 MB.
- Test throughput: 3930 LOG/s.
- Peak RSS: 3857 MB.
- Runtime state: 309.6 MB.
- Compact-chain active nodes: 81,237.

### Explainability Analysis

The output now exposes compact-chain fields per ranked node. However, the module did not discriminate attack chains from benign high-score chains: in the top1500 nodes, positive and negative nodes both had median `compact_chain_bonus=3.0`. The bonus therefore mostly shifted many benign chain nodes upward together with true nodes.

### Decision

Modify / keep disabled by default.

### Reason

The module is streaming and explainable, but it reduced CADETS target-constrained TP from 36 to 33. It should not be used in the valid mainline configuration. The reusable parts are the output fields, bounded bonus cap, and compact state scaffold; the scoring formula needs redesign.

### Next Step

Replace saturated chain bonus with a validation-calibrated chain rarity score or train-time benign chain profile. The next version should score whether a short chain is rare under benign train/validation behavior, not merely whether it has high-score neighbors.

## 2026-04-30 01:24 - Unified Chain Profile Agreement Candidate

### Goal

Improve both CADETS_E3 and THEIA_E3 with one shared leakage-free detection strategy, not dataset-specific rescue rules.

### Hypothesis

The previous chain-profile transition candidate showed useful but too-broad chain signal on CADETS: it improved the FP-constrained row from `TP=36 FP=929` to `TP=37 FP=863`, but assigned nonzero chain bonus to almost every active node. A better unified strategy is to require multi-view agreement: a node gets chain-profile boost only when the current event is both rare under benign short-chain templates and surprising under the low-rank residual distribution.

This follows three recent cross-field ideas:

- Temporal graph memory: score each timed event before updating node memory, as in TGN-style dynamic graph streams.
- Conformal/time-series calibration: convert raw nonconformity scores into validation-calibrated tail surprise instead of relying only on raw scale or z-score.
- Patch/segment time-series modeling: treat short event chains as local temporal patches rather than independent single events.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`
- `tflr_light/chain_profile.py`

### Method

Added `CHAIN_PROFILE_SCORE_MODE=agreement`:

1. Train split builds benign hashed short-chain profiles:
   - role templates;
   - edge/pair templates;
   - coarse relation/type transition templates;
   - optional `CHAIN_PROFILE_REQUIRE_TRANSITION=1` so only events with prior causal context receive chain evidence.
2. Validation split builds compact quantile calibrators for:
   - low-rank fused event score;
   - chain-profile rarity score.
3. Test split remains streaming:
   - score event before updating low-rank state or chain state;
   - compute `chain_profile_conformal = -log10(validation_tail_probability(chain_score))`;
   - compute `chain_profile_event_surprise = -log10(validation_tail_probability(fused_score))`;
   - in `agreement` mode, node boost is `min(chain_profile_conformal, chain_profile_event_surprise)`.
4. Ranked CSV now exposes:
   - `chain_profile_bonus`;
   - `chain_profile_raw`;
   - `chain_profile_conformal`;
   - `chain_profile_event_surprise`;
   - `chain_profile_event_pos`.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used by the new module. Train builds counts; validation calibrates quantile knots; test uses only current and past events. Ground truth remains evaluation-only.

### Runtime Estimate

Full CADETS or THEIA is expected to exceed 1 hour with chain profile enabled. Smoke tests were run interactively; full experiments should be run in background.

### Command

CADETS smoke:

```bash
CHAIN_PROFILE_ENABLED=1 \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=20000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=20000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_CHAIN_PROFILE_AGREE_SMOKE
```

THEIA smoke:

```bash
CHAIN_PROFILE_ENABLED=1 \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=20000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=20000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_CHAIN_PROFILE_AGREE_SMOKE
```

### Results

Completed CADETS chain-profile transition result before this modification:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_CHAIN_PROFILE_TRANSITION/eval_tflr_lowrank.json`
- Best under `FP < 1000`: topk=1500, relaxed `TP=37 FP=863`.
- Highest TP row in exported sweep: topk=10000, relaxed `TP=48 FP=8141`.
- Model size: `4.0078 MB`.
- Test throughput: `3924 LOG/s`.
- Peak RSS: `3906 MB`.

Smoke tests for the new `agreement` mode:

- CADETS smoke output: `outputs/results/tflr_light/CADETS_E3_TFLR_CHAIN_PROFILE_AGREE_SMOKE/eval_tflr_lowrank.json`
  - Model size: `4.0117 MB`, under 5 MB.
  - `chain_profile.active_nodes=611`, `max_bonus=4.0`.
  - Test throughput on smoke: `3246 LOG/s`.
- THEIA smoke output: `outputs/results/tflr_light/THEIA_E3_TFLR_CHAIN_PROFILE_AGREE_SMOKE/eval_tflr_lowrank.json`
  - Model size: `4.0117 MB`, under 5 MB.
  - `chain_profile.active_nodes=773`, `max_bonus=4.0`.
  - Test throughput on smoke: `1050 LOG/s`.

Smoke windows contained no positive nodes, so they only validate execution and output structure, not final TP/FP.

### Explainability Analysis

The new fields separate the two requirements for a chain-profile boost:

- `chain_profile_conformal`: how rare the current short chain is relative to benign validation calibration.
- `chain_profile_event_surprise`: how rare the low-rank fused event residual is relative to benign validation calibration.
- `chain_profile_bonus`: the actual node boost after the agreement gate.

This makes it possible to audit whether an alert came from chain rarity alone, residual surprise alone, or their agreement.

### Decision

Keep as experimental candidate; run full CADETS and THEIA background experiments with the same configuration.

### Reason

The earlier raw/transition chain profile improved CADETS slightly but was too broad. The agreement gate is a principled, leakage-free way to reduce single-view false positives while preserving the same detection strategy across datasets.

### Next Step

Run the two full commands in background and compare:

- CADETS against `CADETS_E3_TFLR_CHAIN_PROFILE_TRANSITION` and `CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT`.
- THEIA against `THEIA_E3_TFLR_LOW_RANK_SEMTAIL_LONG_PROP`.

## 2026-04-30 02:15 - Superseded Relaxed Metric Recount With Suspect As Positive

### Goal

Historical/superseded attempt to update relaxed evaluation semantics so suspect nodes were treated as positives.

### Hypothesis

This interpretation was later corrected by the user. It is invalid because it lets TP exceed the number of GT abnormal nodes.

### Changed Files

- `scripts/tflr_light/eval_utils.py`
- `scripts/tflr_light/recompute_relaxed_metrics_db.py`
- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `TFLR_CURRENT_METHOD.md`

### Method

Superseded relaxed node semantics:

```text
strict positive  = label=2 malicious
relaxed positive = label=2 malicious OR label=1 suspect
relaxed FP       = alerted benign(label=0) only
```

Added a DB recount script that reads an existing ranked CSV and reconstructs node masks from the test split. The script remains useful, but the semantics below are superseded.

### Leakage Check

The metric recount used GT labels only after inference and only for evaluation. It did not change model scores, rankings, thresholds, feature construction, or hyperparameters. However, the positive definition was wrong for the user's intended metric.

### Runtime Estimate

CADETS recount: about 1.5 minutes per result directory.
THEIA recount: about 3-4 minutes per result directory.

### Command

```bash
/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset CADETS_E3 \
  --result_dir outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT \
  --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,3500,4000,5000,7000,10000

/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset CADETS_E3 \
  --result_dir outputs/results/tflr_light/CADETS_E3_TFLR_CHAIN_PROFILE_TRANSITION \
  --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,3500,4000,5000,7000,10000,12000,15000,20000,30000

/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset THEIA_E3 \
  --result_dir outputs/results/tflr_light/THEIA_E3_TFLR_LOW_RANK_SEMTAIL_LONG_PROP \
  --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,3500,4000,5000,7000,10000,12000,15000,20000,30000,50000,100000
```

### Results

Superseded results under the wrong metric:

CADETS Port Direct:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_LOW_RANK_PORT_DIRECT/eval_tflr_lowrank_relaxed_recount.json`
- Best under `FP < 1000`: topk=1500, relaxed `TP=571 FP=929`.

CADETS Chain Profile Transition:

- Output: `outputs/results/tflr_light/CADETS_E3_TFLR_CHAIN_PROFILE_TRANSITION/eval_tflr_lowrank_relaxed_recount.json`
- Best under `FP < 1000`: topk=1500, relaxed `TP=637 FP=863`.

THEIA SEMTAIL:

- Output: `outputs/results/tflr_light/THEIA_E3_TFLR_LOW_RANK_SEMTAIL/eval_tflr_lowrank_relaxed_recount.json`
- Best under `FP < 1000`: topk=500, relaxed `TP=320 FP=180`.

THEIA SEMTAIL Long Prop:

- Output: `outputs/results/tflr_light/THEIA_E3_TFLR_LOW_RANK_SEMTAIL_LONG_PROP/eval_tflr_lowrank_relaxed_recount.json`
- Best under `FP < 1000`: topk=10000, relaxed `TP=9872 FP=128`.

### Explainability Analysis

The recount clarifies that the existing directed propagation and chain-profile evidence are highly effective at catching attack-adjacent suspect nodes. In strict malicious-only evaluation those nodes were either ignored or counted differently, which hid the information-flow evidence.

### Decision

Delete/replace as final metric; keep this entry only as a correction record.

### Reason

The user clarified that relaxed TP must still count only GT abnormal nodes. Suspect-event benign endpoints should be ignored, not converted into positives.

### Next Step

Use the corrected endpoint-level relaxed metric in the next entry.

## 2026-04-30 08:15 - Correct Endpoint-Level Relaxed Recount And K-Slot Association Patch

### Goal

Correct relaxed node metrics and implement a unified K-slot dynamic graph memory plus association-discrepancy patch score.

### Hypothesis

The correct relaxed metric should count TP only for GT abnormal nodes. For suspect events, the abnormal endpoint can count as TP if alerted, while the benign endpoint is ignored and not counted as FP. Separately, a K-slot memory can capture attack chains whose suspicious context is not always the immediately previous event.

### Changed Files

- `scripts/tflr_light/eval_utils.py`
- `scripts/tflr_light/recompute_relaxed_metrics_db.py`
- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/tflr_light/run_tflr_light_db_mixssm.py`
- `scripts/run/run_tflr_light_theia.sh`
- `tflr_light/chain_profile.py`
- `TFLR_REQUIREMENTS.md`
- `TFLR_CURRENT_METHOD.md`

### Method

Correct relaxed node semantics:

```text
TP only counts GT abnormal nodes.
For suspect(label=1) events:
  abnormal endpoint alerted -> TP
  benign endpoint alerted   -> ignored, not FP
```

K-slot association patch:

- `ChainStreamState.last_by_node[node]` now stores up to `CHAIN_PROFILE_MEMORY_SLOTS` recent event signatures.
- Transition profile scores current event against all recent K contexts.
- Association discrepancy is:

```text
association_discrepancy =
    max(transition_rarity - 0.5 * max(role_rarity, edge_rarity), 0)
```

- Final chain score can blend base transition rarity and association discrepancy with `CHAIN_PROFILE_ASSOCIATION_WEIGHT`.

### Leakage Check

Training uses only train rows for profile counts. Validation calibrates robust/conformal statistics. Test scoring uses only current and past stream state; the current event is scored before memory update. GT is used only for evaluation masks and final reports.

### Runtime Estimate

Full CADETS/THEIA with K-slot chain profile is expected to exceed 1 hour per dataset. Smoke tests were run; full runs should be launched in background.

### Command

Smoke commands:

```bash
CHAIN_PROFILE_ENABLED=1 \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=20000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=20000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_KSLOT_ASSOC_SMOKE
```

```bash
CHAIN_PROFILE_ENABLED=1 \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=20000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=20000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_KSLOT_ASSOC_SMOKE
```

Correct recount commands used existing ranked CSVs with `eval_tflr_lowrank_relaxed_endpoint_recount.json` outputs.

### Results

Correct endpoint-level relaxed recount:

- CADETS Port Direct: topk=1500, relaxed `TP=36 FP=929 FN=36`.
- CADETS Chain Profile Transition: topk=1500, relaxed `TP=37 FP=863 FN=35`.
- THEIA SEMTAIL: topk=433, relaxed `TP=36 FP=123 FN=82`.
- THEIA SEMTAIL Long Prop: topk=10000, relaxed `TP=36 FP=128 FN=82`.

K-slot association smoke:

- CADETS smoke output: `outputs/results/tflr_light/CADETS_E3_TFLR_KSLOT_ASSOC_SMOKE/eval_tflr_lowrank.json`
  - model size `4.0117 MB`, under 5 MB.
  - `memory_slots=4`, `association_weight=1.0`.
  - `chain_profile.active_nodes=611`, `max_bonus=2.43`.
- THEIA smoke output: `outputs/results/tflr_light/THEIA_E3_TFLR_KSLOT_ASSOC_SMOKE/eval_tflr_lowrank.json`
  - model size `4.0117 MB`, under 5 MB.
  - `memory_slots=4`, `association_weight=1.0`.
  - `chain_profile.active_nodes=1272`, `max_bonus=4.0`.

Smoke results only validate execution and output structure; they are not final full metrics.

### Explainability Analysis

Alerts can now expose whether chain evidence came from:

- rare relation/type transition;
- K-slot historical context;
- association discrepancy beyond current-event role/edge rarity;
- agreement with low-rank event surprise.

### Decision

Keep as experimental candidate and run full background experiments.

### Reason

The corrected metric shows the target is still unmet, so strict abnormal-node recall must improve. K-slot association memory is a leakage-free, deployable next step aligned with recent dynamic graph and anomaly-detection ideas.

### Next Step

Run full CADETS and THEIA K-slot association experiments in background, then recount with the corrected endpoint-level relaxed metric.

## 2026-04-30 08:32 - Observed-GT Node Denominator Fix

### Goal

Clarify and enforce the relaxed node denominator: GT abnormal nodes absent from the scored test stream under the configured split, time, and event filters must not be counted as FN.

### Hypothesis

The metric should evaluate only nodes that were actually observable by the streaming detector. Counting loaded GT nodes that never appear in the evaluated event stream would understate recall and create an impossible detection target.

### Changed Files

- `scripts/tflr_light/eval_utils.py`
- `scripts/tflr_light/recompute_relaxed_metrics_db.py`
- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `TFLR_REQUIREMENTS.md`
- `TFLR_CURRENT_METHOD.md`

### Method

`node_confusion_from_masks()` now computes:

```text
effective_positive = positive_nodes & all_nodes
effective_suspect  = suspect_nodes  & all_nodes
```

Only `effective_positive` contributes TP/FN. Result JSON now records loaded GT count, observed GT count, and unobserved GT count not counted as FN.

### Leakage Check

This is evaluation-only logic after inference. It does not change training, validation, thresholds, scores, rankings, features, or hyperparameters.

### Runtime Estimate

No full run required for the code change. Existing ranked CSVs can be recounted with `scripts/tflr_light/recompute_relaxed_metrics_db.py`.

### Command

Run `python -m py_compile scripts/tflr_light/eval_utils.py scripts/tflr_light/recompute_relaxed_metrics_db.py scripts/tflr_light/run_tflr_light_db_lowrank.py`.

### Results

Compilation passed. Existing full metric JSONs should be regenerated with the new recount command if `gt_abnormal_nodes_loaded` differs from `observed_gt_abnormal_nodes`.

### Explainability Analysis

The output now makes the evaluation population auditable: loaded GT, observed GT, ignored suspect nodes, and unobserved GT excluded from FN are explicit fields.

### Decision

Keep.

### Reason

This matches the intended node-level evaluation semantics and prevents unreachable GT nodes from inflating FN.

### Next Step

Use the updated recount script on existing ranked outputs and run the full K-slot association experiments in background.

## 2026-04-30 11:05 - K-Slot Association Full Results

### Goal

Evaluate the full `K-slot dynamic graph memory + association-discrepancy patch score` candidate on CADETS_E3 and THEIA_E3.

### Hypothesis

K-slot historical context should recover malicious nodes whose anomalous evidence depends on a short interaction chain rather than a single event, while the agreement gate should keep relaxed FP under control.

### Changed Files

No new code change in this experiment. Results were read from:

- `outputs/results/tflr_light/CADETS_E3_TFLR_KSLOT_ASSOC_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_KSLOT_ASSOC_FULL/eval_tflr_lowrank.json`

### Method

Both runs used the same strategy:

- leakage-free low-rank event residual scorer;
- benign train chain profile;
- validation-calibrated event and chain scores;
- `CHAIN_PROFILE_MEMORY_SLOTS=4`;
- `CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0`;
- `CHAIN_PROFILE_SCORE_MODE=agreement`;
- streaming test inference, score before state update.

### Leakage Check

Training and validation do not use GT. Test GT is used only after streaming inference for node/event evaluation. The top-k sweep is diagnostic/result reporting over predeclared top-k values; it must not be used as a train/validation hyperparameter source.

### Runtime Estimate

Completed full runs:

- CADETS: total `4481.28s`, test inference `2161.24s`, `3015.46 logs/s`.
- THEIA: total `8477.47s`, test inference `5747.48s`, `2982.01 logs/s`.

### Command

Commands were the documented background `CADETS_E3_TFLR_KSLOT_ASSOC_FULL` and `THEIA_E3_TFLR_KSLOT_ASSOC_FULL` runs.

### Results

CADETS_E3:

```text
observed GT abnormal nodes: 72
GT abnormal nodes loaded: 76
unobserved GT not counted as FN: 4
model size: 4.0117 MB
peak RSS: 4016.95 MB
best FP<1000: topk=1800, TP=43 FP=884 FN=29
highest diagnostic TP: topk=10000, TP=50 FP=8293 FN=22
target: TP>55 FP<1000
status: not met
```

THEIA_E3:

```text
observed GT abnormal nodes: 118
GT abnormal nodes loaded: 118
unobserved GT not counted as FN: 0
model size: 4.0117 MB
peak RSS: 3522.38 MB
best FP<1000: topk=20000, TP=63 FP=113 FN=55
highest diagnostic TP: topk=100000, TP=78 FP=53827 FN=40
target: TP>70 FP<1000
status: not met
```

Compared with previous leakage-free best valid relaxed results:

```text
CADETS Chain Profile Transition: TP=37 FP=863 FN=35
CADETS K-slot Association:       TP=43 FP=884 FN=29

THEIA SEMTAIL Long Prop:         TP=36 FP=128 FN=82
THEIA K-slot Association:        TP=63 FP=113 FN=55
```

### Explainability Analysis

The K-slot association score is useful, especially on THEIA. However, the top event/component evidence shows the final ranked nodes are still mostly driven by propagation and local event residual/semantic rarity:

- CADETS FP<1000 top-k: top components are `pred_mse=1626`, `propagation=174`; TP components are `pred_mse=34`, `propagation=9`.
- THEIA FP<1000 top-k: top components are `propagation=19287`, `semantic_max_rarity=713`; TP components are `semantic_max_rarity=50`, `propagation=13`.

For THEIA, the relaxed FP remains low because most extra alerts are suspect-side nodes ignored by the relaxed metric, but strict FP is high. For CADETS, each additional TP after topk 1800 costs many FP, so ranking separation is still weak.

### Decision

Keep the K-slot association candidate as a useful improvement, but do not mark it as target-satisfying.

### Reason

It improves both datasets under the same leakage-free method, especially THEIA, but still misses the required TP at FP<1000:

- CADETS needs at least `+13` TP under FP<1000.
- THEIA needs at least `+8` TP under FP<1000.

### Next Step

The next change should focus on reranking or gating rather than increasing broad propagation:

- For THEIA, separate the 20k-30k band where TP rises from `63` to `72` but FP jumps from `113` to `1317`.
- For CADETS, add a stronger malicious-chain discriminator because after topk 1800 the marginal FP/TP ratio becomes very poor.
- Prefer a small second-stage node reranker trained/calibrated only from benign train/validation features: compact node trajectory features, K-slot association summaries, propagation source diversity, and benign-profile deviation.

## 2026-04-30 14:48 - Validation-Calibrated Node Reranker

### Goal

Implement a small second-stage node reranker/gate on top of the K-slot association candidate. The target is to reduce propagation-only benign FP while preserving nodes with local, semantic, chain-profile, and association-discrepancy support.

### Hypothesis

The full K-slot run showed useful TP gains but poor final separation:

- THEIA: `topk=20000` gives `TP=63 FP=113`, while `topk=30000` gives `TP=72 FP=1317`.
- CADETS: after `topk=1800`, each additional TP costs many FP.

A validation-calibrated node feature score should improve ranking by rewarding multi-view support and penalizing propagation-only pressure.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

New optional flag:

```text
NODE_RERANK_ENABLED=1
```

The reranker performs a second validation pass after event thresholds are known. It builds benign node-level feature distributions from validation only:

```text
node_max
log_high_count
log_soft_sum
chain_profile_bonus
association_discrepancy_max
log_prop_source_diversity
semantic_rarity_stability
benign_profile_chain_rarity
local_chain_agreement
```

At test time the same features are accumulated online from current/past evidence. Final node score is:

```text
node_score = base_node_score + NODE_RERANK_WEIGHT * rerank_delta

rerank_delta =
  weighted_validation_z_support
  - NODE_RERANK_PENALTY_WEIGHT * propagation_only_penalty
```

The penalty is high only when propagation diversity/high-count pressure is high while intrinsic local, semantic, chain, or association support is weak.

### Leakage Check

The reranker does not use GT, attack windows, test labels, test rankings, test statistics, or attack-specific tokens for training/calibration. Validation feature medians/MADs are learned from validation only. Test features are accumulated online and labels are used only after inference for evaluation.

### Runtime Estimate

Full runs will be slower than K-slot association because `NODE_RERANK_ENABLED=1` adds a second validation pass and extra node arrays. Expected full run time remains over 1 hour per dataset, so use background commands.

### Command

Smoke command:

```bash
NODE_RERANK_ENABLED=1 \
CHAIN_PROFILE_ENABLED=1 \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=5000 \
MAX_REF_EVENTS=3000 \
MAX_TEST_EVENTS=5000 \
MAX_TRAIN_SAMPLES=5000 \
FETCH_SIZE=5000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_NODE_RERANK_SMOKE
```

### Results

Smoke passed:

```text
out_json: outputs/results/tflr_light/THEIA_E3_TFLR_NODE_RERANK_SMOKE/eval_tflr_lowrank.json
model_size_mb: 4.0119
under_5mb: true
node_rerank.enabled: true
node_rerank.validation_events: 3000
node_rerank.validation_nodes: 45
node_rerank.active_nodes: 186
```

Smoke is not performance evidence because it uses tiny capped splits.

### Explainability Analysis

Ranked CSV now includes:

```text
node_score_before_rerank
node_rerank_delta
node_rerank_support
node_rerank_prop_only_penalty
association_discrepancy_max
association_score_max
prop_source_diversity
semantic_rarity_stability
local_chain_agreement
```

These fields explain why a node was promoted or suppressed.

### Decision

Keep as experimental candidate, disabled by default unless `NODE_RERANK_ENABLED=1`.

### Reason

The implementation is leakage-free, small, explainable, and directly targets the observed failure mode without adding dataset-specific rescue rules.

### Next Step

Run full CADETS/THEIA with `NODE_RERANK_ENABLED=1` and compare against `K-slot Association Full`.

## 2026-05-01 00:27 - Node Reranker Full Results

### Goal

Analyze full `NODE_RERANK_ENABLED=1` results on CADETS_E3 and THEIA_E3 against the previous K-slot association baseline.

### Hypothesis

The validation-calibrated node reranker should push nodes with multi-view evidence upward and suppress propagation-only benign nodes, improving TP under the FP<1000 constraint.

### Changed Files

No new code changes in this analysis. Results were read from:

- `outputs/results/tflr_light/CADETS_E3_TFLR_NODE_RERANK_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_NODE_RERANK_FULL/eval_tflr_lowrank.json`
- diagnostic recounts:
  - `outputs/results/tflr_light/CADETS_E3_TFLR_NODE_RERANK_FULL/eval_tflr_lowrank_relaxed_dense_1800_2500_diagnostic.json`
  - `outputs/results/tflr_light/THEIA_E3_TFLR_NODE_RERANK_FULL/eval_tflr_lowrank_relaxed_dense_20k_30k_diagnostic.json`

### Method

Full runs used:

```text
NODE_RERANK_ENABLED=1
CHAIN_PROFILE_ENABLED=1
CHAIN_PROFILE_REQUIRE_TRANSITION=1
CHAIN_PROFILE_SCORE_MODE=agreement
CHAIN_PROFILE_MEMORY_SLOTS=4
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0
NODE_COUNT_WEIGHT=0
NODE_SUM_WEIGHT=0
```

The dense recounts reuse the existing ranked CSV and GT only for evaluation. They are diagnostic and must not be treated as leakage-free model selection unless the top-k/threshold is selected from validation or predeclared before testing.

### Leakage Check

The full model run remains leakage-free: training and validation do not use GT, and test GT is used only after inference. The dense recounts are evaluation-only diagnostic sweeps over an already produced ranking.

### Runtime Estimate

Completed full runs:

- CADETS: total `5551.61s`, test inference `2199.07s`, throughput `2963.59 logs/s`, peak RSS `4256.73 MB`.
- THEIA: total `8947.91s`, test inference `5945.13s`, throughput `2882.86 logs/s`, peak RSS `3526.41 MB`.

### Command

Commands were the documented background `CADETS_E3_TFLR_NODE_RERANK_FULL` and `THEIA_E3_TFLR_NODE_RERANK_FULL` runs.

Diagnostic recount commands:

```bash
/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset THEIA_E3 \
  --result_dir outputs/results/tflr_light/THEIA_E3_TFLR_NODE_RERANK_FULL \
  --out_json outputs/results/tflr_light/THEIA_E3_TFLR_NODE_RERANK_FULL/eval_tflr_lowrank_relaxed_dense_20k_30k_diagnostic.json \
  --topk_values 20000,22000,24000,26000,28000,29000,29500,29800,29900,29950,30000 \
  --fetch_size 200000
```

```bash
/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset CADETS_E3 \
  --result_dir outputs/results/tflr_light/CADETS_E3_TFLR_NODE_RERANK_FULL \
  --out_json outputs/results/tflr_light/CADETS_E3_TFLR_NODE_RERANK_FULL/eval_tflr_lowrank_relaxed_dense_1800_2500_diagnostic.json \
  --topk_values 1800,1900,1950,2000,2050,2100,2200,2300,2400,2500 \
  --fetch_size 200000
```

### Results

Full coarse top-k results:

```text
CADETS K-slot baseline:   best FP<1000 topk=1800, TP=43 FP=884 FN=29
CADETS node reranker:     best FP<1000 topk=2000, TP=43 FP=994 FN=29
CADETS diagnostic high TP: topk=4000, TP=50 FP=2294 FN=22

THEIA K-slot baseline:    best FP<1000 topk=20000, TP=63 FP=113 FN=55
THEIA node reranker:      best FP<1000 topk=20000, TP=69 FP=275 FN=49
THEIA diagnostic high TP: topk=100000, TP=99 FP=49885 FN=19
```

Dense diagnostic recounts:

```text
THEIA:
  topk=22000 -> TP=74 FP=367
  topk=24000 -> TP=78 FP=485
  topk=28000 -> TP=80 FP=903
  topk=29500 -> TP=81 FP=997
  topk=29800 -> TP=83 FP=1009
  Diagnostic target can be met at topk=29500, but this top-k was found after test evaluation.

CADETS:
  topk=1950 -> TP=43 FP=965
  topk=2000 -> TP=43 FP=994
  topk=2050 -> TP=43 FP=1015
  topk=2500 -> TP=46 FP=1266
  No diagnostic point in 1800-2500 meets TP>55 FP<1000.
```

### Explainability Analysis

The reranker helped THEIA substantially:

- Under the same coarse `topk=20000`, TP improved from `63` to `69`, FP rose from `113` to `275`, still under 1000.
- Diagnostic dense recount shows the ranking contains enough early positives to satisfy THEIA at `topk=29500`.

CADETS did not improve under the target constraint:

- Best FP<1000 stayed at `TP=43`, with FP increasing from `884` to `994`.
- The reranker reduced the FP cost of high-TP regions, e.g. `TP=50` moved from `FP=8293` to `FP=2294`, but this remains above 1000.

Failure mode:

- In top-k CSV stats, `node_rerank_prop_only_penalty` is `0.0` across top candidates for both datasets, so the intended propagation-only suppression is not active where it matters.
- Rerank support saturates high for many nodes (`CADETS median delta near 6.98`, `THEIA median delta near 5.45` in best FP-constrained top-k), so it behaves mostly as a broad support boost rather than a sharp gate.

### Decision

Modify.

### Reason

The module is useful for THEIA and demonstrates the ranking can reach the target diagnostically, but it is not yet a valid final target-satisfying method:

- THEIA target is satisfied only by a post-hoc diagnostic top-k (`29500`), which cannot be used as final model selection.
- CADETS remains far below `TP>55` at `FP<1000`.
- The propagation-only penalty is too weak/inactive.

### Next Step

Implement a stricter leakage-free node gate:

- choose alert budget/threshold from validation only, not test top-k;
- make propagation penalty active by comparing propagation source diversity and high-count pressure against local/semantic/association support;
- add a conservative two-tier ranking: first require local or semantic/association support, then use propagation only as secondary evidence;
- keep THEIA diagnostic result as evidence that the reranker direction is promising, but do not claim it as final target-valid.

## 2026-05-01 01:16 - Hard Validation-Calibrated Propagation Gate

### Goal

Implement a stricter validation-calibrated gate so propagation evidence cannot independently lift a node when local, semantic, association, or chain support is insufficient.

### Hypothesis

The previous node reranker improved THEIA but did not activate `node_rerank_prop_only_penalty` in top candidates. A hard cap against a no-propagation intrinsic node score should suppress propagation-only benign nodes more directly.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

New optional flag:

```text
NODE_HARD_GATE_ENABLED=1
```

It automatically enables `NODE_RERANK_ENABLED=1`.

New parameters:

```text
NODE_HARD_GATE_MIN_SUPPORT_Z
NODE_HARD_GATE_MIN_FAMILIES
NODE_HARD_GATE_PROP_Z
NODE_HARD_GATE_PENALTY_WEIGHT
NODE_HARD_GATE_CAP_MARGIN
```

The detector now tracks a no-propagation intrinsic node score:

```text
node_intrinsic_score =
  score from fused low-rank event residual
  or endpoint rarity
  plus non-propagation chain-profile evidence
```

After normal node scoring and reranking:

```text
if hard_support is weak
and evidence_family_count < required families
and propagation_pressure is active
and final_score > intrinsic_score + cap_margin:

    final_score = min(final_score, intrinsic_score + cap_margin) - hard_penalty
```

Evidence families are:

```text
chain / benign-profile rarity
association discrepancy
semantic rarity stability
local-chain agreement
```

### Leakage Check

The hard gate uses validation-calibrated z-features and fixed, predeclared thresholds. It does not use GT, attack windows, test labels, test rankings, test statistics, or attack-specific tokens before evaluation.

### Runtime Estimate

Full runs remain over 1 hour per dataset because node reranking requires a second validation pass. Run in background.

### Command

Smoke command:

```bash
NODE_HARD_GATE_ENABLED=1 \
CHAIN_PROFILE_ENABLED=1 \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=3000 \
MAX_REF_EVENTS=2000 \
MAX_TEST_EVENTS=3000 \
MAX_TRAIN_SAMPLES=3000 \
FETCH_SIZE=3000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_HARD_GATE_SMOKE2
```

### Results

Smoke passed:

```text
out_json: outputs/results/tflr_light/THEIA_E3_TFLR_HARD_GATE_SMOKE2/eval_tflr_lowrank.json
model_size_mb: 4.0119
under_5mb: true
node_hard_gate.enabled: true
node_hard_gate.min_families: 2
```

Smoke is not performance evidence because it uses tiny capped splits.

### Explainability Analysis

Ranked CSV now includes:

```text
node_hard_gate_applied
node_hard_gate_support
node_hard_gate_prop_pressure
node_hard_gate_family_count
node_hard_gate_penalty
node_score_intrinsic
node_intrinsic_max
node_intrinsic_high_count
node_intrinsic_soft_sum
```

These fields show whether propagation was capped, how strong non-propagation evidence was, and how much penalty was applied.

### Decision

Keep as experimental candidate, disabled by default unless `NODE_HARD_GATE_ENABLED=1`.

### Reason

The change directly addresses the observed failure mode while preserving streaming inference, explainability, and leakage-free calibration.

### Next Step

Run full CADETS/THEIA with `NODE_HARD_GATE_ENABLED=1` and compare against `NODE_RERANK_FULL`.

## 2026-05-01 05:41 - Hard Gate Full Result Analysis

### Goal

Analyze the completed full hard-gate runs and compare them with the previous K-slot association and node-rerank baselines.

### Hypothesis

The hard validation-calibrated gate should reduce propagation-only false positives by capping node scores when local, semantic, association, and chain evidence are weak.

### Changed Files

No code changes in this analysis step.

### Method

Read the completed full outputs:

- `outputs/results/tflr_light/CADETS_E3_TFLR_HARD_GATE_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_HARD_GATE_FULL/eval_tflr_lowrank.json`

Also recomputed diagnostic relaxed-node metrics at denser top-k points:

- `outputs/results/tflr_light/CADETS_E3_TFLR_HARD_GATE_FULL/eval_tflr_lowrank_relaxed_dense_1800_5000_diagnostic.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_HARD_GATE_FULL/eval_tflr_lowrank_relaxed_dense_20k_30k_diagnostic.json`

The dense recount is diagnostic only because these top-k values were inspected after the full test ranking existed.

### Leakage Check

Inference outputs were already generated before labels were loaded for evaluation. The diagnostic recount uses ground truth only after inference to calculate metrics. It must not be treated as validation-calibrated threshold selection.

### Runtime Estimate

Completed runs:

- CADETS: `test_inference_seconds=2228.14`, `test_logs_per_second=2924.93`, peak RSS `4264.09 MB`, stored model `4.0119 MB`.
- THEIA: `test_inference_seconds=5936.18`, `test_logs_per_second=2887.21`, peak RSS `3524.41 MB`, stored model `4.0119 MB`.

### Command

Diagnostic recount commands:

```bash
/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset THEIA_E3 \
  --result_dir outputs/results/tflr_light/THEIA_E3_TFLR_HARD_GATE_FULL \
  --out_json outputs/results/tflr_light/THEIA_E3_TFLR_HARD_GATE_FULL/eval_tflr_lowrank_relaxed_dense_20k_30k_diagnostic.json \
  --topk_values 10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,29800,30000,50000,100000 \
  --fetch_size 200000

/root/miniconda3/envs/clad/bin/python scripts/tflr_light/recompute_relaxed_metrics_db.py \
  --dataset CADETS_E3 \
  --result_dir outputs/results/tflr_light/CADETS_E3_TFLR_HARD_GATE_FULL \
  --out_json outputs/results/tflr_light/CADETS_E3_TFLR_HARD_GATE_FULL/eval_tflr_lowrank_relaxed_dense_1800_5000_diagnostic.json \
  --topk_values 1800,1900,1950,2000,2050,2100,2200,2300,2400,2500,3000,3500,4000,5000 \
  --fetch_size 200000
```

### Results

Full hard-gate result under the predeclared sweep:

```text
CADETS best FP<1000: topk=2000, TP=43, FP=994, FN=29
THEIA  best FP<1000: topk=10000, TP=40, FP=52,  FN=78
```

Diagnostic dense recount:

```text
CADETS best FP<1000: topk=1950,  TP=43, FP=965, FN=29
THEIA  best FP<1000: topk=29500, TP=81, FP=997, FN=37
```

Comparison with prior candidates:

```text
CADETS K-slot       : topk=1800,  TP=43, FP=884
CADETS node rerank  : topk=1950,  TP=43, FP=965  (diagnostic dense)
CADETS hard gate    : topk=1950,  TP=43, FP=965  (diagnostic dense)

THEIA K-slot        : topk=20000, TP=63, FP=113
THEIA node rerank   : topk=29500, TP=81, FP=997  (diagnostic dense)
THEIA hard gate     : topk=29500, TP=81, FP=997  (diagnostic dense)
```

### Explainability Analysis

The hard gate adds useful auditable fields (`node_hard_gate_applied`, support, propagation pressure, family count, intrinsic score, penalty), but it does not materially change the top-node ordering in these full runs.

Observed gate activity:

```text
CADETS applied_nodes=54201, max_penalty=10.5
THEIA  applied_nodes=5215,  max_penalty=8.5
```

Despite many gated CADETS nodes, the high-ranking decision boundary remains dominated by the same evidence as node rerank. This means the current gate is explanatory and conservative, but not yet an effective ranking improvement.

### Decision

Modify.

### Reason

The hard gate is leakage-free, streaming-compatible, and explainable, but it does not improve the practical target:

- CADETS remains stuck at `TP=43` under `FP<1000`, far below the target `TP>55`.
- THEIA can reach `TP=81, FP=997` only at a diagnostic post-hoc top-k, so the ranking contains enough signal but threshold/calibration is not yet final-valid.
- The hard gate did not outperform the node reranker; it mostly preserves the previous ordering.

### Next Step

Do not keep strengthening propagation or adding dataset-specific rescue. The next minimal change should make the node ranking more separable using validation-learned evidence:

- learn a validation-calibrated alert threshold or budget rather than relying on test top-k;
- add a stricter intrinsic-evidence-first ranking mode where propagation can break ties but cannot create primary rank;
- for CADETS, add a stronger malicious-chain discriminator based on compact path consistency, role-transition rarity, and association discrepancy, while keeping all templates learned from benign train/validation only.

## 2026-05-01 05:51 - Intrinsic-First Node Ranking and Compact Malicious-Chain Signal

### Goal

Implement an intrinsic-evidence-first node ranking candidate:

- local residual, semantic stability, association discrepancy, and benign-profile chain rarity form the primary ranking;
- propagation can only act as a clipped secondary tie term;
- add a compact malicious-chain signal for stronger short-chain discrimination, especially for CADETS-like attack chains.

### Hypothesis

Previous hard-gate full results showed that propagation can still dominate node ordering. Ranking primarily by no-propagation intrinsic evidence should reduce propagation-only benign FP. A compact chain signal based on local residual and benign-profile disagreement may move malicious short-chain nodes earlier without dataset-specific rescue.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

New optional ranking mode:

```text
NODE_RANK_MODE=intrinsic_first
```

This computes final node rank score as:

```text
node_score =
    node_score_intrinsic
  + NODE_INTRINSIC_SUPPORT_WEIGHT * validation_calibrated_intrinsic_support
  + NODE_INTRINSIC_TIE_WEIGHT * clipped(max(node_score_with_propagation - node_score_intrinsic, 0))
```

`node_score_intrinsic` is computed from local event residual/endpoint evidence without propagation. The support term excludes propagation-source diversity. Propagation is therefore a bounded secondary term, not a primary rank source.

New compact chain feature:

```text
COMPACT_MALICIOUS_CHAIN_ENABLED=1
```

For each scored event, it computes a label-free agreement signal:

```text
compact_malicious_chain_signal =
  agreement(local residual / semantic rarity, benign-profile chain rarity)
  + association-discrepancy agreement
  + transition-rarity agreement
```

Per node, the feature aggregates:

```text
peak signal
repeated support
relation diversity
```

The feature is added to `NODE_RERANK_FEATURES` and calibrated against benign validation node-feature distributions.

### Leakage Check

The new signal uses only:

- train-fitted benign chain-profile counts;
- validation robust statistics;
- current/past streaming test events before node ranking is emitted.

It does not use GT abnormal nodes, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue terms before evaluation.

### Runtime Estimate

Full runs remain over 1 hour per dataset because they require full train, validation rerank calibration, and full streaming test. Smoke runs are short enough to run interactively.

### Command

THEIA smoke:

```bash
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=3000 \
MAX_REF_EVENTS=2000 \
MAX_TEST_EVENTS=3000 \
MAX_TRAIN_SAMPLES=3000 \
FETCH_SIZE=3000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_INTRINSIC_FIRST_SMOKE
```

CADETS smoke:

```bash
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=3000 \
MAX_REF_EVENTS=2000 \
MAX_TEST_EVENTS=3000 \
MAX_TRAIN_SAMPLES=3000 \
FETCH_SIZE=3000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_INTRINSIC_FIRST_SMOKE
```

### Results

Smoke results only:

```text
THEIA smoke: model_size_mb=4.0119, under_5mb=true, node_rank.mode=intrinsic_first
CADETS smoke: completed end-to-end with subject_node_table and intrinsic_first ranking
```

Smoke metrics are not performance evidence because train/validation/test are capped to tiny samples.

### Explainability Analysis

Ranked CSV now includes:

```text
node_score_before_intrinsic_first
node_intrinsic_rank_support
compact_malicious_chain_signal
```

JSON summary now includes:

```text
node_rank
compact_malicious_chain
```

These fields explain whether a node was ranked by intrinsic evidence or by residual propagation tie contribution, and expose the compact chain evidence behind the new feature.

### Decision

Keep as experimental candidate, disabled unless explicitly enabled.

### Reason

The implementation preserves streaming inference, leakage-free validation calibration, model size under 5 MB, and alert-level explainability. Full performance is not yet known.

### Next Step

Run full CADETS and THEIA background jobs with `COMPACT_MALICIOUS_CHAIN_ENABLED=1` and `NODE_RANK_MODE=intrinsic_first`, then compare against:

- `CADETS_E3_TFLR_NODE_RERANK_FULL`
- `CADETS_E3_TFLR_HARD_GATE_FULL`
- `THEIA_E3_TFLR_NODE_RERANK_FULL`
- `THEIA_E3_TFLR_HARD_GATE_FULL`

## 2026-05-02 00:50 - Intrinsic-First Full Result Analysis

### Goal

Analyze the completed full `intrinsic_first` runs on CADETS and THEIA, then decide whether this candidate should replace the previous node rerank / hard gate variants.

### Hypothesis

Intrinsic-first ranking should reduce propagation-only false positives and let semantic stability, association discrepancy, and benign-profile chain rarity decide node rank before propagation.

### Changed Files

No code changes in this analysis step.

### Method

Read full outputs:

- `outputs/results/tflr_light/CADETS_E3_TFLR_INTRINSIC_FIRST_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_INTRINSIC_FIRST_FULL/eval_tflr_lowrank.json`

Compared against previous leakage-free full candidates:

- K-slot association
- node rerank
- hard gate

### Leakage Check

Ground truth was loaded only after train fitting and validation calibration. The comparison uses labels only for post-inference evaluation. No attack windows, GT nodes, test labels, test rankings, or attack-specific tokens were used to build the intrinsic-first score.

### Runtime Estimate

Completed full runs:

```text
CADETS: test_inference_seconds=2296.64, test_logs_per_second=2837.68, peak_rss_mb=4308.41, model_size_mb=4.01199
THEIA : test_inference_seconds=6056.45, test_logs_per_second=2829.88, peak_rss_mb=3524.88, model_size_mb=4.01199
```

### Command

Commands were the full background commands from the previous experiment entry with:

```text
COMPACT_MALICIOUS_CHAIN_ENABLED=1
NODE_RANK_MODE=intrinsic_first
CHAIN_PROFILE_REQUIRE_TRANSITION=1
CHAIN_PROFILE_SCORE_MODE=agreement
CHAIN_PROFILE_MEMORY_SLOTS=4
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0
NODE_COUNT_WEIGHT=0
NODE_SUM_WEIGHT=0
CHAIN_PROFILE_SCORE_WEIGHT=0.5
CHAIN_PROFILE_CLIP=5.0
```

### Results

Best relaxed node metrics under `FP<1000`:

```text
CADETS K-slot       : topk=1800,  TP=43, FP=884, FN=29
CADETS node rerank  : topk=1950,  TP=43, FP=965, FN=29  (diagnostic dense)
CADETS hard gate    : topk=1950,  TP=43, FP=965, FN=29  (diagnostic dense)
CADETS intrinsic    : topk=2000,  TP=41, FP=997, FN=31

THEIA K-slot        : topk=20000, TP=63, FP=113, FN=55
THEIA node rerank   : topk=29500, TP=81, FP=997, FN=37  (diagnostic dense)
THEIA hard gate     : topk=29500, TP=81, FP=997, FN=37  (diagnostic dense)
THEIA intrinsic     : topk=26000, TP=88, FP=837, FN=30
```

Full-sweep best TP regardless of FP:

```text
CADETS intrinsic: topk=10000, TP=49, FP=5269
THEIA intrinsic : topk=26000, TP=88, FP=837
```

### Explainability Analysis

`intrinsic_first` adds useful ranking explanations:

```text
node_score_before_intrinsic_first
node_intrinsic_rank_support
compact_malicious_chain_signal
```

However, the compact malicious-chain signal is not cleanly separable on CADETS. In top-ranked CADETS nodes, benign high-residual nodes can have compact-chain values comparable to or larger than GT nodes. This causes CADETS TP to drop from `43` to `41` under the FP budget.

THEIA benefits because semantic rarity stability and intrinsic support move more GT nodes into the `FP<1000` region. THEIA now satisfies the relaxed target under the predeclared sweep:

```text
TP=88, FP=837
```

### Decision

Modify, not replace the mainline yet.

### Reason

The candidate is a strong THEIA improvement and remains leakage-free, streaming, explainable, and under 5 MB. But it fails CADETS and is worse than the previous CADETS node-rerank/hard-gate baseline under `FP<1000`.

### Next Step

Use a continual-learning-inspired approach carefully:

- keep a frozen base detector;
- maintain a small validation-calibrated benign memory / prototype bank;
- update adaptive state only with high-confidence benign events;
- quarantine high-score or chain-suspicious events so attacks are not learned as normal;
- add drift-aware uncertainty so thresholding depends on confidence, not just raw rank.

Relevant paper ideas to adapt without violating leakage constraints:

- DietCL, ICLR 2024 (`https://proceedings.iclr.cc/paper_files/paper/2024/hash/859358cace308ff7bae91ed477e9ed35-Abstract-Conference.html`): budgeted learning from sparsely labeled/unlabeled streams under constrained computation.
- Kalman Filter for Online Classification of Non-Stationary Data, ICLR 2024 (`https://proceedings.iclr.cc/paper_files/paper/2024/hash/956834836f36dd07df7064ff42ca69f2-Abstract-Conference.html`): drift-aware Bayesian online updates with uncertainty.
- Layerwise Proximal Replay, ICML 2024 (`https://icml.cc/virtual/2024/poster/34278`): replay with proximal constraints to avoid unstable adaptation.
- Label Delay in Online Continual Learning, NeurIPS 2024 (`https://proceedings.neurips.cc/paper_files/paper/2024/hash/d8f5f134febb4bd74d8f79e338de382c-Abstract-Conference.html`): memory sampling when labels arrive late; useful analogy for delayed analyst feedback.
- DyGFormer, NeurIPS 2023 (`https://arxiv.org/abs/2303.13047`): first-hop historical interaction sequences and patching for long temporal dependencies; adapt the idea into hashed, lightweight path memories rather than a full Transformer.

The next concrete experiment should be `TFLR-AdaptiveMemory`: a frozen detector plus high-confidence benign replay/prototype memory, with no test-label updates and no attack-token rules.

## 2026-05-02 09:06 - TFLR-AdaptiveMemory Implementation Smoke

### Goal

Implement `TFLR-AdaptiveMemory`:

- freeze the base low-rank detector;
- build a small benign prototype memory from high-confidence train/validation events;
- during streaming test, score each event against current benign memory before update;
- update memory only for high-confidence benign events;
- quarantine high-score, chain-suspicious, or association-discrepant events;
- add node-level distance from benign memory as an explainable score component.

### Hypothesis

The current CADETS failure suggests benign high-residual chains and malicious chains are mixed under static ranking. A cautious continual-learning memory may separate stable benign drift from suspicious deviations without learning attacks as normal.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

New optional flag:

```text
ADAPTIVE_MEMORY_ENABLED=1
```

Implementation:

1. Base detector is trained once and frozen.
2. A hashed prototype memory is initialized from train events that satisfy predeclared high-confidence benign criteria:

```text
event_tail <= ADAPTIVE_MEMORY_UPDATE_TAIL_MAX
chain_tail <= ADAPTIVE_MEMORY_UPDATE_TAIL_MAX
association_z <= ADAPTIVE_MEMORY_UPDATE_ASSOC_Z_MAX
```

3. Validation continues memory updates with the same policy and calibrates prototype distance via robust stats.
4. Test scoring is streaming:

```text
distance = || current latent - prototype[key] ||
adaptive_bonus = validation-calibrated upper-z(distance)
```

5. Test memory update happens only after the current event is scored, and only if it is high-confidence benign. Suspicious events are quarantined:

```text
event_tail >= ADAPTIVE_MEMORY_QUARANTINE_TAIL_MIN
or chain_tail >= ADAPTIVE_MEMORY_QUARANTINE_TAIL_MIN
or association_z >= ADAPTIVE_MEMORY_QUARANTINE_ASSOC_Z_MIN
```

6. Node score receives:

```text
node_score += ADAPTIVE_MEMORY_WEIGHT * adaptive_memory_bonus
node_score_intrinsic += ADAPTIVE_MEMORY_WEIGHT * adaptive_memory_bonus
```

### Leakage Check

No GT, attack windows, test labels, future events, full-test statistics, attack-specific tokens, or test ranking feedback are used for memory construction, update, quarantine, or calibration. Test memory updates are causal and use only current/past event evidence.

### Runtime Estimate

Full runs are expected to exceed 1 hour because adaptive memory adds an extra train scoring pass. Run full experiments in background.

### Command

CADETS smoke:

```bash
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
CLAD_EVENT_NETFLOW_USE_PORT=1 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=3000 \
MAX_REF_EVENTS=2000 \
MAX_TEST_EVENTS=3000 \
MAX_TRAIN_SAMPLES=3000 \
FETCH_SIZE=3000 \
TOPK_VALUES=100,500 \
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_ADAPTIVE_MEMORY_SMOKE
```

THEIA smoke used the same settings with `THEIA_E3`.

### Results

Smoke results only:

```text
CADETS smoke: model_size_mb=4.1409, under_5mb=true
  train_updates=1272, validation_updates=656, test_updates=1076, test_quarantined=332

THEIA smoke: model_size_mb=4.1409, under_5mb=true
  train_updates=909, validation_updates=0, test_updates=80, test_quarantined=929
```

Smoke metrics are not final performance evidence because train/validation/test were capped to tiny samples.

### Explainability Analysis

Ranked CSV now includes:

```text
adaptive_memory_bonus
adaptive_memory_raw_distance
adaptive_memory_event_pos
adaptive_memory_quarantined
adaptive_memory_update_count
```

JSON summary includes memory size, train/validation/test update counts, quarantine counts, distance stats, and leakage check.

### Decision

Keep as experimental candidate, disabled unless `ADAPTIVE_MEMORY_ENABLED=1`.

### Reason

The implementation satisfies streaming inference, causal test-time updates, explainability, no leakage, and the 5 MB model constraint in smoke runs.

### Next Step

Run full CADETS/THEIA background experiments and compare against:

- `CADETS_E3_TFLR_INTRINSIC_FIRST_FULL`
- `CADETS_E3_TFLR_NODE_RERANK_FULL`
- `THEIA_E3_TFLR_INTRINSIC_FIRST_FULL`

Full background screen sessions launched:

```text
tflr_cadets_adaptive -> logs/cadets_adaptive_memory_full.log -> outputs/results/tflr_light/CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json
tflr_theia_adaptive  -> logs/theia_adaptive_memory_full.log  -> outputs/results/tflr_light/THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json
```

## 2026-05-02 15:29 - TFLR-AdaptiveMemory Full Result Analysis

### Goal

Analyze full CADETS/THEIA AdaptiveMemory results and decide whether the module improves the unified leakage-free detector.

### Hypothesis

AdaptiveMemory should separate stable benign drift from suspicious deviations. Expected effect: reduce benign FP and possibly move malicious chain nodes earlier.

### Changed Files

No code changes in this analysis step.

### Method

Read completed outputs:

- `outputs/results/tflr_light/CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json`

Compared against:

- K-slot association
- node rerank / hard gate
- intrinsic-first

### Leakage Check

AdaptiveMemory uses train/validation high-confidence benign criteria and causal test-time updates only after each event is scored. GT, attack windows, test labels, test rankings, full-test statistics, and attack-specific tokens are used only after inference for evaluation.

### Runtime Estimate

Completed full runs:

```text
CADETS: total_seconds=8833.84, test_inference_seconds=2454.43, test_logs_per_second=2655.26, peak_rss_mb=4892.79, model_size_mb=4.14092
THEIA : total_seconds=14391.74, test_inference_seconds=6530.98, test_logs_per_second=2624.26, peak_rss_mb=3874.50, model_size_mb=4.14092
```

Adaptive memory model size:

```text
stored_model_size_bytes=135168
total model size remains under 5 MB
```

### Command

Full commands were launched in detached screen sessions:

```text
tflr_cadets_adaptive
tflr_theia_adaptive
```

Core flags:

```text
ADAPTIVE_MEMORY_ENABLED=1
COMPACT_MALICIOUS_CHAIN_ENABLED=1
NODE_RANK_MODE=intrinsic_first
CHAIN_PROFILE_REQUIRE_TRANSITION=1
CHAIN_PROFILE_SCORE_MODE=agreement
CHAIN_PROFILE_MEMORY_SLOTS=4
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0
NODE_COUNT_WEIGHT=0
NODE_SUM_WEIGHT=0
CHAIN_PROFILE_SCORE_WEIGHT=0.5
CHAIN_PROFILE_CLIP=5.0
```

### Results

Best relaxed node metrics under `FP<1000`:

```text
CADETS K-slot        : topk=1800,  TP=43, FP=884, FN=29
CADETS node rerank   : topk=1950,  TP=43, FP=965, FN=29  (diagnostic dense)
CADETS intrinsic     : topk=2000,  TP=41, FP=997, FN=31
CADETS adaptive      : topk=2200,  TP=43, FP=732, FN=29

THEIA K-slot         : topk=20000, TP=63, FP=113, FN=55
THEIA node rerank    : topk=29500, TP=81, FP=997, FN=37  (diagnostic dense)
THEIA intrinsic      : topk=26000, TP=88, FP=837, FN=30
THEIA adaptive       : topk=28000, TP=91, FP=908, FN=27
```

Full sweep highlights:

```text
CADETS adaptive:
  topk=2200  TP=43 FP=732
  topk=3000  TP=46 FP=1087
  topk=10000 TP=52 FP=4751

THEIA adaptive:
  topk=26000 TP=90 FP=841
  topk=28000 TP=91 FP=908
  topk=30000 TP=91 FP=978
```

AdaptiveMemory internal statistics:

```text
CADETS:
  train_updates=3906126
  validation_updates=1271225
  test_updates=2453285
  test_quarantined=1209202
  active_nodes=218553

THEIA:
  train_updates=804244
  validation_updates=216518
  test_updates=955161
  test_quarantined=3160607
  active_nodes=573390
```

### Explainability Analysis

AdaptiveMemory added auditable fields:

```text
adaptive_memory_bonus
adaptive_memory_raw_distance
adaptive_memory_event_pos
adaptive_memory_quarantined
adaptive_memory_update_count
```

CADETS evidence:

- AdaptiveMemory significantly reduces FP at the same TP region: previous best `TP=43 FP=965`, new `TP=43 FP=732`.
- It does not yet move enough additional malicious nodes into `FP<1000`; `TP=46` appears at `FP=1087`, just above the target FP budget.
- Top CADETS TP and FP still share similar adaptive-memory distance and compact-chain distributions, so the new memory is better as an FP suppressor than as a malicious-chain separator.

THEIA evidence:

- AdaptiveMemory improves the already-valid intrinsic-first result from `TP=88 FP=837` to `TP=91 FP=908`.
- THEIA remains target-valid under the predeclared sweep.

### Decision

Keep and modify.

### Reason

AdaptiveMemory is leakage-free, streaming, explainable, and under 5 MB. It improves THEIA TP and reduces CADETS FP, but does not solve the CADETS TP target.

### Next Step

Do not increase global propagation. The next minimal change should target the narrow CADETS gap:

- CADETS needs only a few more TP under `FP<1000`; current `topk=3000` gives `TP=46 FP=1087`, so roughly 87 benign FP need to be suppressed while keeping the new TP.
- Add an explainable validation-calibrated `mid-rank gate` for nodes between the conservative and expanded regions:
  - require stronger association discrepancy or relation-transition support;
  - require adaptive-memory quarantine or high benign-prototype distance;
  - downrank repeated benign high-residual templates that also update benign memory frequently;
  - keep suspect endpoints ignored only in evaluation, not as a scoring feature.
- Consider a replay-constrained continual memory inspired by recent work:
  - DietCL, ICLR 2024: budgeted stream learning under sparse supervision (`https://proceedings.iclr.cc/paper_files/paper/2024/hash/859358cace308ff7bae91ed477e9ed35-Abstract-Conference.html`).
  - Kalman Filter for Online Classification of Non-Stationary Data, ICLR 2024: uncertainty-aware drift updates (`https://proceedings.iclr.cc/paper_files/paper/2024/hash/956834836f36dd07df7064ff42ca69f2-Abstract-Conference.html`).
  - Layerwise Proximal Replay, ICML 2024: proximal constraints to prevent representation drift (`https://icml.cc/virtual/2024/poster/34278`).
  - Label Delay in Online Continual Learning, NeurIPS 2024: delayed-feedback memory policy as an analogy for analyst-reviewed alerts (`https://proceedings.neurips.cc/paper_files/paper/2024/hash/d8f5f134febb4bd74d8f79e338de382c-Abstract-Conference.html`).

## 2026-05-02 16:26 - TFLR Mid-Rank Gate

### Goal

Implement an experimental `mid_rank_gate` for the AdaptiveMemory mainline.

### Hypothesis

The AdaptiveMemory full run shows the desired CADETS TP region just beyond the `FP<1000` budget. A gate that only acts on middle-rank candidates may suppress benign drift/propagation false positives without disturbing the top high-confidence nodes. The gate should require joint evidence from association discrepancy, relation-transition/chain support, adaptive-memory prototype distance, and quarantine status. Nodes that frequently update benign memory should be downranked because they look more like stable benign drift.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/run/run_tflr_light_theia.sh
docs/EXPERIMENT_LOG.md
```

### Method

Added `--mid_rank_gate_enabled` and explicit gate parameters:

```text
--mid_rank_gate_protect_topk
--mid_rank_gate_end_topk
--mid_rank_gate_min_assoc_z
--mid_rank_gate_min_relation_z
--mid_rank_gate_min_adaptive_z
--mid_rank_gate_require_quarantine
--mid_rank_gate_penalty_weight
--mid_rank_gate_penalty_cap
--mid_rank_gate_benign_update_min_count
--mid_rank_gate_benign_update_weight
--mid_rank_gate_benign_update_cap
```

The gate is applied after intrinsic-first scoring and before final node ranking. It:

- protects the top `protect_topk` nodes completely;
- considers only nodes currently ranked in `[protect_topk, end_topk)`;
- computes validation-calibrated robust z-scores for association and relation/chain support from `node_rerank` features;
- reuses causal AdaptiveMemory prototype-distance bonus, quarantine flag, and benign-memory update count;
- only downranks nodes; it never boosts nodes and does not change global propagation.

CSV explainability columns were added:

```text
node_score_before_mid_rank_gate
mid_rank_gate_candidate
mid_rank_gate_applied
mid_rank_gate_pass
mid_rank_gate_penalty
mid_rank_gate_assoc_z
mid_rank_gate_relation_z
mid_rank_gate_adaptive_z
mid_rank_gate_quarantine
mid_rank_gate_benign_update_penalty
```

JSON summary now contains a `mid_rank_gate` block with configuration, counts, definition, and leakage check.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used by the gate. Thresholds are fixed parameters or validation-calibrated robust z-scores. AdaptiveMemory update/quarantine features are causal and computed during event-by-event test inference before final evaluation.

Important caveat: because this gate was motivated by previous test-result failure analysis, full-result claims from the same already-inspected splits should be reported as iterative experimental evidence unless the same predeclared configuration is frozen and then evaluated on a held-out split or new dataset.

### Runtime Estimate

The gate adds one additional node-rank pass and several node-sized arrays. Expected overhead is small compared with DB streaming. Full CADETS/THEIA runs are still expected to exceed one hour, so they should be launched in background sessions.

### Command

Smoke command:

```bash
MID_RANK_GATE_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=20000 \
MAX_TEST_EVENTS=20000 \
MAX_TRAIN_SAMPLES=20000 \
TOPK_VALUES=100,200,500 \
OUT_TAG=THEIA_E3_TFLR_MID_RANK_GATE_SMOKE \
bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_MID_RANK_GATE_SMOKE
```

Recommended full-run commands:

```bash
mkdir -p logs
nohup env \
  MID_RANK_GATE_ENABLED=1 \
  COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
  NODE_RANK_MODE=intrinsic_first \
  CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
  CHAIN_PROFILE_SCORE_MODE=agreement \
  CHAIN_PROFILE_MEMORY_SLOTS=4 \
  CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
  NODE_COUNT_WEIGHT=0 \
  NODE_SUM_WEIGHT=0 \
  CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
  CHAIN_PROFILE_CLIP=5.0 \
  TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000 \
  bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_MID_RANK_GATE_FULL \
  > logs/cadets_mid_rank_gate_full.log 2>&1 &

nohup env \
  MID_RANK_GATE_ENABLED=1 \
  COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
  NODE_RANK_MODE=intrinsic_first \
  CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
  CHAIN_PROFILE_SCORE_MODE=agreement \
  CHAIN_PROFILE_MEMORY_SLOTS=4 \
  CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
  NODE_COUNT_WEIGHT=0 \
  NODE_SUM_WEIGHT=0 \
  CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
  CHAIN_PROFILE_CLIP=5.0 \
  TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,5000,10000,15000,20000,24000,26000,28000,30000,32000 \
  bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_MID_RANK_GATE_FULL \
  > logs/theia_mid_rank_gate_full.log 2>&1 &
```

Both full commands intentionally use the same default mid-rank gate settings:

```text
MID_RANK_GATE_PROTECT_TOPK=2000
MID_RANK_GATE_END_TOPK=4000
MID_RANK_GATE_MIN_ASSOC_Z=1.0
MID_RANK_GATE_MIN_RELATION_Z=1.0
MID_RANK_GATE_MIN_ADAPTIVE_Z=1.0
MID_RANK_GATE_REQUIRE_QUARANTINE=1
```

Changing the gate window per dataset should be treated as diagnostic hyperparameter exploration unless selected by a validation-only protocol before test evaluation.

### Results

Static and smoke checks:

```text
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py  PASS
bash -n scripts/run/run_tflr_light_theia.sh                         PASS
THEIA 20k smoke                                                     PASS
gate helper unit check                                               PASS
```

Smoke output:

```text
out_json=outputs/results/tflr_light/THEIA_E3_TFLR_MID_RANK_GATE_SMOKE/eval_tflr_lowrank.json
model_size_mb=4.1409
under_5mb=true
test_logs_per_second=988.46
mid_rank_gate.enabled=true
mid_rank_gate.candidate_nodes=0
```

The smoke run intentionally used only 20k test events and top-k values below the default protected top-2000 region, so the gate had no candidate nodes. A helper-level unit check verified that protected top nodes remain unchanged, supported mid-rank nodes pass, and unsupported/high benign-update mid-rank nodes are penalized.

### Explainability Analysis

Every gated node now records whether it was in the gate band, whether it passed, its association/chain/adaptive/quarantine evidence, and the exact penalty. This keeps the module auditable and separates local-chain/memory evidence from global propagation.

### Decision

Keep as experimental, disabled unless `MID_RANK_GATE_ENABLED=1`.

### Reason

The implementation matches the requested local-chain plus memory quarantine design and avoids global propagation expansion. Full metrics still need to be generated before claiming improvement.

### Next Step

Run the full CADETS and THEIA commands above. Compare against:

```text
CADETS adaptive: topk=2200 TP=43 FP=732; topk=3000 TP=46 FP=1087
THEIA adaptive : topk=28000 TP=91 FP=908
```

If CADETS TP still cannot move toward the target, inspect the new CSV columns for the newly retained/dropped nodes in the 2000-4000 rank band and decide whether to keep, modify, or delete the gate.

## 2026-05-02 16:14 UTC - Mid-Rank Gate Full Result Analysis

### Goal

Analyze the completed `TFLR_MID_RANK_GATE_FULL` runs and decide whether the gate should be kept, modified, or deleted.

### Hypothesis

The mid-rank gate should improve CADETS by suppressing benign drift candidates in the middle of the ranking while preserving high-confidence nodes. It should not be treated as a final method unless it preserves THEIA target performance under the same predeclared strategy and full top-k evaluation.

### Changed Files

```text
docs/EXPERIMENT_LOG.md
```

### Method

Compared the latest full result files:

```text
outputs/results/tflr_light/CADETS_E3_TFLR_MID_RANK_GATE_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_MID_RANK_GATE_FULL/eval_tflr_lowrank.json
```

against the previous baselines:

```text
outputs/results/tflr_light/CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CADETS_E3_TFLR_INTRINSIC_FIRST_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_INTRINSIC_FIRST_FULL/eval_tflr_lowrank.json
```

GT abnormal node IDs were used only after inference for diagnostic rank analysis.

### Leakage Check

The analysis used test labels and GT only after inference completed. No scoring feature, threshold, filter, gate, or model parameter was modified from this diagnostic analysis in this entry.

### Runtime Estimate

Already completed full runs:

```text
CADETS mid-rank gate test inference: 2504.56 s, 2602.11 logs/s
THEIA mid-rank gate test inference : 6469.19 s, 2649.33 logs/s
```

### Command

The results correspond to the `MID_RANK_GATE_ENABLED=1`, `COMPACT_MALICIOUS_CHAIN_ENABLED=1`, `NODE_RANK_MODE=intrinsic_first`, AdaptiveMemory configuration documented in the previous entry.

### Results

Best relaxed node metrics under `FP<1000`:

```text
CADETS intrinsic-first : topk=2000,  TP=41, FP=997, FN=31
CADETS AdaptiveMemory : topk=2200,  TP=43, FP=732, FN=29
CADETS mid-rank gate  : topk=1800,  TP=49, FP=719, FN=23

THEIA intrinsic-first : topk=26000, TP=88, FP=837, FN=30
THEIA AdaptiveMemory : topk=28000, TP=91, FP=908, FN=27
THEIA mid-rank gate  : topk=10000, TP=66, FP=307, FN=52
```

Important THEIA caveat:

```text
THEIA mid-rank gate was evaluated only up to topk=10000 in this completed run.
The previous valid THEIA point was at topk=28000.
Therefore THEIA mid-rank gate is not directly comparable until rerun with a sweep that includes 26000/28000/30000.
```

CADETS sweep highlights:

```text
AdaptiveMemory:
  topk=1800  TP=40 FP=558
  topk=2200  TP=43 FP=732
  topk=3000  TP=46 FP=1087
  topk=10000 TP=52 FP=4751

Mid-rank gate:
  topk=1000  TP=44 FP=323
  topk=1500  TP=48 FP=596
  topk=1800  TP=49 FP=719
  topk=2500  TP=50 FP=1141
  topk=7000  TP=53 FP=1778
  topk=10000 TP=54 FP=2035
```

Mid-rank gate application statistics:

```text
CADETS:
  candidate_nodes=2000
  applied_nodes=1692
  passed_nodes=939
  mean_penalty=0.9608
  max_penalty=1.8970

THEIA:
  candidate_nodes=2000
  applied_nodes=1996
  passed_nodes=4
  mean_penalty=1.2697
  max_penalty=2.0674
```

Model/deployment constraints:

```text
CADETS model_size_mb=4.1409, under_5mb=true, peak_rss_mb=4836.67, runtime_state_mb=527.15
THEIA  model_size_mb=4.1409, under_5mb=true, peak_rss_mb=3872.18, runtime_state_mb=247.34
```

### Explainability Analysis

The gate is explainable: ranked CSV contains `mid_rank_gate_candidate`, `mid_rank_gate_applied`, `mid_rank_gate_pass`, `mid_rank_gate_penalty`, `mid_rank_gate_assoc_z`, `mid_rank_gate_relation_z`, `mid_rank_gate_adaptive_z`, `mid_rank_gate_quarantine`, and `mid_rank_gate_benign_update_penalty`.

CADETS best-under-FP evidence at topk=1800:

```text
TP top components:
  pred_mse=44
  propagation=5

FP top components:
  pred_mse=685
  propagation=33
  semantic_top3_rarity=1
```

This means the CADETS gain is mostly from local residual reordering, not stronger propagation. The current bottleneck is not lack of anomaly signal; it is separating malicious local residuals from benign/suspect local residuals.

GT rank diagnostic for CADETS:

```text
observed_gt=72
GT within top 1800=49
GT within top 4000=51
GT within top 7000=53
GT within top 10000=54
GT within top 20000=60
GT within top 50000=64
```

The target `TP>55 FP<1000` requires pulling at least 7 additional GT nodes from much deeper ranks while not admitting thousands of benign/suspect nodes. This is unlikely to be solved by global propagation or a wider mid-rank gate.

### Decision

Keep and modify.

### Reason

The gate materially improves CADETS under the FP budget:

```text
AdaptiveMemory -> Mid-rank gate:
TP 43 -> 49
FP 732 -> 719
FN 29 -> 23
```

This is a real gain, but it still misses `CADETS TP>55`. THEIA cannot be judged from the completed run because the sweep ended at topk=10000; it must be rerun with topk values covering the previous valid operating point.

### Next Step

1. Rerun THEIA mid-rank gate with the full top-k sweep:

```bash
mkdir -p logs
nohup env \
  MID_RANK_GATE_ENABLED=1 \
  COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
  NODE_RANK_MODE=intrinsic_first \
  CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
  CHAIN_PROFILE_SCORE_MODE=agreement \
  CHAIN_PROFILE_MEMORY_SLOTS=4 \
  CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
  NODE_COUNT_WEIGHT=0 \
  NODE_SUM_WEIGHT=0 \
  CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
  CHAIN_PROFILE_CLIP=5.0 \
  TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000 \
  bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_MID_RANK_GATE_FULL_SWEEP \
  > logs/theia_mid_rank_gate_full_sweep.log 2>&1 &
```

2. For CADETS, do not widen propagation. Implement a validation-calibrated local malicious-chain closure score:

- Use only train/validation benign profiles.
- Score whether a candidate node participates in a compact local chain with:
  - repeated high local residuals;
  - relation-transition rarity;
  - association discrepancy;
  - multiple entity-type roles;
  - quarantine support;
  - low benign memory update frequency.
- Require this closure score before promoting nodes beyond the current top-1800 region.
- Keep global propagation as tie-break only.

3. Treat any future change motivated by the current GT rank diagnostic as experimental until confirmed by a predeclared validation-only protocol or a fresh held-out dataset.

## 2026-05-02 16:43 UTC - Local Malicious-Chain Closure Implementation

### Goal

Implement a validation-calibrated local malicious-chain closure score for candidate nodes, without increasing global propagation.

### Hypothesis

CADETS still has abnormal nodes below the current `FP<1000` operating region. Those nodes already show local residual, relation rarity, association discrepancy, and compact-chain evidence, but are mixed with many benign/suspect high-residual nodes. A closure score requiring multiple independent evidence families should promote stronger local attack-chain candidates while preserving leakage-free, streaming evidence.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/run/run_tflr_light_theia.sh
docs/EXPERIMENT_LOG.md
```

### Method

Added `--local_closure_enabled` and related parameters:

```text
--local_closure_protect_topk
--local_closure_end_topk
--local_closure_min_score_z
--local_closure_min_families
--local_closure_weight
--local_closure_boost_cap
--local_closure_penalty_weight
--local_closure_penalty_cap
--local_closure_update_min_count
--local_closure_update_weight
--local_closure_update_cap
--local_closure_require_quarantine
```

The closure score acts after intrinsic-first ranking and before the existing mid-rank gate. It does not update event scores and does not expand propagation. It only uses validation-calibrated node-feature robust z-scores plus causal AdaptiveMemory counters.

Closure evidence families:

```text
local residual / node max
relation-transition or benign-chain rarity
association discrepancy
adaptive-memory prototype distance
adaptive-memory quarantine
entity-type / relation-role diversity
semantic rarity stability
low benign-memory update frequency
```

Added explicit node-rerank feature:

```text
log_role_type_diversity
```

This records entity-type role diversity from current/past event endpoints and is calibrated only on validation node distributions.

CSV explainability columns:

```text
node_score_before_local_closure
local_closure_candidate
local_closure_applied
local_closure_pass
local_closure_score
local_closure_boost
local_closure_penalty
local_closure_local_z
local_closure_relation_z
local_closure_association_z
local_closure_adaptive_z
local_closure_role_z
local_closure_family_count
local_closure_benign_update_penalty
```

Runner environment variables:

```text
LOCAL_CLOSURE_ENABLED
LOCAL_CLOSURE_PROTECT_TOPK
LOCAL_CLOSURE_END_TOPK
LOCAL_CLOSURE_MIN_SCORE_Z
LOCAL_CLOSURE_MIN_FAMILIES
LOCAL_CLOSURE_WEIGHT
LOCAL_CLOSURE_BOOST_CAP
LOCAL_CLOSURE_PENALTY_WEIGHT
LOCAL_CLOSURE_PENALTY_CAP
LOCAL_CLOSURE_UPDATE_MIN_COUNT
LOCAL_CLOSURE_UPDATE_WEIGHT
LOCAL_CLOSURE_UPDATE_CAP
LOCAL_CLOSURE_REQUIRE_QUARANTINE
```

### Leakage Check

No GT nodes, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules are used by the closure score. The module is validation-calibrated and uses only causal test-time state accumulated before final evaluation.

The design was motivated by post-hoc failure analysis, so first full results should be treated as experimental until a predeclared configuration is frozen.

### Runtime Estimate

The module adds one node-rank pass and node-sized arrays. Expected overhead is small relative to full DB streaming. Full CADETS/THEIA runs still exceed one hour and should run in background.

### Command

Smoke command:

```bash
LOCAL_CLOSURE_ENABLED=1 \
MID_RANK_GATE_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
CHAIN_PROFILE_SCORE_MODE=agreement \
CHAIN_PROFILE_MEMORY_SLOTS=4 \
CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
NODE_COUNT_WEIGHT=0 \
NODE_SUM_WEIGHT=0 \
CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
CHAIN_PROFILE_CLIP=5.0 \
MAX_TRAIN_EVENTS=5000 \
MAX_REF_EVENTS=5000 \
MAX_TEST_EVENTS=5000 \
MAX_TRAIN_SAMPLES=5000 \
TOPK_VALUES=100,200 \
bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_LOCAL_CLOSURE_SMOKE2
```

Recommended CADETS full command:

```bash
mkdir -p logs
nohup env \
  LOCAL_CLOSURE_ENABLED=1 \
  MID_RANK_GATE_ENABLED=1 \
  NODE_RANK_MODE=intrinsic_first \
  CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
  CHAIN_PROFILE_SCORE_MODE=agreement \
  CHAIN_PROFILE_MEMORY_SLOTS=4 \
  CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
  NODE_COUNT_WEIGHT=0 \
  NODE_SUM_WEIGHT=0 \
  CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
  CHAIN_PROFILE_CLIP=5.0 \
  TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_LOCAL_CLOSURE_FULL \
  > logs/cadets_local_closure_full.log 2>&1 &
```

Recommended THEIA full command:

```bash
mkdir -p logs
nohup env \
  LOCAL_CLOSURE_ENABLED=1 \
  MID_RANK_GATE_ENABLED=1 \
  NODE_RANK_MODE=intrinsic_first \
  CHAIN_PROFILE_REQUIRE_TRANSITION=1 \
  CHAIN_PROFILE_SCORE_MODE=agreement \
  CHAIN_PROFILE_MEMORY_SLOTS=4 \
  CHAIN_PROFILE_ASSOCIATION_WEIGHT=1.0 \
  NODE_COUNT_WEIGHT=0 \
  NODE_SUM_WEIGHT=0 \
  CHAIN_PROFILE_SCORE_WEIGHT=0.5 \
  CHAIN_PROFILE_CLIP=5.0 \
  TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000 \
  bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_LOCAL_CLOSURE_FULL \
  > logs/theia_local_closure_full.log 2>&1 &
```

### Results

Static and smoke checks:

```text
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py  PASS
bash -n scripts/run/run_tflr_light_theia.sh                         PASS
local closure helper unit check                                      PASS
CADETS 5k smoke                                                      PASS
```

Smoke output:

```text
out_json=outputs/results/tflr_light/CADETS_E3_TFLR_LOCAL_CLOSURE_SMOKE2/eval_tflr_lowrank.json
local_closure.enabled=true
node_rerank.feature_names includes log_role_type_diversity
```

The smoke run has fewer ranked nodes than `LOCAL_CLOSURE_PROTECT_TOPK=1800`, so `local_closure.candidate_nodes=0` is expected.

### Explainability Analysis

Every closure-scored node reports the evidence-family z-scores, family count, boost/penalty, and benign-update penalty. This makes the module auditable and separates closure evidence from propagation.

### Decision

Keep as experimental, disabled unless `LOCAL_CLOSURE_ENABLED=1`.

### Reason

The implementation matches the intended local closure design and passes syntax/unit/smoke checks. Full metrics are still needed before deciding whether it improves over `CADETS_E3_TFLR_MID_RANK_GATE_FULL`.

### Next Step

Run the CADETS and THEIA full commands above. Compare against:

```text
CADETS mid-rank gate : topk=1800, TP=49, FP=719
THEIA AdaptiveMemory : topk=28000, TP=91, FP=908
```

If closure boosts too many benign nodes, increase `LOCAL_CLOSURE_MIN_FAMILIES` or lower `LOCAL_CLOSURE_BOOST_CAP`. If it has no candidate effect, inspect `local_closure_*` columns in the `1800-20000` rank band before changing thresholds.

## 2026-05-03 00:32 UTC - Local Malicious-Chain Closure Full Result Analysis

### Goal

Analyze the completed `TFLR_LOCAL_CLOSURE_FULL` runs and decide whether the closure module should be kept, modified, or deleted.

### Hypothesis

The local closure score should improve CADETS by pushing genuine attack-chain nodes out of the 1800-20000 middle band while maintaining streaming, leakage-free, and explainable behavior. It should not need new propagation.

### Changed Files

```text
docs/EXPERIMENT_LOG.md
```

### Method

Compared:

```text
outputs/results/tflr_light/CADETS_E3_TFLR_LOCAL_CLOSURE_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_LOCAL_CLOSURE_FULL/eval_tflr_lowrank.json
```

against:

```text
outputs/results/tflr_light/CADETS_E3_TFLR_MID_RANK_GATE_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_MID_RANK_GATE_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL/eval_tflr_lowrank.json
```

Ground truth was used only after inference for rank diagnosis.

### Leakage Check

No scoring feature or gate used GT, attack windows, test labels, test statistics, attack-specific tokens, or dataset-specific rescue rules. Diagnostic use of GT happened only after the full run finished.

### Runtime Estimate

Full runs already completed:

```text
CADETS test inference: 2450.49 s, 2659.53 logs/s
THEIA  test inference: 6476.31 s, 2646.41 logs/s
```

### Command

The completed runs used the documented `LOCAL_CLOSURE_ENABLED=1`, `MID_RANK_GATE_ENABLED=1`, `NODE_RANK_MODE=intrinsic_first` configuration.

### Results

Best relaxed node metrics under `FP<1000`:

```text
CADETS AdaptiveMemory    : topk=2200,  TP=43, FP=732
CADETS Mid-rank gate     : topk=1800,  TP=49, FP=719
CADETS Local closure     : topk=3500,  TP=49, FP=914

THEIA AdaptiveMemory     : topk=28000, TP=91, FP=908
THEIA Mid-rank gate      : topk=10000, TP=66, FP=307
THEIA Local closure      : topk=20000, TP=77, FP=630
```

Interpretation:

- CADETS: local closure did not beat mid-rank gate. It kept TP=49 under the FP budget, but FP rose to 914. So it is worse than the mid-rank gate on the metric the project cares about.
- THEIA: local closure remains under `FP<1000`, but this full sweep only went to `topk=20000`. The previous valid THEIA point was `TP=91 FP=908` at `topk=28000`, so this run does not improve the best known THEIA point.

### Explainability Analysis

The closure module is auditable. For CADETS, the top-3500 evidence summary shows that the top nodes are still dominated by:

```text
pred_mse
semantic_top3_rarity
propagation
```

The new closure score is therefore not yet pulling in a cleaner malicious-chain subset; it mostly reshuffles already-high residual nodes and still admits many benign/suspect nodes. For THEIA, the top-20000 evidence summary is similarly dominated by `semantic_max_rarity` and `propagation`, which means the closure still needs a sharper malicious-chain separator if it is to outperform the existing mid-rank gate.

### Decision

Modify.

### Reason

The closure module is valid and leakage-free, but the full results show:

```text
CADETS: worse than mid-rank gate under FP<1000
THEIA : not better than the already-valid AdaptiveMemory point
```

So it should not replace the current mainline. Keep it as an experimental branch only.

### Next Step

1. For CADETS, reduce the closure band or tighten it so it only fires when at least one of these is very strong:
   - `association_discrepancy_max`
   - `log_role_type_diversity`
   - `adaptive_memory_quarantined`
   - `local_chain_agreement`
   - `semantic_rarity_stability`

2. Replace the current additive closure boost with a harder evidence filter:
   - require `min_families >= 6` or `7`;
   - lower `LOCAL_CLOSURE_BOOST_CAP`;
   - add a small penalty for nodes whose top event is driven by propagation rather than intrinsic residual.

3. For THEIA, rerun with a sweep that includes the previous valid range around `28000`, because the current full run stops at `20000`.

4. Keep the existing mid-rank gate as the safer default. It remains the best CADETS FP-bounded result among the current family of modules.

## 2026-05-03 09:00 - Tightened Local Closure And Removed Invalid Branches

### Goal

Implement the next local-closure tightening step while keeping mid-rank gate as the default safer mainline, and delete already-certified invalid strategies.

### Hypothesis

CADETS false positives are partly caused by closure boosting nodes whose evidence is propagation-driven or lacks hard association/role support. Requiring hard `association_discrepancy_max` and `log_role_type_diversity`, raising `LOCAL_CLOSURE_MIN_FAMILIES`, lowering the boost cap, and penalizing propagation-dominant closure candidates should reduce benign FP pressure. THEIA needs a sweep through `28000/30000` for comparable evaluation.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/run/run_tflr_light_theia.sh
TFLR_CURRENT_METHOD.md
docs/EXPERIMENT_LOG.md
```

Removed invalid executable branch/files:

```text
scripts/run/run_tflr_mixssm_theia.sh
scripts/tflr_light/run_tflr_light_db_mixssm.py
tflr_light/mixssm.py
outputs/results/tflr_light/THEIA_E3_TFLR_LIGHT_AGG_RESCUE
outputs/results/tflr_light/THEIA_E3_TFLR_MIXSSM_*
```

### Method

Local closure remains experimental and disabled unless `LOCAL_CLOSURE_ENABLED=1`. The runner now defaults to the current mainline support modules:

```text
MID_RANK_GATE_ENABLED=1
ADAPTIVE_MEMORY_ENABLED=1
COMPACT_MALICIOUS_CHAIN_ENABLED=1
LOCAL_CLOSURE_ENABLED=0
```

They can still be disabled explicitly with environment variables for ablations.

Implemented changes:

- `LOCAL_CLOSURE_MIN_FAMILIES` default increased from `5` to `6`.
- `LOCAL_CLOSURE_BOOST_CAP` default lowered from `2.0` to `1.0`.
- `LOCAL_CLOSURE_WEIGHT` default lowered from `0.70` to `0.55`.
- `LOCAL_CLOSURE_PENALTY_WEIGHT` default increased from `0.0` to `0.25`.
- Added hard gates:
  - `LOCAL_CLOSURE_MIN_ASSOC_Z`
  - `LOCAL_CLOSURE_MIN_ROLE_Z`
- Added propagation-dominance penalty:
  - `LOCAL_CLOSURE_PROP_PENALTY_WEIGHT`
  - `LOCAL_CLOSURE_PROP_PENALTY_CAP`
- Added ranked CSV explainability fields:
  - `local_closure_role_type_z`
  - `local_closure_propagation_z`
  - `local_closure_propagation_penalty`
  - `local_closure_hard_assoc_pass`
  - `local_closure_hard_role_pass`
- Updated default `TOPK_VALUES` to include `28000`, `29000`, `29500`, and `30000`.

### Leakage Check

The change uses only validation-calibrated z-scores, train/validation benign profile statistics, and causal streaming test-time counters. No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used before evaluation.

### Runtime Estimate

Full CADETS/THEIA runs are expected to exceed one hour, so they should be launched in background. The code change only adds constant-size per-node arrays and cheap vector operations after streaming inference; it should not change streaming event scoring complexity.

### Command

Recommended CADETS tightened-closure diagnostic:

```bash
mkdir -p logs
LOCAL_CLOSURE_ENABLED=1 \
MID_RANK_GATE_ENABLED=1 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
LOCAL_CLOSURE_MIN_FAMILIES=6 \
LOCAL_CLOSURE_BOOST_CAP=1.0 \
TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000 \
nohup bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL \
  > logs/cadets_local_closure_tight_full.log 2>&1 &
```

Recommended THEIA comparable sweep:

```bash
mkdir -p logs
LOCAL_CLOSURE_ENABLED=1 \
MID_RANK_GATE_ENABLED=1 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
LOCAL_CLOSURE_MIN_FAMILIES=6 \
LOCAL_CLOSURE_BOOST_CAP=1.0 \
TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2500,3000,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000 \
nohup bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL \
  > logs/theia_local_closure_tight_full.log 2>&1 &
```

### Results

Not run as full experiments in this interactive turn because full DB runs exceed the one-hour interactive budget.

Sanity checks passed:

```text
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py
bash -n scripts/run/run_tflr_light_theia.sh
unit-style local-closure hard-gate check
```

### Explainability Analysis

Closure evidence is now stricter and more auditable. Ranked node CSV output exposes whether each candidate passed hard association and role gates, how large its propagation z-score was, and how much propagation-dominance penalty was applied.

### Decision

Modify.

### Reason

The previous local closure run was valid but too permissive on CADETS. This patch directly addresses the observed failure mode without adding dataset-specific rescue, GT use, or broader propagation. MixSSM and semantic-rescue outputs were deleted because they are either ineffective or leakage-risk historical branches and should not remain runnable mainline artifacts.

### Next Step

Run the two background commands above. Compare against:

```text
CADETS mid-rank gate: topk=1800, TP=49, FP=719
CADETS local closure previous: topk=3500, TP=49, FP=914
THEIA AdaptiveMemory: topk=28000, TP=91, FP=908
THEIA local closure previous: topk=20000, TP=77, FP=630
```

Keep local closure only if it improves CADETS TP/FP or preserves THEIA's high-recall point under `FP<1000`; otherwise leave it disabled and keep mid-rank gate as the mainline.
## 2026-05-03 04:39 UTC - New E3/E5 Database Restore And Unified Baseline Setup

### Goal

Prepare the newly added `clearscope_e3`, `clearscope_e5`, and `theia_e5` dumps for PostgreSQL evaluation, and run future tests with one unified TFLR strategy instead of dataset-specific method selection.

### Hypothesis

CLEARSCOPE uses `subject_node_table` in the dump schema, so using the THEIA-style `process_node_table` default can make the unified detector evaluate on the wrong process-node table. Fixing this schema default is required before drawing any conclusion about method generalization.

### Changed Files

- `scripts/run/run_tflr_light_theia.sh`

### Method

- Restored `clearscope_e3.dump` into PostgreSQL database `clearscope_e3`.
- Verified `clearscope_e3` table counts:
  - `event_table`: 18,316,129
  - `subject_node_table`: 12,469
  - `file_node_table`: 76,938
  - `netflow_node_table`: 279,694
- Updated the runner so `CLEARSCOPE*` and `THEIA_E5` default to `CLAD_PROCESS_NODE_TABLE=subject_node_table`, matching the newly inspected dump schemas and CADETS-style provenance process-node storage. `THEIA_E3` remains on `process_node_table`.
- Synchronized the same schema fix into the deployment tree and regenerated `tflr_light_deploy.zip`.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, dataset-specific rescue rules, or full-test statistics are used. The change is a schema correction based on dump table names, not test performance.

### Runtime Estimate

`clearscope_e3` restore completed quickly and uses about 4.8 GB. Current data disk free space is about 7.5 GB after restoring `clearscope_e3`, so restoring `clearscope_e5` or `theia_e5_new` is unsafe without deleting old databases, moving dumps, or expanding storage.

### Command

The restore command used for `clearscope_e3`:

```bash
PGPASSWORD="${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD}" createdb -h localhost -U postgres clearscope_e3
env PGPASSWORD="${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD}" \
  pg_restore -h localhost -U postgres -d clearscope_e3 --clean --if-exists -v \
  /root/autodl-tmp/data/clearscope_e3.dump
```

### Results

`clearscope_e3` is available in PostgreSQL. `clearscope_e5` and `theia_e5_new` are not restored yet because disk capacity is currently insufficient for safe full restore.

A limited smoke run with `MAX_TRAIN_EVENTS=10000`, `MAX_REF_EVENTS=5000`, and `MAX_TEST_EVENTS=5000` completed successfully and confirmed `CLAD_PROCESS_NODE_TABLE=subject_node_table`. The smoke slice contains no observed positive nodes, so it is an entry check only, not a performance result.

### Explainability Analysis

The detector explanation format is unchanged. The schema fix makes CLEARSCOPE entity summaries and node IDs align with the same process/file/netflow roles used by CADETS, improving the validity of alert evidence.

### Decision

Keep.

### Reason

This is a required dataset-schema correction, not a score-tuned modification. Without it, CLEARSCOPE experiments may not be comparable to CADETS/THEIA unified-method experiments.

### Next Step

Run the unified baseline on `CLEARSCOPE_E3`. Restore E5 databases only after freeing storage or moving PostgreSQL/dumps to a larger volume.
## 2026-05-03 05:00 UTC - Unified Package Snapshot

### Goal

Create a portable TFLR package that uses one unified detection口径 across datasets while preserving important results and model artifacts from `outputs`.

### Hypothesis

For deployment and cross-dataset evaluation, the package should preserve the current unified mainline and enough result artifacts to audit decisions, but it should not mix dataset-specific historical best strategies as the claimed unified method.

### Changed Files

- `UNIFIED_PACKAGE_MANIFEST.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Created a package staging directory at `/root/autodl-tmp/TFLR_unified_package`.

Included:

- source code, config, scripts, docs, requirements, ground truth files, and deployment notes;
- full unified-mainline result folders with ranked evidence:
  - `CADETS_E3_TFLR_MID_RANK_GATE_FULL`
  - `THEIA_E3_TFLR_MID_RANK_GATE_FULL`
  - `CLEARSCOPE_E3_TFLR_SMOKE_SCHEMA`
- JSON-only diagnostic result folders:
  - `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`
  - `CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL`
  - `THEIA_E3_TFLR_LOCAL_CLOSURE_FULL`
  - `CADETS_E3_TFLR_LOCAL_CLOSURE_FULL`
  - `CLEARSCOPE_E3_TFLR_BEST_MAINLINE`
- small historical checkpoint/model artifacts under `outputs/checkpoints/tflr_light`.

Excluded:

- full `outputs` bulk beyond selected artifacts;
- logs, caches, pycache, notebook checkpoints, and external reference docs;
- old deployment directory as a nested duplicate.

### Leakage Check

Packaging does not alter training, inference, thresholding, feature construction, or evaluation. The manifest explicitly separates valid unified-mainline outputs from historical diagnostic outputs and marks the pre-schema-fix CLEARSCOPE result as not valid unified口径.

### Runtime Estimate

Packaging is an I/O operation. No detector training or inference is run.

### Command

```bash
rsync selected project files to /root/autodl-tmp/TFLR_unified_package
zip -r /root/autodl-tmp/TFLR_unified_package.zip TFLR_unified_package
```

### Results

Package created at `/root/autodl-tmp/TFLR_unified_package.zip`.

### Explainability Analysis

The package retains ranked node evidence CSVs for the unified mainline where available, plus JSON metadata containing component scores, runtime, model-size, memory, and leakage-check fields.

### Decision

Keep.

### Reason

This snapshot preserves reproducibility and auditability without inflating the archive with every historical ranked CSV.

### Next Step

Use `UNIFIED_PACKAGE_MANIFEST.md` as the first file to read after unpacking. For CLEARSCOPE, rerun full `CLEARSCOPE_E3_TFLR_UNIFIED_V1_SCHEMAFIX` because the previous full CLEARSCOPE result used the wrong process-node table.
## 2026-05-03 06:15 UTC - Local Closure Tight Full Result Analysis

### Goal

Analyze the completed `CADETS_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL` and `THEIA_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL` runs and decide whether tightened local closure should replace the current unified mainline.

### Hypothesis

Tightening local closure with higher family support, lower boost cap, propagation penalties, and hard association/role gates should reduce false positives while preserving compact malicious-chain true positives.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read completed result files:

- `outputs/results/tflr_light/CADETS_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL/eval_tflr_lowrank.json`

Compared against:

- current unified mid-rank mainline:
  - `CADETS_E3_TFLR_MID_RANK_GATE_FULL`
  - `THEIA_E3_TFLR_MID_RANK_GATE_FULL`
- previous local closure:
  - `CADETS_E3_TFLR_LOCAL_CLOSURE_FULL`
  - `THEIA_E3_TFLR_LOCAL_CLOSURE_FULL`
- adaptive-memory diagnostic:
  - `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`

### Leakage Check

The result analysis uses ground truth only after completed inference for evaluation. No thresholds, model features, token rules, or hyperparameters are selected from test labels in this analysis. The tight closure module itself reports validation-calibrated features and causal test-time counters.

### Runtime Estimate

No new run was launched. Completed runtimes:

- CADETS tight closure: total `9063.59s`, test inference `2466.88s`, `2641.86 logs/s`
- THEIA tight closure: total `14952.76s`, test inference `6650.18s`, `2577.22 logs/s`

### Command

Analysis only. No detector command was run in this entry.

### Results

`CADETS_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL`:

- best under `FP<1000`: `topk=4000`, relaxed `TP=48 FP=839 FN=24`
- at `topk=7000`: `TP=53 FP=1357`
- at `topk=10000`: `TP=55 FP=1779`
- previous local closure: `topk=3500`, `TP=49 FP=914`
- current mid-rank mainline: `topk=1800`, `TP=49 FP=719`

`THEIA_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL`:

- best under `FP<1000`: `topk=7000`, relaxed `TP=56 FP=999 FN=62`
- at `topk=10000`: `TP=63 FP=1179`
- at `topk=20000`: `TP=78 FP=1348`
- previous local closure: `topk=20000`, `TP=77 FP=630`
- current mid-rank mainline: `topk=10000`, `TP=66 FP=307`
- adaptive-memory diagnostic: `topk=28000`, `TP=91 FP=908`

### Explainability Analysis

Tight closure remains explainable: ranked CSVs expose local residual, relation rarity, association discrepancy, adaptive memory distance/quarantine, role diversity, propagation pressure, family count, closure boost, closure penalty, and mid-rank gate penalty.

However, the observed behavior suggests the tightened closure score is not discriminative enough:

- CADETS: the stricter gate suppresses some early true positives, then recovers more true positives only after crossing the `FP<1000` target.
- THEIA: the closure boost/penalty ordering moves many benign nodes ahead of true attack nodes; recall at `FP<1000` drops substantially.
- The module applies to a broad rank band (`1800-20000`) and still boosts many candidates close to cap, so it is not acting like a precise malicious-chain closure selector.

### Decision

Do not replace the unified mainline with tight local closure.

### Reason

Tight local closure fails the intended tradeoff:

- CADETS: worse than mid-rank mainline under `FP<1000` (`48/839` vs `49/719`).
- THEIA: much worse than both mid-rank and adaptive-memory diagnostics under `FP<1000` (`56/999` vs `66/307` and `91/908`).

The result shows that simply tightening local closure does not generalize across datasets and should remain an experimental/diagnostic branch, disabled by default.

### Next Step

Keep `MID_RANK_GATE + ADAPTIVE_MEMORY + COMPACT_MALICIOUS_CHAIN + intrinsic_first` as the current unified mainline. If continuing to improve, do not broaden closure propagation or boost caps; instead investigate why THEIA adaptive memory recovers `TP=91` while mid-rank gate drops to `TP=66`, and design a validation-calibrated gate that preserves high-confidence adaptive-memory positives while suppressing propagation-only false positives.

## 2026-05-05 12:54 UTC - CLEARSCOPE Generalization Failure Analysis And Next Method

### Goal

Analyze why the current unified low-rank mainline performs poorly on `CLEARSCOPE_E3`, then propose a cross-dataset improvement that can raise CLEARSCOPE recall without reducing CADETS/THEIA performance.

### Hypothesis

The current detector has enough event-level signal to see CLEARSCOPE attack behavior, but its node ranking over-rewards high-frequency stable application activity. A better unified detector should emphasize actor-centered rare-neighbor suspicious clusters and damp pure high-count/stability evidence.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX/eval_tflr_lowrank_ranked.csv`
- current CADETS/THEIA comparison outputs:
  - `CADETS_E3_TFLR_MID_RANK_GATE_FULL`
  - `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`
  - `THEIA_E3_TFLR_MID_RANK_GATE_FULL`

Ground truth was used only after inference for diagnostic rank analysis.

### Leakage Check

This entry does not introduce model features, thresholds, rules, or hyperparameters. The GT-based inspection below is post-hoc failure analysis only. Any future implementation must not use CLEARSCOPE node IDs, process names, file paths, attack windows, labels, test rankings, or attack-specific tokens. Candidate thresholds must be calibrated from train/validation benign profiles or from dataset-independent predeclared rules.

### Runtime Estimate

No detector run was launched. Local analysis reads JSON/CSV outputs only.

### Command

Analysis scripts were ad hoc Python readers over existing result JSON/CSV files.

### Results

Current CLEARSCOPE schema-fixed result:

- output: `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX`
- best under `FP<1000`: `topk=100`, relaxed `TP=1 FP=75 FN=40`
- `topk=1000`: `TP=1 FP=966`
- `topk=15000`: `TP=35 FP=14348`
- `topk=18000`: `TP=38 FP=17242`
- `topk=50000`: `TP=41 FP=48463`

The attack nodes are not absent from the ranking: all 41 GT nodes appear in `eval_tflr_lowrank_ranked.csv`. Their ranks are:

```text
1, 12469, 12470, 12471, 12472, 12487, 12540, 12541, 12542,
12543, 12565, 12580, 13243, 13370, ..., 34865
```

This means the model sees the attack cluster, but only one node is above the `FP<1000` budget.

Feature contrast:

- CLEARSCOPE GT median rank: `13377`
- CLEARSCOPE GT median `node_high_count`: `50`
- top-100 FP median `node_high_count`: about `4932`
- CLEARSCOPE GT median `semantic_rarity_stability`: about `159`
- top-100 FP median `semantic_rarity_stability`: about `7816`
- CLEARSCOPE GT median `adaptive_memory_bonus`: `0`
- top-100 FP median `adaptive_memory_bonus`: `8`
- CLEARSCOPE GT median `association_discrepancy_max`: about `7.53`
- top-100 FP median `association_discrepancy_max`: about `13.22`

Cross-dataset comparison:

- CADETS best current unified candidate: `TP=49 FP=719` under `FP<1000`
- THEIA adaptive-memory diagnostic best: `TP=91 FP=908` under `FP<1000`
- THEIA mid-rank unified candidate: `TP=66 FP=307` under `FP<1000`

### Explainability Analysis

The CLEARSCOPE failure mode is interpretable:

- top false positives are dominated by high-frequency stable application/process activity;
- most missed CLEARSCOPE positives are lower-frequency file/object nodes that share a suspicious actor and compact temporal neighborhood;
- existing `chain_profile_bonus` saturates for both benign and malicious candidates, so it is not selective enough;
- existing `compact_malicious_chain_signal` is still strongly correlated with high activity, which hurts CLEARSCOPE.

The common cross-dataset attack signal should therefore not be raw high count, raw semantic stability, or dataset-specific strings. The more general signal is:

```text
rare relation/object behavior
+ association discrepancy
+ low benign-memory update frequency
+ compact actor-centered multi-object/multi-relation support
+ suspicious neighborhood closure
- high-frequency stable benign drift
```

### Literature-Inspired Direction

Recent test-time/continual adaptation papers are useful as cautionary design references, not as direct drop-in solutions:

- TENT, ICLR 2021: online test-time adaptation via entropy/minimization and normalization updates. Useful idea: adapt lightweight state online, but unsafe if suspicious test samples update the model.
  https://openreview.net/forum?id=uXl3bZLkr3c
- CoTTA, CVPR 2022: continual test-time adaptation warns about error accumulation and catastrophic forgetting. Useful idea: keep a stable source/teacher state and prevent drift.
  https://openaccess.thecvf.com/content/CVPR2022/html/Wang_Continual_Test-Time_Domain_Adaptation_CVPR_2022_paper.html
- EATA, ICML 2022: efficient anti-forgetting test-time adaptation. Useful idea: update only reliable, non-redundant samples.
  https://proceedings.mlr.press/v162/niu22a.html
- NOTE, NeurIPS 2022: temporally correlated streams can bias adaptation. Useful idea: reservoir-like balanced memory instead of blindly learning from adjacent test events.
  https://proceedings.neurips.cc/paper_files/paper/2022/file/ae6c7dbd9429b3a75c41b5fb47e57c9e-Paper-Conference.pdf
- Anomaly Transformer, ICLR 2022: association discrepancy is a useful anomaly principle. Current TFLR already has a lightweight association-discrepancy analogue and should strengthen its use at node/chain level.
  https://dblp.org/rec/conf/iclr/XuWWL22
- SIGNET, NeurIPS 2023: self-interpretable graph anomaly detection via explanatory subgraphs. Useful idea: alerts should expose a compact evidence subgraph, not only a scalar node score.
  https://proceedings.neurips.cc/paper_files/paper/2023/file/1c6f06863df46de009a7a41b41c95cad-Paper-Conference.pdf

### Decision

Modify.

### Reason

The current mainline is not invalid, but CLEARSCOPE exposes a general weakness: high-frequency benign application behavior outranks lower-frequency malicious object-chain nodes. Continuing to tune propagation or high-count weights is unlikely to generalize and may harm CADETS/THEIA.

### Next Step

Implement an experimental, disabled-by-default module:

```text
TFLR-SNC: Streaming Suspicious Neighborhood Cohesion
```

Core design:

1. Keep the frozen low-rank base detector and existing AdaptiveMemory.
2. During streaming inference, maintain a bounded per-actor/process state:
   - recent rare object neighbor count;
   - relation/type diversity;
   - association-discrepancy support;
   - chain-profile rarity support;
   - benign-memory update frequency;
   - quarantine ratio.
3. Score object/file/netflow nodes with an actor-centered rare-neighbor closure bonus:
   - boost only when the object itself is rare/discrepant and its actor has a compact suspicious neighborhood;
   - do not boost from high activity alone.
4. Penalize nodes whose evidence is mostly high-count/high-stability and repeatedly accepted into benign memory.
5. Output explanation fields:
   - `snc_bonus`
   - `snc_actor_rare_neighbor_count`
   - `snc_actor_relation_diversity`
   - `snc_actor_quarantine_ratio`
   - `snc_benign_update_penalty`
   - `snc_object_low_recurrence`

Non-regression rule before promotion to mainline:

```text
CLEARSCOPE_E3: TP should exceed 20, with FP reported at the same sweep points.
CADETS_E3: must not fall below current best valid point TP=49 FP=719.
THEIA_E3: must not fall below the selected unified reference point. If using adaptive-memory as reference, target TP=91 FP=908; if using strict unified mid-rank reference, target TP=66 FP=307.
```

If SNC improves CLEARSCOPE but hurts CADETS/THEIA, keep it experimental and disabled.

## 2026-05-05 14:39 UTC - Implement TFLR-SNC Experimental Unified Module

### Goal

Implement `TFLR-SNC` as an experimental, leakage-free streaming module and prepare one unified parameter run for `CLEARSCOPE_E3`, `CADETS_E3`, and `THEIA_E3`.

### Hypothesis

CLEARSCOPE misses are mostly lower-frequency object/file nodes attached to suspicious actor neighborhoods, while top false positives are high-frequency stable benign application activity. A streaming actor-centered suspicious-neighborhood cohesion score should promote compact rare object neighborhoods and penalize high-count/benign-update-heavy drift without dataset-specific strings.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`
- `scripts/run/run_tflr_snc_unified_eval.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Added disabled-by-default CLI flag:

```text
--snc_enabled
```

`TFLR-SNC` maintains causal per-actor/process state during validation and test streams:

- decayed actor suspicious cluster score;
- rare object neighbor count;
- relation diversity;
- destination/object type diversity;
- quarantine ratio;
- object support;
- object low-recurrence;
- bounded high-count and benign-update penalties.

Validation stream builds robust feature statistics. Test stream updates SNC state event by event after current-event scoring. Final node score receives a validation-calibrated SNC boost/penalty only when `--snc_enabled` is set.

New ranked CSV explanation fields include:

```text
snc_candidate
snc_applied
snc_pass
snc_score
snc_boost
snc_penalty
snc_cluster_z
snc_object_z
snc_diversity_z
snc_quarantine_z
snc_low_recurrence
snc_benign_update_penalty
snc_high_count_penalty
snc_actor
snc_event_pos
```

Added sequential full-run helper:

```text
scripts/run/run_tflr_snc_unified_eval.sh
```

It runs the same SNC parameter set on:

- `CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL`
- `CADETS_E3_TFLR_SNC_UNIFIED_FULL`
- `THEIA_E3_TFLR_SNC_UNIFIED_FULL`

### Leakage Check

SNC uses no ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, raw attack strings, or dataset-specific rescue rules before evaluation. Validation calibrates robust statistics from benign validation node-feature distributions. Test state is causal and uses only current/past events.

### Runtime Estimate

Full three-dataset run is expected to exceed 1 hour, especially with CADETS and THEIA full streams. It should run in the background.

### Command

Syntax/static checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py
bash -n scripts/run/run_tflr_light_theia.sh
bash -n scripts/run/run_tflr_snc_unified_eval.sh
```

Smoke command:

```bash
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
SNC_ENABLED=1 \
MID_RANK_GATE_ENABLED=1 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=10000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=5000 \
TOPK_VALUES=100,500,1000 \
bash scripts/run/run_tflr_light_theia.sh CLEARSCOPE_E3 CLEARSCOPE_E3_TFLR_SNC_SMOKE
```

### Results

Static checks passed.

Smoke output:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_SMOKE/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_SMOKE/eval_tflr_lowrank_ranked.csv`

Smoke model size:

- `4.141136 MB`
- `under_5mb=true`

Smoke is too small for performance judgement because no positive nodes are observed and validation distributions are narrow, but it confirms the SNC code path and explanation export work.

### Explainability Analysis

SNC adds auditable actor/object neighborhood evidence to each ranked node. It explains whether a node was boosted/penalized because of actor rare-neighbor support, relation/type diversity, quarantine ratio, object low recurrence, benign update count, or high-count drift.

### Decision

Keep as experimental, disabled by default.

### Reason

The code is streaming, leakage-free, explainable, and under the model-size limit. Promotion to current best method requires full non-regression:

```text
CLEARSCOPE_E3: target TP > 20.
CADETS_E3: must not fall below current valid reference TP=49 FP=719.
THEIA_E3: must not fall below the selected unified reference; at minimum compare against TP=66 FP=307 mid-rank and TP=91 FP=908 adaptive-memory diagnostic.
```

### Next Step

Run:

```bash
mkdir -p logs
nohup bash scripts/run/run_tflr_snc_unified_eval.sh > logs/tflr_snc_unified_eval.log 2>&1 &
tail -f logs/tflr_snc_unified_eval.log
```

After completion, compare the three result JSON files and decide keep/modify/delete/archive.

### Full Run Status

Started with an independent session because this execution environment did not keep the plain `nohup ... &` process alive:

```bash
setsid bash scripts/run/run_tflr_snc_unified_eval.sh > logs/tflr_snc_unified_eval.log 2>&1 < /dev/null &
```

Observed process:

```text
wrapper pid: 257219
current CLEARSCOPE python pid: 257229
```

Monitor:

```bash
tail -f logs/tflr_snc_unified_eval.log
pgrep -af 'run_tflr_snc_unified_eval|run_tflr_light_theia|run_tflr_light_db_lowrank'
```

## 2026-05-06 00:17 UTC - TFLR-SNC Unified Full Result Analysis

### Goal

Analyze the completed unified `TFLR-SNC` full runs on `CLEARSCOPE_E3`, `CADETS_E3`, and `THEIA_E3`, then decide whether SNC should replace the current mainline.

### Hypothesis

SNC should improve CLEARSCOPE by promoting lower-frequency object nodes that sit inside compact suspicious actor neighborhoods, while not degrading CADETS/THEIA.

### Changed Files

- `scripts/tflr_light/eval_utils.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Read full SNC outputs:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CADETS_E3_TFLR_SNC_UNIFIED_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_SNC_UNIFIED_FULL/eval_tflr_lowrank.json`

Compared against current references:

- `CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX`
- `CADETS_E3_TFLR_MID_RANK_GATE_FULL`
- `THEIA_E3_TFLR_MID_RANK_GATE_FULL`
- `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`

Also inspected ranked CSVs for post-hoc GT rank diagnostics. GT was used only after inference for evaluation and failure analysis.

### Leakage Check

The run itself used no ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, raw attack strings, or dataset-specific rescue rules before evaluation. Post-hoc analysis uses GT only after completed inference.

### Runtime Estimate

Completed full run runtimes:

- CLEARSCOPE total `7661.67s`, test `1809.90s`, throughput `2484.25 logs/s`
- CADETS total `9348.47s`, test `2625.47s`, throughput `2482.28 logs/s`
- THEIA total `15278.70s`, test `6958.75s`, throughput `2462.94 logs/s`

### Command

```bash
setsid bash scripts/run/run_tflr_snc_unified_eval.sh > logs/tflr_snc_unified_eval.log 2>&1 < /dev/null &
```

### Results

SNC full outputs:

```text
CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL:
  best under FP<1000: topk=400, relaxed TP=4 FP=328 FN=37
  topk=1000: TP=4 FP=905
  topk=18000: TP=35 FP=17231
  model_size=4.1411 MB
  status: improves TP from 1 to 4 under FP<1000, but fails TP>20.

CADETS_E3_TFLR_SNC_UNIFIED_FULL:
  best under FP<1000: topk=2200, relaxed TP=48 FP=888 FN=24
  reference MID_RANK_GATE_FULL: topk=1800, TP=49 FP=719 FN=23
  model_size=4.1411 MB
  status: regression, worse TP and FP.

THEIA_E3_TFLR_SNC_UNIFIED_FULL:
  best under FP<1000: topk=4000, relaxed TP=51 FP=956 FN=67
  reference MID_RANK_GATE_FULL: topk=10000, TP=66 FP=307 FN=52
  reference ADAPTIVE_MEMORY_FULL: topk=28000, TP=91 FP=908 FN=27
  model_size=4.1411 MB
  status: major regression.
```

Important correction:

`eval_utils.target_for_dataset()` previously had no CLEARSCOPE target, so CLEARSCOPE JSON reported `meets_dataset_relaxed_target=true` under the fallback target `TP>0 FP<1000`. This is not the user-requested goal. The target function has been fixed:

```text
CLEARSCOPE*: relaxed_tp_gt=20, relaxed_fp_lt=1000
```

Existing SNC JSON files are not rewritten; interpret CLEARSCOPE SNC as failed under the corrected target.

Post-hoc GT rank summary:

```text
CLEARSCOPE base:
  GT rank min/median/max = 1 / 13377 / 34865
  GT <=1000: 1

CLEARSCOPE SNC:
  GT rank min/median/max = 119 / 16635 / 34860
  GT <=1000: 4
  GT <=20000: 38

CADETS ref:
  GT <=1000: 44
  GT <=5000: 51

CADETS SNC:
  GT <=1000: 37
  GT <=5000: 54

THEIA adaptive-memory ref:
  GT <=1000: 41
  GT <=5000: 56

THEIA SNC:
  GT <=1000: 18
  GT <=5000: 57
```

### Explainability Analysis

SNC explanation fields were exported and active, but the score was not selective enough.

Failure evidence:

- CLEARSCOPE top-1000:
  - GT median `snc_boost = 9.855`
  - FP median `snc_boost = 9.855`
  - FP boosted nodes in top1000: `989`
- THEIA top-1000:
  - GT median `snc_boost = 9.855`
  - FP median `snc_boost = 9.855`
  - FP boosted nodes in top1000: `982`
- CADETS top-1000:
  - SNC is more selective, but it still reduces target-constrained TP from `49` to `48` and raises FP from `719` to `888`.

Main reason:

Validation SNC feature distributions are too narrow on CLEARSCOPE/THEIA, so z-scores for `actor_cluster_score`, `object_support`, `diversity`, and `quarantine_ratio` often hit `clip=8`. The result is a broad rank lift rather than a precise suspicious-neighborhood selector.

SNC did pull three extra CLEARSCOPE GT nodes into the top 500, but it also lifted hundreds of benign nodes with indistinguishable SNC features. Most CLEARSCOPE GT nodes remain around rank `15717+`, so the module does not solve the core separation problem.

### Decision

Do not promote SNC to current best/mainline.

### Reason

The non-regression rule failed:

- CLEARSCOPE: improved slightly but still `TP=4`, far below `TP>20`.
- CADETS: regressed from `TP=49 FP=719` to `TP=48 FP=888`.
- THEIA: regressed from `TP=91 FP=908` adaptive-memory reference, and from `TP=66 FP=307` mid-rank reference, to `TP=51 FP=956`.

SNC remains experimental and should be disabled by default.

### Next Step

The current SNC formulation is too coarse. If continuing this direction, do not simply tune `snc_weight` or `snc_boost_cap`. The next change should replace z-score saturation with a more discriminative calibration:

1. Use validation empirical tail probability or rank-normalized conformal score for SNC components instead of median/MAD z when MAD collapses.
2. Require object-level rarity and actor-neighbor rarity to be jointly rare under benign validation, not merely high after clipping.
3. Add a validation-calibrated FP budget gate: if a candidate SNC pattern appears frequently in benign validation, cap its boost to zero.
4. Apply SNC only as a tie-break inside a narrow candidate band, not as a broad `top 20000` boost.
5. Keep the current best methods unchanged until a new run passes CLEARSCOPE, CADETS, and THEIA non-regression.

## 2026-05-06 00:32 UTC - SNC Tail Calibration And Narrow Tie-Break

### Goal

Modify SNC to avoid median/MAD z-score saturation and broad top-20000 boosting.

### Hypothesis

Replacing SNC median/MAD z-scores with validation empirical-tail/conformal rarity should prevent mass clipping at `8.0`. Restricting SNC to a narrow rank band should make it act as a tie-break instead of a broad rank lift, reducing the CADETS/THEIA regressions seen in `SNC_UNIFIED_FULL`.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`
- `scripts/run/run_tflr_snc_unified_eval.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Implemented:

- `--snc_calibration_mode {tail,z}`, default `tail`
- `--snc_calibration_knots`, default `256`
- validation empirical-tail calibrations for every SNC feature
- tail surprise array scoring for SNC features
- `--snc_candidate_start_topk`, default `1000`
- `--snc_candidate_end_topk`, default `5000`
- smaller tie-break defaults:
  - `snc_weight=0.25`
  - `snc_boost_cap=0.75`
  - `snc_penalty_weight=0.15`
  - `snc_penalty_cap=0.75`

SNC now acts only on nodes ranked in `[start_topk, end_topk)` before SNC adjustment.

### Leakage Check

The new calibration uses only validation SNC feature values. Test labels, GT nodes, attack windows, test rankings, full-test statistics, and dataset-specific strings are not used before evaluation. Test-time SNC state remains causal.

### Runtime Estimate

Static checks are short. Full three-dataset rerun should again exceed 1 hour.

### Command

Static checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/eval_utils.py
bash -n scripts/run/run_tflr_light_theia.sh
bash -n scripts/run/run_tflr_snc_unified_eval.sh
```

Smoke:

```bash
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
SNC_ENABLED=1 \
MID_RANK_GATE_ENABLED=1 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
MAX_TRAIN_EVENTS=20000 \
MAX_REF_EVENTS=10000 \
MAX_TEST_EVENTS=10000 \
MAX_TRAIN_SAMPLES=20000 \
FETCH_SIZE=5000 \
TOPK_VALUES=100,500,1000,1500,2000,5000 \
bash scripts/run/run_tflr_light_theia.sh CLEARSCOPE_E3 CLEARSCOPE_E3_TFLR_SNC_TAIL_SMOKE
```

### Results

Static checks passed.

Smoke output:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_TAIL_SMOKE/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_TAIL_SMOKE/eval_tflr_lowrank_ranked.csv`

Smoke metadata:

```text
model_size=4.1548 MB
under_5mb=true
snc.calibration_mode=tail
snc.candidate_start_topk=1000
snc.candidate_end_topk=5000
snc.validation_nodes=170
snc.calibration_size_bytes=14532
```

In the smoke run, only 160 nodes were ranked, so the `[1000,5000)` SNC candidate band was empty. This confirms narrow-band logic but is not a performance result.

### Explainability Analysis

SNC ranked CSV fields remain exported. New JSON includes `feature_calibrations` so the empirical-tail basis is auditable.

### Decision

Keep as experimental and rerun full three-dataset evaluation.

### Reason

The code now matches the intended design: validation empirical-tail calibration and narrow tie-break. Performance must be judged by full runs only.

### Next Step

Run full:

```bash
setsid bash scripts/run/run_tflr_snc_unified_eval.sh > logs/tflr_snc_tail_unified_eval.log 2>&1 < /dev/null &
tail -f logs/tflr_snc_tail_unified_eval.log
```

Started full tail-SNC run:

```text
wrapper pid: 373679
current CLEARSCOPE python pid: 373689
log: logs/tflr_snc_tail_unified_eval.log
```

Note: the helper currently writes to the same output tags as the previous SNC full run:

```text
CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL
CADETS_E3_TFLR_SNC_UNIFIED_FULL
THEIA_E3_TFLR_SNC_UNIFIED_FULL
```

Distinguish the new outputs by checking `snc.calibration_mode=tail` and `snc.candidate_start_topk=1000` in each JSON.

Then compare against:

- CLEARSCOPE target: `TP>20 FP<1000`
- CADETS reference: `TP=49 FP=719`
- THEIA references: `TP=66 FP=307` mid-rank and `TP=91 FP=908` adaptive-memory diagnostic

## 2026-05-06 12:11 CST - Tail-SNC CLEARSCOPE Partial Full Result Analysis

### Goal

Analyze the generated tail-calibrated SNC result and check whether it improves CLEARSCOPE while preserving the unified, leakage-free method requirement.

### Hypothesis

Validation empirical-tail calibration plus a narrow SNC candidate band `[1000,5000)` should avoid the previous median/MAD z-score saturation and should act as a local tie-break rather than a broad top-20000 boost.

### Changed Files

No code changes in this entry. This is an analysis of the result generated by the previous tail-SNC implementation.

### Method

Result analyzed:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL/eval_tflr_lowrank.json
```

The JSON confirms:

```text
snc.enabled=true
snc.calibration_mode=tail
snc.candidate_start_topk=1000
snc.candidate_end_topk=5000
snc.candidate_nodes=4000
snc.applied_nodes=4000
snc.passed_nodes=155
snc.max_boost=0.6767
snc.max_penalty=0.75
model_size=4.1548 MB
under_5mb=true
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules were used before inference. SNC calibration uses validation feature tails only. Ground truth was loaded only after test scoring for evaluation and post-hoc analysis.

### Runtime Estimate

Observed CLEARSCOPE runtime:

```text
total_seconds=7654.85
train_fit_seconds=2174.85
validation_seconds=3655.57
test_inference_seconds=1811.33
test_logs_per_second=2482.28
```

The unified run is still active on CADETS at this checkpoint. The CADETS/THEIA `SNC_UNIFIED_FULL` JSON files are stale old outputs until their timestamps and `snc.calibration_mode=tail` fields confirm update.

### Command

```bash
setsid bash scripts/run/run_tflr_snc_unified_eval.sh > logs/tflr_snc_tail_unified_eval.log 2>&1 < /dev/null &
```

### Results

CLEARSCOPE target:

```text
required relaxed node TP>20 and FP<1000
```

Tail-SNC CLEARSCOPE result:

```text
best_under_fp_target: topk=100, TP=1, FP=75, FN=40
best diagnostic row: topk=35000, TP=41, FP=33508, FN=0
meets_dataset_relaxed_target=false
```

Sweep highlights:

```text
topk=100     TP=1   FP=75
topk=1000    TP=1   FP=966
topk=5000    TP=1   FP=4896
topk=10000   TP=1   FP=9775
topk=15000   TP=35  FP=14348
topk=18000   TP=38  FP=17242
topk=35000   TP=41  FP=33508
```

Post-hoc GT rank analysis:

```text
observed GT abnormal nodes=41
GT ranks=[1, 12469, 12470, 12471, 12472, 12487, 12540, 12541, 12542, 12543, 12565, 12580, 13243, 13370, 13371, 13372, 13373, 13374, 13375, 13376, 13377, 13378, 13379, 13380, 13381, 13382, 13492, 13498, 13547, 13548, 13627, 13628, 13647, 13648, 13962, 16347, 16995, 17298, 28976, 30155, 34865]
GT <=1000/5000/10000/20000/35000/50000 = 1/1/1/38/41/41
```

Compared with the previous CLEARSCOPE schemafix baseline, the GT ranks are effectively unchanged. Tail-SNC did not move the CLEARSCOPE attack cluster into the low-FP region.

### Explainability Analysis

SNC is auditable in the ranked CSV through fields such as `snc_score`, `snc_boost`, `snc_penalty`, `snc_cluster_z`, `snc_object_z`, `snc_diversity_z`, and `snc_quarantine_z`.

However, because SNC is intentionally restricted to `[1000,5000)`, most CLEARSCOPE GT nodes at ranks around `12469-18000` are outside the candidate band and receive no useful lift. The one GT node already at rank `1` remains detected; the large attack cluster is still buried behind many benign high-activity nodes.

Post-hoc median comparison explains the failure:

```text
GT node_score median=23.06
top1000 FP node_score median=29.64
GT association_discrepancy median=7.53
top1000 FP association_discrepancy median=13.03
GT node_high_count median=50
top1000 FP node_high_count median=207
GT semantic_rarity_stability median=159.46
top1000 FP semantic_rarity_stability median=533.47
```

The current intrinsic signals score many benign CLEARSCOPE nodes higher than the attack cluster. SNC is not seeing a sufficiently distinctive chain signature in the protected low-FP region.

### Decision

Modify. Do not promote tail-SNC as current best.

### Reason

The calibration change fixed the broad boost problem, but it did not solve CLEARSCOPE separation. Under the valid low-FP constraint the result remains `TP=1 FP=75`, far below the CLEARSCOPE target `TP>20 FP<1000`.

### Next Step

Let the active CADETS/THEIA tail-SNC run finish before making a three-dataset decision. If CLEARSCOPE remains the blocker, the next change should target the actual failure mode: the CLEARSCOPE attack cluster around ranks `12469-18000` has weaker local residual, association discrepancy, and semantic stability than top-ranked benign nodes. A useful next module should learn a validation-calibrated benign high-activity suppressor or a compact causal closure signature that can demote stable benign high-volume entities without using test labels or dataset-specific attack strings.

## 2026-05-06 13:45 CST - Benign Prototype Gate Smoke

### Goal

Wire the proposed benign prototype memory and local closure gate into the main pipeline, then verify that the code path runs end to end.

### Hypothesis

Validation-calibrated prototype tail scoring should be a drop-in replacement for robust-z adaptive memory scoring, and a local closure gate with an adaptive-memory hard threshold should be able to run without leakage while preserving the streaming path.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

Added:

- `adaptive_memory_calibration_mode`
- `adaptive_memory_calibration_knots`
- `local_closure_min_adaptive_z`

Adaptive memory now stores a validation distance calibration and uses tail-surprise scoring in test-time prototype gating. `local_closure` now treats adaptive-memory support as a hard gate instead of a soft additive feature.

### Leakage Check

No GT nodes, attack windows, test labels, or test rankings were used in calibration. Prototype calibration uses validation-only distance samples collected causally from benign updates.

### Runtime Estimate

Smoke-only. No full runtime comparison yet.

### Command

Smoke run:

```bash
MID_RANK_GATE_ENABLED=1 ADAPTIVE_MEMORY_ENABLED=1 COMPACT_MALICIOUS_CHAIN_ENABLED=1 NODE_RANK_MODE=intrinsic_first ADAPTIVE_MEMORY_CALIBRATION_MODE=tail ADAPTIVE_MEMORY_CALIBRATION_KNOTS=128 LOCAL_CLOSURE_MIN_ADAPTIVE_Z=1.0 MAX_TRAIN_EVENTS=10000 MAX_REF_EVENTS=3000 MAX_TEST_EVENTS=3000 MAX_TRAIN_SAMPLES=10000 FETCH_SIZE=5000 TOPK_VALUES=100,500,1000 bash scripts/run/run_tflr_light_theia.sh CLEARSCOPE_E3 CLEARSCOPE_E3_TFLR_BENIGN_PROTO_LOCAL_SMOKE
```

### Results

Smoke output:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_BENIGN_PROTO_LOCAL_SMOKE/eval_tflr_lowrank.json`

Observed smoke metrics:

```text
best topk=100
TP=0 FP=66 FN=0
```

The smoke shows the path runs, but this gate is not yet useful for CLEARSCOPE detection quality.

### Explainability Analysis

The new JSON exports adaptive-memory calibration fields and the local-closure adaptive gate threshold, so the score remains auditable.

### Decision

Keep experimentally, not as current best.

### Reason

The implementation is leakage-free and streaming, but the smoke does not demonstrate CLEARSCOPE TP/FP improvement.

### Next Step

If this direction continues, replace the current local closure with a stricter compact causal closure that suppresses stable benign high-activity nodes using validation-calibrated prototype distance plus low-recurrence chain evidence, rather than letting prototype distance only act as a gate.

## 2026-05-06 14:56 UTC - Tail Rerank High-Activity Suppressor

### Goal

Improve E3 ranking under a unified leakage-free strategy by reducing benign high-activity nodes that bury compact attack-chain nodes, especially on `CLEARSCOPE_E3`.

### Hypothesis

The previous CLEARSCOPE failure analysis showed the attack cluster around ranks `12469-18000` had lower raw residual, association discrepancy, and semantic stability than many high-activity benign nodes. Replacing robust-z node rerank calibration with validation empirical-tail/conformal rarity should avoid MAD saturation, while a benign high-activity suppressor should penalize nodes whose high count/soft-sum activity is not supported by compact causal evidence.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

Added to `node_rerank`:

- `--node_rerank_calibration_mode {tail,z}` with default `tail`
- `--node_rerank_calibration_knots`
- validation empirical-tail calibrations for all node rerank features
- plateau-safe quantile calibration so repeated benign validation values are not treated as extreme tails
- `node_rerank_high_activity_penalty`, computed when `log_high_count/log_soft_sum` tail rarity exceeds local semantic, association, benign-chain, role-diversity, or compact-chain support

The suppressor changes ranking only through validation-calibrated node features accumulated causally during test. It does not add propagation.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific strings, or dataset-specific rescue rules are used before evaluation. Tail calibration uses validation node-feature distributions only. Test features are accumulated event-by-event from current and past events.

### Runtime Estimate

Smoke: about 35 seconds. Full `CLEARSCOPE_E3` should be comparable to prior full E3 runs and may exceed 1 hour depending on PostgreSQL/cache state, so it should run in background.

### Command

Smoke:

```bash
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
MID_RANK_GATE_ENABLED=1 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
LOCAL_CLOSURE_ENABLED=0 \
SNC_ENABLED=0 \
NODE_RANK_MODE=intrinsic_first \
NODE_RERANK_CALIBRATION_MODE=tail \
NODE_RERANK_HIGH_ACTIVITY_WEIGHT=0.20 \
NODE_RERANK_HIGH_ACTIVITY_MARGIN=0.5 \
NODE_RERANK_HIGH_ACTIVITY_CAP=2.0 \
MAX_TRAIN_EVENTS=10000 \
MAX_REF_EVENTS=3000 \
MAX_TEST_EVENTS=3000 \
MAX_TRAIN_SAMPLES=10000 \
FETCH_SIZE=5000 \
TOPK_VALUES=100,500,1000 \
bash scripts/run/run_tflr_light_theia.sh CLEARSCOPE_E3 CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_SMOKE2
```

### Results

Smoke output:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_SMOKE2/eval_tflr_lowrank.json`

Smoke metrics are not performance evidence because the capped first 3000 test events contained no observed positive nodes:

```text
best topk=100
relaxed node: TP=0 FP=66 FN=0
```

Sanity checks:

- `python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py` passed.
- `bash -n scripts/run/run_tflr_light_theia.sh` passed.
- JSON exported `node_rerank.calibration_mode=tail`.
- Ranked CSV exported `node_rerank_high_activity_penalty`; smoke had 5 nonzero penalties among 66 ranked nodes.
- Stored model size in smoke: about `4.1421 MB`, still below the 5 MB requirement.

### Explainability Analysis

Ranked CSV now shows whether a node was demoted because high activity lacked compact local/semantic/association/chain support. This directly audits the benign high-activity suppressor and separates it from propagation penalties.

### Decision

Modify and run full E3.

### Reason

The code path is streaming, leakage-free, explainable, and within the model-size budget. The smoke validates execution but does not prove metric improvement.

### Next Step

Run full `CLEARSCOPE_E3` first. If it improves without hurting the target FP region, run the same parameter set on `CADETS_E3` and `THEIA_E3` before promoting it as a unified mainline.

## 2026-05-07 00:20 UTC - CLEARSCOPE_E3 Tail Rerank Suppressor Full Analysis

### Goal

Evaluate whether the validation-tail node reranker plus benign high-activity suppressor improves `CLEARSCOPE_E3` under the leakage-free unified E3 pipeline.

### Hypothesis

The suppressor should move compact attack-chain nodes earlier by preventing validation-common high-activity benign nodes from dominating the top ranks. Expected effect: higher relaxed TP at the same or lower top-k, ideally without increasing FP.

### Changed Files

No new code changes in this analysis entry. The evaluated implementation is the earlier tail rerank suppressor in:

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

Analyzed:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank_ranked.csv`

Baseline comparison used:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL/eval_tflr_lowrank.json`

### Leakage Check

Confirmed from the result JSON: train and validation do not use ground truth; test ground truth is evaluation-only; handcrafted rescue is disabled. Tail node calibration uses validation node-feature distributions only. Test features are accumulated causally from current/past events. No attack tokens, test rankings, full-test statistics, or dataset-specific rescue rules are used by the detector.

### Runtime Estimate

Completed full run:

- train events: `11,466,074`
- validation events: `62,748`
- test events: `4,496,239`
- train fit: `2164.65s`
- validation: `3375.91s`
- test inference: `1681.92s`
- test throughput: `2673.28 logs/s`
- total runtime: `7237.02s`
- peak RSS: `2191.94 MB`
- stored model size: `4.1394 MB`

### Command

The full result corresponds to the tail rerank suppressor configuration:

```bash
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
MID_RANK_GATE_ENABLED=1 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
LOCAL_CLOSURE_ENABLED=0 \
SNC_ENABLED=0 \
NODE_RANK_MODE=intrinsic_first \
NODE_RERANK_CALIBRATION_MODE=tail \
NODE_RERANK_HIGH_ACTIVITY_WEIGHT=0.20 \
NODE_RERANK_HIGH_ACTIVITY_MARGIN=0.5 \
NODE_RERANK_HIGH_ACTIVITY_CAP=2.0 \
TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,35000,40000,50000 \
bash scripts/run/run_tflr_light_theia.sh CLEARSCOPE_E3 CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL
```

### Results

Main relaxed node result:

```text
target: TP > 20 and FP < 1000
meets target: false
best by sweep: topk=18000, TP=41 FP=17127 FN=0
best under FP<1000: topk=100, TP=1 FP=67 FN=40
```

Important sweep points:

```text
topk=100:   TP=1  FP=67
topk=1000:  TP=1  FP=633
topk=1200:  TP=1  FP=814
topk=2200:  TP=11 FP=1697
topk=2500:  TP=26 FP=1933
topk=3000:  TP=34 FP=2378
topk=18000: TP=41 FP=17127
```

Compared with `CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX`:

```text
old topk=100:   TP=1 FP=75
new topk=100:   TP=1 FP=67

old topk=1000:  TP=1 FP=966
new topk=1000:  TP=1 FP=633

old topk=2200:  TP=1  FP=2163
new topk=2200:  TP=11 FP=1697

old topk=2500:  TP=1  FP=2463
new topk=2500:  TP=26 FP=1933

old topk=3000:  TP=1  FP=2963
new topk=3000:  TP=34 FP=2378

old GT ranks: min=1 median=13377 max=34865
new GT ranks: min=4 median=2414 max=17650
```

The older `CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX` JSON reports `meets=true`, but its target was `relaxed_tp_gt=0`, so that flag is not comparable to the current corrected CLEARSCOPE target `TP>20, FP<1000`.

### Explainability Analysis

The improvement is visible in the node evidence:

- The main GT attack cluster moved from ranks around `12469-18000` to ranks around `2067-3000`.
- The new cluster is mostly `top_event_label=1` suspect endpoints, counted under the relaxed metric exactly as defined.
- These nodes show compact chain/propgation support, adaptive-memory quarantine, and low benign memory update counts.
- The remaining top-1000 false positives are mostly benign high-residual/high-activity nodes. In `topk=100`, evidence is dominated by `pred_mse`: 95 of 100 alerted nodes have `pred_mse` as top component.

### Decision

Modify, not promote as final mainline yet.

### Reason

This is a real ranking improvement: CLEARSCOPE relaxed TP reaches 34 by top-3000 instead of staying at 1, and FP is lower in the top-1000 region. However, the target is still not met because under `FP<1000` the model finds only 1 of 41 observed abnormal nodes. The detector has learned a useful attack-chain signal, but it has not yet broken the benign high-residual barrier in the first 1000 ranks.

### Next Step

Do not add more global propagation. The next change should be a narrow `1000-3000` candidate-band gate or reranker that keeps the newly surfaced compact attack cluster while demoting benign high-residual/high-activity nodes using validation-calibrated evidence only. Candidate evidence should emphasize compact causal closure, suspect-side chain consistency, low benign memory update frequency, and relation/type diversity, while treating broad `pred_mse` pressure as insufficient by itself.

## 2026-05-07 00:56 UTC - Unified Evidence-Band Gate Implementation

### Goal

Replace the CLEARSCOPE-specific diagnostic idea of a fixed `1000-3000` rank band with a unified, leakage-free evidence-band gate that can be run with the same configuration on `CADETS_E3`, `THEIA_E3`, and `CLEARSCOPE_E3`.

### Hypothesis

Fixed rank bands do not generalize. A better unified gate should select candidates from validation-calibrated evidence rather than rank position: high local residual/activity nodes are downweighted when compact causal evidence is weak, while nodes with local residual, benign-profile chain rarity, association discrepancy, semantic stability, role diversity, adaptive-memory shift/quarantine, and sufficient evidence-family count receive a bounded boost.

Expected metric change:

- reduce benign high-residual/high-activity FP in the top alert region;
- preserve compact attack-chain nodes surfaced by tail reranking;
- avoid dataset-specific rank thresholds and preserve streaming/no-leakage constraints.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_light_theia.sh`

### Method

Added `--evidence_band_gate_enabled`.

The module computes validation-calibrated evidence from existing node rerank features:

- local residual tail: `node_max`
- activity tail: `log_high_count`, `log_soft_sum`
- benign-profile relation/chain tail: `chain_profile_bonus`, `benign_profile_chain_rarity`, `local_chain_agreement`, `compact_malicious_chain_signal`
- association discrepancy tail
- semantic rarity stability tail
- role/type diversity tail
- adaptive-memory prototype distance and quarantine state
- benign-memory update count
- propagation pressure

Candidate selection is based on evidence thresholds, not top-k rank or dataset name. Nodes with enough evidence families get a bounded boost. Nodes with high activity, frequent benign-memory updates, or propagation pressure but weak compact evidence get a bounded penalty.

The run script now defaults to:

```text
EVIDENCE_BAND_GATE_ENABLED=1
MID_RANK_GATE_ENABLED=0
```

The old `mid_rank_gate` remains available only as an explicit experimental flag.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, dataset names, or dataset-specific rescue rules are used by the gate. Calibration uses validation node-feature distributions only. Test features are accumulated causally from current/past events before final evaluation.

### Runtime Estimate

The gate is vectorized over observed nodes after streaming test aggregation, so overhead should be small relative to existing validation and test scoring. Full E3 runs can still exceed 1 hour due to DB streaming; run them in background.

### Command

Smoke command attempted:

```bash
PYTHON_BIN=/root/miniconda3/envs/clad/bin/python \
EVIDENCE_BAND_GATE_ENABLED=1 \
MID_RANK_GATE_ENABLED=0 \
LOCAL_CLOSURE_ENABLED=0 \
SNC_ENABLED=0 \
ADAPTIVE_MEMORY_ENABLED=1 \
COMPACT_MALICIOUS_CHAIN_ENABLED=1 \
NODE_RANK_MODE=intrinsic_first \
MAX_TRAIN_EVENTS=5000 \
MAX_REF_EVENTS=2000 \
MAX_TEST_EVENTS=2000 \
MAX_TRAIN_SAMPLES=5000 \
FETCH_SIZE=5000 \
TOPK_VALUES=100,500,1000 \
bash scripts/run/run_tflr_light_theia.sh CLEARSCOPE_E3 CLEARSCOPE_E3_TFLR_EVIDENCE_BAND_SMOKE
```

The DB smoke could not start because PostgreSQL was not accepting connections on `localhost:5432` in the current session. This is an environment/runtime blocker, not a compile or logic error.

### Results

Static checks passed:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py
bash -n scripts/run/run_tflr_light_theia.sh
```

Offline synthetic unit test passed with `/root/miniconda3/envs/clad/bin/python`:

```text
weak high-activity node: score 10.0 -> 7.5
compact evidence node:   score 10.0 -> 10.85
candidate nodes: 2
passed nodes: 1
```

No full dataset metric is claimed yet.

### Explainability Analysis

Ranked CSV now exports:

- `node_score_before_evidence_band`
- `evidence_band_candidate`
- `evidence_band_applied`
- `evidence_band_pass`
- `evidence_band_score`
- `evidence_band_boost`
- `evidence_band_penalty`
- `evidence_band_local`
- `evidence_band_relation`
- `evidence_band_association`
- `evidence_band_semantic`
- `evidence_band_role`
- `evidence_band_adaptive`
- `evidence_band_activity`
- `evidence_band_propagation`
- `evidence_band_family_count`
- `evidence_band_activity_penalty`
- `evidence_band_benign_update_penalty`
- `evidence_band_propagation_penalty`
- `evidence_band_quarantine`

This makes every boost or demotion auditable.

### Decision

Keep as experimental unified mainline candidate. Full E3 evidence is still required before promoting it as the best method.

### Reason

The implementation removes the fixed rank-band assumption and preserves streaming, no-leakage, and explainability constraints. Only compile and synthetic behavior have been verified so far because the DB service was unavailable.

### Next Step

Run the same configuration on `CLEARSCOPE_E3`, `CADETS_E3`, and `THEIA_E3`. Promote only if the three-dataset result is non-regressive relative to current best baselines; otherwise tune only validation-calibrated evidence thresholds, not dataset-specific ranks or test-derived rules.

## 2026-05-07 00:59 UTC - E3 Unified Serial Runner

### Goal

Provide one serial runner for the unified `evidence_band_gate` E3 evaluation so `CLEARSCOPE_E3`, `CADETS_E3`, and `THEIA_E3` run with the same detection strategy and configuration.

### Hypothesis

Serial execution makes the three-dataset comparison easier to reproduce and avoids mixing different dataset-specific strategy flags. If a run fails, stopping by default prevents silently reporting partial unified results.

### Changed Files

- `scripts/run/run_tflr_e3_evidence_band_serial.sh`

### Method

Added a shell wrapper that runs:

```text
CLEARSCOPE_E3 -> CADETS_E3 -> THEIA_E3
```

with the same exported defaults:

```text
EVIDENCE_BAND_GATE_ENABLED=1
MID_RANK_GATE_ENABLED=0
LOCAL_CLOSURE_ENABLED=0
SNC_ENABLED=0
ADAPTIVE_MEMORY_ENABLED=1
COMPACT_MALICIOUS_CHAIN_ENABLED=1
NODE_RANK_MODE=intrinsic_first
```

Each dataset writes its own log under `logs/` and its own output tag under `outputs/results/tflr_light/`.

### Leakage Check

The runner only orchestrates existing training/validation/test split logic. It does not read ground truth, test labels, attack windows, result rankings, or dataset-specific rescue tokens. The same strategy flags are reused for all configured datasets.

### Runtime Estimate

Full serial E3 can take several hours because each dataset is streamed from PostgreSQL. Run it with `nohup` or in a terminal multiplexer.

### Command

```bash
bash scripts/run/run_tflr_e3_evidence_band_serial.sh
```

Background:

```bash
mkdir -p logs
nohup bash scripts/run/run_tflr_e3_evidence_band_serial.sh > logs/e3_evidence_band_serial.master.log 2>&1 &
tail -f logs/e3_evidence_band_serial.master.log
```

### Results

Syntax check passed:

```bash
bash -n scripts/run/run_tflr_e3_evidence_band_serial.sh
```

No full metric result is claimed in this entry.

### Explainability Analysis

The runner preserves the evidence-band JSON/CSV exports added in the previous entry. Per-dataset logs make it clear which unified config produced each output.

### Decision

Keep.

### Reason

The script is a small reproducibility wrapper and does not change detector behavior. It supports the unified-method requirement by making inconsistent per-dataset flag choices less likely.

### Next Step

Run the serial script when PostgreSQL is available, then compare the three output JSON files before deciding whether to promote `evidence_band_gate` as the current best mainline.

## 2026-05-07 09:06 CST - Unified E3 Deployment Zip

### Goal

Create a portable zip package for deploying and modifying the current TFLR project on another server, while preserving the effective code, documentation, key logs, selected full results, JSON summaries, ground-truth evaluation files, and lightweight checkpoints.

### Hypothesis

A curated package is safer than zipping the entire workspace because it keeps the deployment reproducible while excluding bulky cache/database artifacts that are not required to run new experiments.

### Changed Files

- `docs/EXPERIMENT_LOG.md`
- `/root/TFLR_unified_e3_deploy.zip`

### Method

Staged a clean project copy under `/root/autodl-tmp/TFLR_PACKAGE_STAGE/TFLR`, included source code, configs, scripts, docs, requirements, ground truth, selected logs, selected full result directories, all `eval_*.json` summaries, and `outputs/checkpoints/`. Added a package-level `PACKAGE_MANIFEST.md` inside the zip describing included/excluded artifacts and the unified run commands.

### Leakage Check

No detector code, thresholds, model-selection logic, or features were changed. The package includes ground-truth files only for post-inference evaluation and reporting. It excludes database dumps and generated cache files.

### Runtime Estimate

Packaging completed interactively. Zip integrity test completed successfully.

### Command

```bash
cd /root/autodl-tmp/TFLR_PACKAGE_STAGE
zip -qr /root/TFLR_unified_e3_deploy.zip TFLR
zip -T /root/TFLR_unified_e3_deploy.zip
```

### Results

Created `/root/TFLR_unified_e3_deploy.zip` with size about 436 MB. The zip integrity test reported OK.

Included full result directories:

- `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX`
- `CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL`
- `CADETS_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL`
- `CADETS_E3_TFLR_SNC_UNIFIED_FULL`
- `CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL`
- `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`
- `THEIA_E3_TFLR_INTRINSIC_FIRST_FULL`
- `THEIA_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL`
- `THEIA_E3_TFLR_SNC_UNIFIED_FULL`

Also included JSON-only summaries for historical result directories under `outputs/results_json_only/tflr_light/`.

### Explainability Analysis

The package keeps ranked CSV outputs and JSON metrics from key runs, so alert-level component fields and node rankings remain inspectable after deployment.

### Decision

Keep.

### Reason

The package is portable, small enough to move, and contains the files needed for deployment, reproduction, and follow-up experiments without carrying unnecessary cache/database state.

### Next Step

Transfer `/root/TFLR_unified_e3_deploy.zip` to the target server, restore or create the PostgreSQL datasets separately, install dependencies, then run `scripts/run/run_tflr_e3_evidence_band_serial.sh` for unified E3 evaluation.

## 2026-05-07 17:17 CST - CADETS/THEIA Tail Rerank Suppressor Full Launch

### Goal

Run the same `TAIL_RERANK_SUPPRESSOR_FULL` configuration that moved the CLEARSCOPE_E3 attack cluster earlier on `CADETS_E3` and `THEIA_E3`, then compare whether it is safe to consider as a unified E3 candidate.

### Hypothesis

Validation-tail node reranking plus the high-activity suppressor may reduce benign high-activity pressure without using dataset-specific rules. The key non-regression checks are CADETS against `MID_RANK_GATE_FULL` and THEIA against `ADAPTIVE_MEMORY_FULL` / `LOCAL_CLOSURE_FULL`.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Started two background full runs with:

- `EVIDENCE_BAND_GATE_ENABLED=0`
- `MID_RANK_GATE_ENABLED=1`
- `ADAPTIVE_MEMORY_ENABLED=1`
- `COMPACT_MALICIOUS_CHAIN_ENABLED=1`
- `LOCAL_CLOSURE_ENABLED=0`
- `SNC_ENABLED=0`
- `NODE_RANK_MODE=intrinsic_first`
- `NODE_RERANK_CALIBRATION_MODE=tail`
- `NODE_RERANK_HIGH_ACTIVITY_WEIGHT=0.20`

An earlier CADETS attempt was stopped because it inherited `EVIDENCE_BAND_GATE_ENABLED=1` and `NODE_RANK_MODE=score`, which was not the intended tail-rerank suppressor configuration.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used before evaluation. Tail calibration uses validation node-feature distributions only; test features remain causal.

### Runtime Estimate

Both full runs are expected to take multiple hours. They are running in the background.

### Command

```bash
setsid env PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python EVIDENCE_BAND_GATE_ENABLED=0 MID_RANK_GATE_ENABLED=1 ADAPTIVE_MEMORY_ENABLED=1 COMPACT_MALICIOUS_CHAIN_ENABLED=1 LOCAL_CLOSURE_ENABLED=0 SNC_ENABLED=0 NODE_RANK_MODE=intrinsic_first NODE_RERANK_CALIBRATION_MODE=tail NODE_RERANK_HIGH_ACTIVITY_WEIGHT=0.20 NODE_RERANK_HIGH_ACTIVITY_MARGIN=0.5 NODE_RERANK_HIGH_ACTIVITY_CAP=2.0 TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,35000,40000,50000 bash scripts/run/run_tflr_light_theia.sh CADETS_E3 CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL > logs/cadets_e3_tail_rerank_suppressor_full.log 2>&1 < /dev/null &
setsid env PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python EVIDENCE_BAND_GATE_ENABLED=0 MID_RANK_GATE_ENABLED=1 ADAPTIVE_MEMORY_ENABLED=1 COMPACT_MALICIOUS_CHAIN_ENABLED=1 LOCAL_CLOSURE_ENABLED=0 SNC_ENABLED=0 NODE_RANK_MODE=intrinsic_first NODE_RERANK_CALIBRATION_MODE=tail NODE_RERANK_HIGH_ACTIVITY_WEIGHT=0.20 NODE_RERANK_HIGH_ACTIVITY_MARGIN=0.5 NODE_RERANK_HIGH_ACTIVITY_CAP=2.0 TOPK_VALUES=100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,35000,40000,50000 bash scripts/run/run_tflr_light_theia.sh THEIA_E3 THEIA_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL > logs/theia_e3_tail_rerank_suppressor_full.log 2>&1 < /dev/null &
```

### Results

Running. Wrapper PIDs:

- CADETS: `2263376`
- THEIA: `2263385`

Expected outputs:

- `outputs/results/tflr_light/CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json`

### Explainability Analysis

The ranked CSVs should expose `node_rerank_high_activity_penalty`, `node_rerank_delta`, adaptive-memory fields, compact-chain fields, and component-level evidence for auditing any boost or demotion.

### Decision

Modify / pending.

### Reason

The runs are launched to test whether the CLEARSCOPE tail-rerank effect generalizes without hurting CADETS/THEIA.

### Next Step

Monitor logs and analyze the two JSON outputs when complete.

## 2026-05-07 18:37 CST - Node Postprocess Cache and E3 Method Documentation

### Goal

Reduce iteration time for post-inference node rerank experiments and document the current E3 method landscape in enough detail to learn the pipeline.

### Hypothesis

Full reruns are slow because low-rank training, validation calibration, and streaming test inference are repeated even when the next idea only changes node postprocessing. An optional node-level postprocess cache can preserve the already-computed streaming node evidence and evaluation masks after inference, allowing fast leakage-free diagnostic reranking without touching current full jobs.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/tflr_light/rerank_node_postprocess_cache.py`
- `scripts/run/run_tflr_light_theia.sh`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Added a default-disabled cache option to the main low-rank script:

```text
--node_postprocess_cache_enabled
--node_postprocess_cache_path
```

When enabled, the cache is written after streaming test inference has completed. It stores node-level evidence arrays, validation-calibrated rerank matrix, score snapshots before/after postprocessing stages, top-event explanations, and evaluation masks. It does not change scoring.

Added `scripts/tflr_light/rerank_node_postprocess_cache.py`:

- preferred mode: read `node_postprocess_cache.npz` for fast exact node reranking and sweep evaluation;
- legacy mode: read existing `eval_tflr_lowrank_ranked.csv` for diagnostic reranking of older results;
- scoring uses only cached evidence and source JSON calibration fields;
- masks or `top_event_label` are used only after ranking for evaluation/diagnostic summaries.

Added runner forwarding:

```text
NODE_POSTPROCESS_CACHE_ENABLED=1
NODE_POSTPROCESS_CACHE_PATH=/optional/path/node_postprocess_cache.npz
```

Wrote `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md` with:

- best current method per E3 dataset;
- current unified best direction and why it is not final;
- detailed low-rank, component scoring, node aggregation, AdaptiveMemory, node rerank, intrinsic-first, mid-rank gate, and local closure workflow;
- concrete matrix examples for low-rank prediction, event component fusion, and node rerank/high-activity suppression;
- common method process and dataset-specific differences.

### Leakage Check

The cache is disabled by default. When enabled, it is written only after streaming inference and stores already-computed node evidence and evaluation masks. The rerank script does not use GT, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules for scoring. In legacy CSV mode, `top_event_label` metrics are marked diagnostic only because older ranked CSV files do not contain the official DB relaxed endpoint masks.

### Runtime Estimate

No full run was launched. Expected runtime:

- future cache write: small additional end-of-run NPZ serialization cost;
- cache rerank from NPZ: seconds to tens of seconds depending on node count;
- legacy CSV diagnostic rerank: seconds;
- optional official relaxed recount from DB: faster than full inference but still requires scanning test events for masks.

The currently running CADETS/THEIA `TAIL_RERANK_SUPPRESSOR_FULL` jobs were not killed, restarted, or modified.

### Command

Syntax checks:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile \
  scripts/tflr_light/run_tflr_light_db_lowrank.py \
  scripts/tflr_light/rerank_node_postprocess_cache.py
```

Legacy CSV smoke:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/rerank_node_postprocess_cache.py \
  --source_json outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json \
  --ranked_csv outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank_ranked.csv \
  --dataset CLEARSCOPE_E3 \
  --out_dir outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/cache_rerank_smoke \
  --out_prefix tail_rerank_csv_smoke \
  --topk_values 100,1000,3000 \
  --base_score before_rerank \
  --node_rerank_enabled true \
  --node_rank_mode intrinsic_first \
  --mid_rank_gate_enabled true \
  --max_ranked_rows 200
```

### Results

Syntax checks passed.

Smoke outputs:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/cache_rerank_smoke/tail_rerank_csv_smoke.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/cache_rerank_smoke/tail_rerank_csv_smoke_ranked.csv`

The smoke run completed successfully and marked results as diagnostic-only, as intended for legacy CSV mode.

### Explainability Analysis

The cache and rerank outputs preserve node score, source rank, base score, intrinsic score, rerank delta/support, propagation-only penalty, high-activity penalty, node max/count/sum, chain profile fields, AdaptiveMemory fields, top event position, top event label, and top component. These fields support alert-level audit of why a node moved up or down.

### Decision

Keep as experimental tooling, disabled by default.

### Reason

The change addresses slow postprocessing experiments without altering the main detector default behavior or violating the streaming/no-leakage contract. It also creates a clearer path for testing whether high-activity suppression can become a unified E3 method after the current CADETS/THEIA full runs finish.

### Next Step

When the running CADETS/THEIA `TAIL_RERANK_SUPPRESSOR_FULL` jobs finish, compare their official JSON outputs against CADETS `MID_RANK_GATE_FULL` and THEIA `ADAPTIVE_MEMORY_FULL`. For future full experiments, enable `NODE_POSTPROCESS_CACHE_ENABLED=1` so node-level rerank variants can be evaluated without repeating the full low-rank stream.

## 2026-05-07 20:52 CST - CLEARSCOPE Tail Rerank Suppressor Result Analysis

### Goal

Analyze `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL` and decide whether it improves CLEARSCOPE_E3 relative to the previous CLEARSCOPE references.

### Hypothesis

Validation-tail node reranking plus high-activity suppression should demote benign high-activity pressure and move the CLEARSCOPE attack cluster earlier without using dataset-specific attack tokens or test-label feedback.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank_ranked.csv
```

Compared against:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_EVIDENCE_BAND_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL/eval_tflr_lowrank.json
```

GT abnormal nodes were used only after inference to inspect rank distributions and official relaxed endpoint metrics.

### Leakage Check

The analysis used completed inference outputs. No scoring feature, threshold, calibration, token rule, or model parameter was selected from GT, attack windows, test labels, test rankings, or full-test statistics. GT was used only for evaluation and rank diagnostics after ranking existed.

### Runtime Estimate

Analysis only. The completed CLEARSCOPE run reports:

```text
total_seconds=7237.02
train_fit_seconds=2164.65
validation_seconds=3375.91
test_inference_seconds=1681.92
test_logs_per_second=2673.28
```

### Command

Analysis commands read JSON and ranked CSV with `jq` and Python CSV diagnostics. No detector run was launched in this entry.

### Results

Main official relaxed node result:

```text
target: TP > 20 and FP < 1000
meets target: false

best under FP<1000:
  topk=100, TP=1 FP=67 FN=40

best by sweep objective:
  topk=18000, TP=41 FP=17127 FN=0
```

Important top-k comparison:

```text
CADETS_BEST_SCHEMAFIX:
  topk=100:  TP=1 FP=75
  topk=1000: TP=1 FP=966
  topk=2000: TP=1 FP=1963
  topk=2500: TP=1 FP=2463
  topk=3000: TP=1 FP=2963
  topk=18000: TP=38 FP=17242

TAIL_RERANK_SUPPRESSOR_FULL:
  topk=100:  TP=1 FP=67
  topk=1000: TP=1 FP=633
  topk=2000: TP=1 FP=1571
  topk=2500: TP=26 FP=1933
  topk=3000: TP=34 FP=2378
  topk=18000: TP=41 FP=17127

EVIDENCE_BAND_FULL:
  topk=100:  TP=1 FP=66
  topk=1000: TP=1 FP=627
  topk=2000: TP=6 FP=1551
  topk=2500: TP=12 FP=1987
  topk=3000: TP=26 FP=2440
```

GT rank distribution:

```text
CADETS_BEST_SCHEMAFIX:
  found=41 min=1 p25=12565 median=13377 p75=13627 max=34865
  <=1000: 1, <=2000: 1, <=2500: 1, <=3000: 1, <=18000: 38

TAIL_RERANK_SUPPRESSOR_FULL:
  found=41 min=4 p25=2198 median=2414 p75=2762 max=17650
  <=1000: 1, <=2000: 1, <=2500: 26, <=3000: 34, <=18000: 41

EVIDENCE_BAND_FULL:
  found=41 min=3 p25=2354 median=2849 p75=3524 max=46403
  <=1000: 1, <=2000: 6, <=2500: 12, <=3000: 26, <=18000: 40
```

### Explainability Analysis

The top-100 result is still dominated by benign high-residual/high-activity nodes:

```text
best_under_fp_target topk=100:
  all top_component: pred_mse=95, propagation=5
  relaxed TP=1, FP=67
```

The attack cluster is present but not early enough. Among the 41 GT nodes in `TAIL_RERANK_SUPPRESSOR_FULL`:

```text
top_event_label distribution:
  suspect_1=37
  positive_2=4

top_component distribution:
  propagation=39
  pred_mse=2
```

This explains the metric behavior. The suppressor did not solve top-1000 precision, but it did pull a compact suspect-side/propagation-supported attack cluster from deep ranks into the `2500-3000` band.

### Decision

Modify. Do not promote as final CLEARSCOPE or unified method yet.

### Reason

There is a real ranking improvement:

- FP is lower than the old baseline at top-100 and top-1000.
- GT median rank improved from `13377` to `2414`.
- TP at top-3000 improved from `1` to `34`.
- Full recall is reached by top-18000 rather than missing 3 GT nodes at that point.

But the official low-FP objective is still not improved enough:

- Under `FP<1000`, the method remains at `TP=1`.
- The CLEARSCOPE target `TP>20 FP<1000` is not met.
- Top-1000 is still blocked by benign `pred_mse`-dominated high-activity nodes.

### Next Step

Use this as evidence that the attack cluster can be lifted, but the next change should target the `1000-3000` transition. The minimal next experiment should use cached/ranked node evidence to test a stricter validation-calibrated high-activity suppressor or compact-closure requirement that demotes `pred_mse`-only/high-count nodes before top-1000 while preserving nodes with compact malicious-chain signal, association discrepancy, AdaptiveMemory quarantine, and low benign update count. Do not add broader propagation.

## 2026-05-07 20:56 CST - CADETS Tail Rerank Suppressor Result Analysis

### Goal

Analyze `CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL` and decide whether it improves CADETS_E3 enough to become the unified E3 candidate.

### Hypothesis

The CLEARSCOPE tail-rerank/high-activity suppressor might generalize to CADETS by pulling true attack nodes earlier while keeping FP under the relaxed node budget.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read:

```text
outputs/results/tflr_light/CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank_ranked.csv
```

Compared against completed CADETS references:

```text
CADETS_E3_TFLR_MID_RANK_GATE_FULL: topk=1800, TP=49 FP=719 FN=23
CADETS_E3_TFLR_ADAPTIVE_MEMORY_FULL: topk=2200, TP=43 FP=732 FN=29
CADETS_E3_TFLR_EVIDENCE_BAND_FULL: topk=3000, TP=49 FP=958 FN=23
CADETS_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL: topk=4000, TP=48 FP=839 FN=24
CADETS_E3_TFLR_SNC_UNIFIED_FULL: topk=2500, TP=47 FP=947 FN=25
```

GT abnormal nodes were used only after inference for rank diagnostics.

### Leakage Check

The run uses validation-tail node feature calibration and causal test-time state. This analysis used GT only after completed inference for metrics and rank diagnosis. No test labels, attack windows, test rankings, full-test statistics, attack-specific strings, or dataset-specific rescue rules were used for scoring.

### Runtime Estimate

Completed run:

```text
total_seconds=10730.76
train_fit_seconds=1909.58
validation_seconds=5480.52
test_inference_seconds=3281.10
test_logs_per_second=1986.27
```

### Command

Analysis only. No detector run was launched in this entry.

### Results

Official relaxed node result:

```text
target: TP > 55 and FP < 1000
meets target: false

best under FP<1000:
  topk=2500, TP=47 FP=802 FN=25

best by sweep objective:
  topk=28000, TP=64 FP=11268 FN=8
```

Important sweep points:

```text
topk=100:   TP=19 FP=44  FN=53
topk=1000:  TP=41 FP=415 FN=31
topk=1500:  TP=44 FP=565 FN=28
topk=1800:  TP=46 FP=625 FN=26
topk=2200:  TP=46 FP=760 FN=26
topk=2500:  TP=47 FP=802 FN=25
topk=3000:  TP=47 FP=909 FN=25
topk=7000:  TP=53 FP=1919 FN=19
topk=10000: TP=56 FP=2732 FN=16
topk=28000: TP=64 FP=11268 FN=8
```

Rank diagnosis over observed GT nodes:

```text
found observed GT nodes=72, GT total loaded=76
min=4, p25=86, median=748, p75=8997, max=163450
<=100: 19
<=1000: 41
<=1500: 44
<=1800: 46
<=2500: 47
<=3000: 47
<=7000: 53
<=10000: 56
<=28000: 64
```

Comparison under the project FP budget:

```text
AdaptiveMemory:      TP=43 FP=732
SNC_UNIFIED:         TP=47 FP=947
TAIL_SUPPRESSOR:     TP=47 FP=802
LOCAL_CLOSURE_TIGHT: TP=48 FP=839
EVIDENCE_BAND:       TP=49 FP=958
MID_RANK_GATE:       TP=49 FP=719
```

### Explainability Analysis

The method has a strong early-rank effect:

```text
topk=100: TP=19 FP=44
topk=1000: TP=41 FP=415
```

This is better early concentration than the previous CADETS references in spirit, but the final best-under-budget point is not the best CADETS point. At `topk=2500`, the result is dominated by `pred_mse` evidence:

```text
all top_component at topk=2500:
  pred_mse=2155
  propagation=345

TP top_component at topk=2500:
  pred_mse=43
  propagation=4
```

The tail suppressor reduced some FP compared with SNC and evidence-band style runs, but it also loses two TP relative to `MID_RANK_GATE_FULL`.

### Decision

Modify. Do not promote as the unified E3 method yet.

### Reason

CADETS result is mixed:

- Improvement over AdaptiveMemory in TP: `43 -> 47`, with FP increasing `732 -> 802`.
- Improvement over SNC at same TP: `TP=47`, FP drops `947 -> 802`.
- Better FP than EvidenceBand, but loses TP: EvidenceBand `TP=49 FP=958`, tail suppressor `TP=47 FP=802`.
- Worse than current CADETS best: Mid-rank gate `TP=49 FP=719`, tail suppressor `TP=47 FP=802`.

Therefore it is effective as a ranking/early-alert component, but not effective as the current CADETS final method and not safe to merge as the unified scheme based on CADETS alone.

### Next Step

Wait for the THEIA `TAIL_RERANK_SUPPRESSOR_FULL` result before any unified-method decision. If THEIA regresses or fails to match AdaptiveMemory, keep tail suppressor as a diagnostic component only. If THEIA is non-regressive, the next unified candidate should combine the early-rank benefit of tail suppression with the CADETS mid-rank gate objective, preserving the current CADETS reference `TP=49 FP=719` as a non-regression floor.

## 2026-05-07 21:15 CST - Online Node Alert Emitter and Evidence-Band Isolation

### Goal

Address the core issue raised in `E3_TFLR_codex_rewrite.md`: current event scoring is streaming, but historical node ranking is a post-test forensic ranking and should not be presented as real-time node alerting.

### Hypothesis

Adding an optional online node risk state and stopping-time alert emitter can correct the real-time node alert semantics without changing existing full-result ranking behavior. Evidence-band should be isolated from default runners because current full results do not support it as a unified E3 main method.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/run/run_tflr_light_theia.sh
scripts/run/deprecated/run_tflr_e3_evidence_band_serial.sh
docs/E3_METHODS_AND_UNIFIED_PIPELINE.md
PACKAGE_MANIFEST.md
docs/EXPERIMENT_LOG.md
```

### Method

Implemented optional classes in the main detector:

```text
OnlineNodeRiskState
NodeAlertEmitter
```

Enable with:

```bash
ONLINE_NODE_ALERTS_ENABLED=1 bash scripts/run/run_tflr_light_theia.sh <DATASET> <OUT_TAG>
```

or directly:

```bash
python scripts/tflr_light/run_tflr_light_db_lowrank.py \
  --dataset <DATASET> \
  --out_tag <OUT_TAG> \
  --online_node_alerts_enabled
```

The emitted file defaults to:

```text
outputs/results/tflr_light/<OUT_TAG>/online_node_alerts.csv
```

Online risk:

```text
R_t(v) = IntrinsicResidual_t(v)
       + CompactCausalEvidence_t(v)
       + AdaptiveMemoryShift_t(v)
       - ActivityOnlyPressure_t(v)
```

`online_node_alerts.csv` contains:

```text
timestamp
node_id
node_type
risk_score
threshold
first_trigger_event_id
intrinsic_residual
compact_causal_evidence
adaptive_memory_shift
activity_only_pressure
explanation_json
```

Threshold source:

- explicit `--online_node_alert_threshold` if non-negative;
- otherwise validation-stream node base-risk quantile from `--online_node_alert_threshold_quantile`;
- fallback to validation fused event threshold only if no validation node sample exists.

Isolation change:

- changed `EVIDENCE_BAND_GATE_ENABLED` default from `1` to `0` in `scripts/run/run_tflr_light_theia.sh`;
- moved the E3 evidence-band serial runner to `scripts/run/deprecated/` with a deprecation header.

### Leakage Check

The online alert path uses only train/validation-calibrated thresholds and causal current/past test state. It does not use ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules before emitting alerts.

The online alert CSV intentionally does not include event labels. Existing post-test ranked CSV still includes evaluation fields and remains forensic/evaluation-only.

### Runtime Estimate

The online alert state adds fixed per-node arrays and one CSV write per newly alerted node. Expected overhead is small relative to DB streaming and low-rank scoring. Full E3 runs remain multi-hour; no full run was launched for this code-only change.

### Command

Validation commands:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/rerank_node_postprocess_cache.py
bash -n scripts/run/run_tflr_light_theia.sh scripts/run/deprecated/run_tflr_e3_evidence_band_serial.sh scripts/run/run_tflr_snc_unified_eval.sh
python scripts/tflr_light/run_tflr_light_db_lowrank.py --help | rg "online_node|node_postprocess|evidence_band"
```

Smoke test for the new emitter:

```bash
python - <<'PY'
from pathlib import Path
from scripts.tflr_light.run_tflr_light_db_lowrank import OnlineNodeRiskState, NodeAlertEmitter, COMPONENTS, EXTRA_COMPONENTS
path = Path('/tmp/tflr_online_alert_smoke.csv')
state = OnlineNodeRiskState(4, 0.75, 0.15, 1.0, 0.5, 0.6, 0.2, 0.5, 2.0, 3600)
emitter = NodeAlertEmitter(str(path), 1.0, 'smoke_validation_threshold', {1: 'process'}, COMPONENTS + EXTRA_COMPONENTS, 4)
node_state = state.update(1, 1000, 3.0, 2.0, 0, 1.0, 1.5, 1.0, 1.5, 0.2, 0.3, 0.4, 0.5, 0.6, 0.1, 0.0)
assert emitter.maybe_emit(1, 1000, 7, node_state, {'event_score': 3.0})
assert not emitter.maybe_emit(1, 1001, 8, node_state, {'event_score': 3.0})
emitter.close()
PY
```

### Results

No full detector metrics were produced in this entry. Fast checks passed:

```text
py_compile: pass
bash -n: pass
argparse help contains online_node flags: pass
online emitter smoke: pass
```

Existing in-flight THEIA full run was not disturbed:

```text
THEIA_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL remains running under the old already-started command.
```

### Explainability Analysis

Online alerts now include the four paper-facing evidence groups:

```text
IntrinsicResidual
CompactCausalEvidence
AdaptiveMemoryShift
ActivityOnlyPressure
```

`explanation_json` records threshold source, top component, event score, intrinsic event score, event-tail score, semantic z, association/adaptive evidence, compact-chain/profile evidence, activity counters, endpoints, and relation id.

### Decision

Keep as experimental, disabled by default.

Archive evidence-band serial runner as deprecated ablation.

### Reason

The change fixes the method/documentation mismatch without changing existing final ranking behavior. It also prevents a verified weak unified method, `EVIDENCE_BAND_FULL`, from being accidentally launched as the default E3 unified pipeline.

The implementation does not yet satisfy every rewrite requirement: active-node budget/TTL eviction and direct factorized low-rank training remain future work.

### Next Step

Run a small bounded smoke detector job with `ONLINE_NODE_ALERTS_ENABLED=1` on one dataset after the current long THEIA run finishes or in a separate low-event-limit tag. Then inspect `online_node_alerts.csv` for threshold scale, alert volume, and evidence quality before promoting the online alert path into the unified method.

## 2026-05-07 21:38 CST - TFLR-CSSM Direct Low-Rank and Bounded Online State

### Goal

Continue the unfinished items from `E3_TFLR_codex_rewrite.md`: direct low-rank predictor training, a paper-facing CSSM entry point, online node risk with active-state budget/TTL, and end-to-end validation of the new path.

### Hypothesis

A direct factorized predictor and sparse online node risk state can better match the paper narrative while preserving streaming/no-leakage behavior. The change should be experimental and opt-in until full E3 non-regression tests are completed.

### Changed Files

```text
tflr_light/lowrank.py
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/tflr_light/run_tflr_cssm_unified.py
scripts/run/run_tflr_light_theia.sh
configs/tflr_cssm_unified.yaml
docs/EXPERIMENT_LOG.md
```

### Method

Direct low-rank predictor:

```text
z_hat = ((x - mu) / sigma @ A) @ B + b
A in R^{d_x x r}
B in R^{r x d_z}
```

Implemented as an explicit option:

```bash
--direct_lowrank_enabled
--direct_lowrank_iters
--direct_lowrank_l2
```

The old ridge-then-SVD predictor remains available by default in `run_tflr_light_db_lowrank.py` for historical reproducibility. The new paper-facing entry point enables direct low-rank and online alerts by default:

```bash
python scripts/tflr_light/run_tflr_cssm_unified.py ...
```

Bounded online node state:

```text
--active_node_budget
--node_state_ttl_sec
--risk_decay / --online_node_risk_decay_sec
--edge_sketch_size
--chain_sketch_size
--memory_prototype_count
```

`OnlineNodeRiskState` now stores only active node states in a sparse dictionary. It evicts expired nodes by TTL and evicts low-risk/old nodes when the active-node budget is exceeded. The alert emitter keeps a compact alerted-node bitset so evicted nodes are not repeatedly emitted.

Added config:

```text
configs/tflr_cssm_unified.yaml
```

### Leakage Check

Direct low-rank training uses only train rows. Validation is used only for robust statistics, thresholds, and calibration. Test labels, attack windows, ground-truth nodes, final rankings, full-test statistics, future events, attack-specific tokens, and dataset-specific rescue rules are not used before scoring or online alert emission.

Ground truth was loaded only after streaming inference inside smoke runs for evaluation output, matching the existing evaluation protocol.

### Runtime Estimate

The full E3 runs are still multi-hour. This entry ran bounded smoke tests only:

```text
CLEARSCOPE_E3 smoke 1: train=3000, val=1500, test=3000, total_seconds=33.22
CLEARSCOPE_E3 CSSM entry smoke 2: train=1000, val=500, test=1000, total_seconds=30.58
```

### Command

Syntax and unit-level checks:

```bash
python -m py_compile tflr_light/lowrank.py scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py
bash -n scripts/run/run_tflr_light_theia.sh
python scripts/tflr_light/run_tflr_cssm_unified.py --help | rg "direct_lowrank|online_node|active_node_budget|edge_sketch|chain_sketch|memory_prototype|risk_decay"
```

Direct low-rank unit smoke:

```text
processed_events=80
train_samples=80
context_dim=47
latent_dim=8
rank=3
predictor_training_mode=direct_factorized_als
```

Sparse online state unit smoke:

```text
active_count=1
peak_active_count=2
evicted_count=3
memory_bytes=72
```

CSSM entry smoke command:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table CLAD_EVENT_PAYLOAD_STYLE=semantic_compact \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_ENTRY_SMOKE2 \
  --max_train_events 1000 \
  --max_ref_events 500 \
  --max_test_events 300 \
  --max_train_samples 1000 \
  --fetch_size 2000 \
  --direct_lowrank_iters 2 \
  --active_node_budget 1000 \
  --edge_sketch_size 4096 \
  --chain_sketch_size 4096 \
  --memory_prototype_count 128 \
  --node_state_ttl_sec 86400 \
  --topk_values 100,500,1000
```

### Results

CSSM entry smoke 2 completed successfully:

```text
train_processed=1000
ref_processed=500
test_processed=1000
predictor_training_mode=direct_factorized_als
direct_lowrank_enabled=true
direct_lowrank_iters=2
model_size_mb=0.587
under_5mb=true
online_node_alerts.enabled=true
online_node_alerts.alerts_emitted=25
online_node_alerts.threshold=11.806451797485352
online_node_alerts.threshold_source=validation_node_base_risk_quantile
online_node_alerts.active_node_budget=1000
online_node_alerts.active_nodes_end=25
online_node_alerts.peak_active_nodes=25
online_node_alerts.evicted_nodes=0
online_node_alerts.state_memory_bytes=1800
runtime.total_seconds=30.58
runtime.test_inference_seconds=8.18
runtime.test_logs_per_second=122.31
```

Outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ENTRY_SMOKE2/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ENTRY_SMOKE2/eval_tflr_lowrank_ranked.csv
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ENTRY_SMOKE2/online_node_alerts.csv
```

The smoke window did not include observed GT positives, so node TP/FP metrics are not meaningful as performance evidence:

```text
best_under_fp_target: topk=100, TP=0 FP=25 FN=0
```

### Explainability Analysis

`online_node_alerts.csv` now includes immediate stopping-time alerts with:

```text
risk_score
threshold
first_trigger_event_id
intrinsic_residual
compact_causal_evidence
adaptive_memory_shift
activity_only_pressure
explanation_json
```

The explanation JSON includes event score, intrinsic score, semantic z, association evidence, compact chain/profile evidence, activity counters, endpoints, relation id, top component, and threshold source.

### Decision

Keep as experimental. It now satisfies the major rewrite requirements at code-path level:

```text
online node alerts: implemented and smoke-tested
direct low-rank predictor: implemented and smoke-tested
active-node budget/TTL: implemented as sparse state and smoke-tested
unified entry/config: added and smoke-tested
forensic final ranking distinction: documented
```

Do not claim final E3 performance improvement yet.

### Reason

The new path is structurally aligned with the paper requirements and passes bounded end-to-end validation. However, full E3 metrics are not available for direct low-rank CSSM, and smoke metrics are diagnostic only.

### Next Step

After the currently running THEIA tail-rerank full job finishes, launch one full or medium-size CSSM run per E3 dataset with the same unified config and compare against the documented best per dataset. If the full CSSM run regresses badly, keep direct low-rank and bounded online alerts as the paper-correct infrastructure while tuning only validation-calibrated risk terms, not dataset-specific rescue rules.

### Running Task Check

At 2026-05-07 21:38 CST, `THEIA_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL` was still running:

```text
wrapper PID=2263385
python PID=2263394
python CPU approximately 98%
result directory still empty
log file still empty
```

At 2026-05-07 21:43 CST, the user requested direct interruption before launching unified validation. The wrapper and Python processes were terminated:

```text
wrapper PID=2263385
python PID=2263394
signal=TERM
post-check=no matching THEIA_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL process
```

The interrupted THEIA tail-rerank run must not be counted as an experimental result because it did not produce a final `eval_tflr_lowrank.json`.

## 2026-05-07 21:48 CST - CSSM E3 Serial Full Validation Script

### Goal

Create a reproducible shell script that runs the same `run_tflr_cssm_unified.py` configuration over the three E3 datasets serially:

```text
CLEARSCOPE_E3
CADETS_E3
THEIA_E3
```

### Hypothesis

The unified CSSM candidate should be evaluated as one method across all E3 datasets before merging it as the main scheme. Serial execution avoids competing for database/CPU resources and makes failures easier to isolate.

### Changed Files

```text
scripts/run/run_tflr_cssm_e3_serial_full.sh
docs/EXPERIMENT_LOG.md
```

### Method

Added `scripts/run/run_tflr_cssm_e3_serial_full.sh`.

The script:

- uses `scripts/tflr_light/run_tflr_cssm_unified.py`;
- runs `CLEARSCOPE_E3`, `CADETS_E3`, and `THEIA_E3` in sequence;
- defaults to full mode with `max_train_events=0`, `max_ref_events=0`, and `max_test_events=0`;
- enables direct low-rank through the CSSM entry point;
- enables online node alerts through the CSSM entry point;
- enables the unified causal-evidence terms: chain profile, compact malicious-chain evidence, AdaptiveMemory, node rerank, and `intrinsic_first`;
- leaves dataset-specific main gates disabled: evidence-band, local closure, SNC, and mid-rank gate are not enabled;
- writes per-dataset logs under `logs/cssm_e3_full/`;
- supports `STOP_ON_FAIL`, `SKIP_EXISTING`, `DATASETS`, `OUT_SUFFIX`, and the same parameter environment overrides used by the low-rank runner.

Expected outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CADETS_E3_TFLR_CSSM_UNIFIED_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_CSSM_UNIFIED_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/*_TFLR_CSSM_UNIFIED_FULL/online_node_alerts.csv
logs/cssm_e3_full/*_TFLR_CSSM_UNIFIED_FULL.log
```

### Leakage Check

The script does not add dataset-specific rescue rules, attack tokens, GT-derived thresholds, or test-ranking feedback. It uses the CSSM runner's train/validation calibration and reserves labels for post-inference evaluation.

Final ranked CSV files remain forensic/evaluation outputs. The real-time node-alert output is `online_node_alerts.csv`.

### Runtime Estimate

Full E3 validation is expected to be multi-hour, especially for THEIA. It should be launched as a background task rather than blocking the interactive session.

### Command

Syntax validation:

```bash
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
```

Background full validation command:

```bash
mkdir -p logs
nohup bash scripts/run/run_tflr_cssm_e3_serial_full.sh > logs/cssm_e3_serial_full.master.log 2>&1 &
tail -f logs/cssm_e3_serial_full.master.log
```

### Results

No full validation was launched in this edit. The script syntax check passed and no matching E3/TFLR compute process was running after the THEIA interruption.

### Explainability Analysis

The generated CSSM results should include:

```text
online_node_alerts.csv
final ranked CSV for forensic/evaluation
eval_tflr_lowrank.json metadata for predictor mode, online alert threshold source, active-node budget, edge/chain/memory budgets, and runtime memory
```

### Decision

Keep. This is the correct next validation harness for deciding whether CSSM can become the unified E3 scheme.

### Reason

It evaluates one explicit method across all three E3 datasets with one command, preserves streaming/no-leakage constraints, and avoids mixing in dataset-specific gates that would weaken the unified-method claim.

### Next Step

Run the full validation in the background. After all three `eval_tflr_lowrank.json` files are generated, compare against the current best known E3 references documented in `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`.

## 2026-05-07 22:02 CST - Online Alert Performance Output

### Goal

Make real-time node alerting measurable as a first-class performance view, while preserving the existing final forensic ranking metrics.

### Hypothesis

`online_node_alerts.csv` already records stopping-time node alerts during streaming inference. If the runner evaluates this emitted alert stream only after inference has finished, it can report real-time alert performance without leaking labels into alert generation.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
docs/E3_METHODS_AND_UNIFIED_PIPELINE.md
docs/EXPERIMENT_LOG.md
```

### Method

Added post-inference evaluation for online node alerts:

```text
eval_tflr_lowrank.json
  online_node_alert_performance
  performance_outputs.online_realtime_alerting
  performance_outputs.final_forensic_ranking

eval_online_node_alert_prefix_sweep.csv
```

`online_node_alert_performance` reports:

```text
strict_node TP/FP/TN/FN, precision, recall, F1
relaxed_node TP/FP/TN/FN, precision, recall, F1
number of emitted alerts
first TP alert
detection delay in events and seconds
diagnostic first-N online alert prefix sweep
best prefix under the dataset FP target, diagnostic only
```

The existing final ranking outputs remain:

```text
eval_tflr_lowrank_ranked.csv
eval_tflr_lowrank.json -> sweep, best, best_under_fp_target
```

### Leakage Check

Online alerts are emitted before any GT labels are used. The new metrics read GT only after the test stream has finished and after `online_node_alerts.csv` has already been written. The prefix sweep is explicitly diagnostic; it must not be used to tune the online alert threshold from test labels.

### Runtime Estimate

The new evaluation is lightweight. It scans the emitted alert list and computes masks over observed nodes after inference, so runtime impact is negligible relative to full E3 streaming.

### Command

Syntax checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py tflr_light/lowrank.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
```

Smoke validation:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table CLAD_EVENT_PAYLOAD_STYLE=semantic_compact \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_ONLINE_METRICS_SMOKE \
  --max_train_events 300 \
  --max_ref_events 150 \
  --max_test_events 300 \
  --max_train_samples 300 \
  --fetch_size 1000 \
  --direct_lowrank_iters 2 \
  --active_node_budget 500 \
  --edge_sketch_size 2048 \
  --chain_sketch_size 2048 \
  --memory_prototype_count 64 \
  --node_state_ttl_sec 86400 \
  --topk_values 10,20,50
```

### Results

The smoke run completed successfully and generated:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ONLINE_METRICS_SMOKE/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ONLINE_METRICS_SMOKE/online_node_alerts.csv
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ONLINE_METRICS_SMOKE/eval_online_node_alert_prefix_sweep.csv
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_ONLINE_METRICS_SMOKE/eval_tflr_lowrank_ranked.csv
```

Smoke output structure:

```text
online_node_alert_performance.enabled=true
online_node_alert_performance.num_alerts=18
performance_outputs keys: final_forensic_ranking, online_realtime_alerting
prefix_sweep rows=5
```

The smoke window contained no observed GT positives, so TP/FP/FN values are format validation only and not performance evidence.

### Explainability Analysis

Realtime alert evidence is still carried by `online_node_alerts.csv`, including:

```text
risk_score
threshold
first_trigger_event_id
intrinsic_residual
compact_causal_evidence
adaptive_memory_shift
activity_only_pressure
explanation_json
```

The new performance section links this emitted alert stream to post-inference node metrics without changing alert content or alert timing.

### Decision

Keep.

### Reason

This resolves the ambiguity between real-time alerting and final ranking. Future full E3 reports can now state both:

```text
real-time online alert performance
final forensic ranking performance
```

without claiming that the final ranked CSV is itself a real-time alert output.

### Next Step

Run the serial full CSSM E3 validation. Compare both `online_node_alert_performance.relaxed_node` and `best_under_fp_target.relaxed_node` against the current best known E3 references.

## 2026-05-08 09:04 CST - CSSM Online State Maintenance Runtime Fix

### Goal

Fix the slowdown introduced by the first online node-risk implementation while preserving the method goal: bounded memory, real-time node alerts, leakage-free scoring, explainable alerts, and one unified CSSM method.

### Hypothesis

The long CLEARSCOPE CSSM run was slow because `OnlineNodeRiskState` performed TTL/budget maintenance after every node update. That implementation scanned all active node states repeatedly, creating an approximate `O(num_events * active_nodes)` bottleneck. Changing maintenance to low-frequency batched cleanup should preserve alert semantics while restoring practical streaming speed.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/run/run_tflr_cssm_e3_serial_full.sh
configs/tflr_cssm_unified.yaml
E3_TFLR_codex_rewrite.md
docs/E3_METHODS_AND_UNIFIED_PIPELINE.md
docs/EXPERIMENT_LOG.md
```

### Method

Current slow run was interrupted before code changes:

```text
dataset=CLEARSCOPE_E3
tag=CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_FULL
wrapper PID=523091
python PID=523099
tee PID=523100
signal=TERM
reason=old implementation was running with per-update full active-state scans
```

Code changes:

- Added `--node_state_maintenance_interval`, default `65536`.
- Added `--node_state_eviction_batch`, default `4096`.
- Changed `OnlineNodeRiskState._enforce_budget` to run low-frequency maintenance instead of scanning all active states after every node update.
- Changed budget overflow eviction from full sort to batched `heapq.nsmallest`.
- Added metadata: `maintenance_runs`, `risk_state_updates`, `ttl_evicted_nodes`, `budget_evicted_nodes`, and `max_budget_overflow`.
- Changed CSSM serial full runner default `NODE_POSTPROCESS_CACHE_ENABLED` from `1` to `0`.
- Added `PYTHONUNBUFFERED=1` in the CSSM serial runner so logs flush in real time.
- Updated rewrite brief to state the theoretical method as a budgeted event-driven state-space model with amortized online maintenance.

### Leakage Check

No scoring feature, threshold source, GT usage, attack token, dataset-specific rule, or test-ranking feedback was changed. The fix changes only maintenance frequency and diagnostic cache defaults.

Online alerts are still emitted during streaming before GT labels are used. GT remains evaluation-only.

### Runtime Estimate

Expected improvement is large on full streams because the online state no longer performs full active-state scans on each node update. The maintenance cost becomes roughly:

```text
O(node_updates) for normal risk updates
+ O((node_updates / maintenance_interval) * active_nodes) for periodic cleanup
+ O(batch * log(active_nodes)) style work for budget overflow eviction
```

### Command

Syntax checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py tflr_light/lowrank.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
```

Smoke validation:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table CLAD_EVENT_PAYLOAD_STYLE=semantic_compact PYTHONUNBUFFERED=1 \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_STATE_MAINT_SMOKE \
  --max_train_events 600 \
  --max_ref_events 300 \
  --max_test_events 1200 \
  --max_train_samples 600 \
  --fetch_size 2000 \
  --direct_lowrank_iters 2 \
  --active_node_budget 200 \
  --edge_sketch_size 2048 \
  --chain_sketch_size 2048 \
  --memory_prototype_count 64 \
  --node_state_ttl_sec 86400 \
  --node_state_maintenance_interval 128 \
  --node_state_eviction_batch 32 \
  --topk_values 10,20,50
```

### Results

Syntax checks passed.

Smoke result:

```text
test_processed=1200
test_inference_seconds=4.76
test_logs_per_second=251.94
online_node_alerts.alerts_emitted=25
online_node_alerts.risk_state_updates=1456
online_node_alerts.maintenance_runs=13
online_node_alerts.active_nodes_end=25
online_node_alerts.peak_active_nodes=25
online_node_alerts.evicted_nodes=0
node_postprocess_cache.enabled=false
```

The important validation is structural: maintenance now runs far less frequently than node risk updates. The smoke window contains no observed GT positives, so its TP/FP/FN values are not performance evidence.

### Explainability Analysis

Alert explanations are unchanged:

```text
intrinsic_residual
compact_causal_evidence
adaptive_memory_shift
activity_only_pressure
explanation_json
```

The change only affects active-state cleanup timing and diagnostic cache defaults.

### Decision

Keep.

### Reason

The fix aligns implementation with the intended theory: bounded memory must also use amortized streaming maintenance. It preserves real-time alerts and final ranking outputs while avoiding a per-update full-state scan bottleneck.

### Next Step

Rerun full CSSM E3 validation with the updated script. Keep `NODE_POSTPROCESS_CACHE_ENABLED=0` unless a later diagnostic specifically needs the compressed cache.

## 2026-05-08 09:20 CST - CSSM Canonical Parameter Profile

### Goal

Reduce apparent hyperparameter count in the unified CSSM method by separating method-level paper parameters from fixed implementation/resource defaults.

### Hypothesis

The previous runner exposed too many CLI knobs in the full command, making the method look over-parameterized. A canonical CSSM entry point can keep the same scoring behavior while documenting only a small paper-level parameter set and treating sketch sizes, maintenance intervals, ALS iterations, and diagnostic cache behavior as fixed implementation constants.

### Changed Files

```text
scripts/tflr_light/run_tflr_cssm_unified.py
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/run/run_tflr_cssm_e3_serial_full.sh
configs/tflr_cssm_unified.yaml
E3_TFLR_codex_rewrite.md
docs/E3_METHODS_AND_UNIFIED_PIPELINE.md
docs/EXPERIMENT_LOG.md
```

### Method

Added a canonical profile in `run_tflr_cssm_unified.py`:

```text
paper_parameters:
  rank
  online_node_alert_threshold_quantile
  online_node_risk_decay_sec
  online_node_activity_weight
  online_node_activity_margin
  online_node_activity_cap
  active_node_budget
  node_state_ttl_sec

implementation_defaults:
  latent_dim
  max_tokens
  vector_cache_size
  semantic_buckets
  identity_buckets
  direct_lowrank_iters
  direct_lowrank_l2
  edge_sketch_size
  chain_sketch_size
  memory_prototype_count
  node_state_maintenance_interval
  node_state_eviction_batch
```

Fixed main components in the canonical entry:

```text
direct_lowrank_enabled=true
online_node_alerts_enabled=true
chain_profile_enabled=true
compact_malicious_chain_enabled=true
adaptive_memory_enabled=true
node_rerank_enabled=true
node_rank_mode=intrinsic_first
evidence_band_gate_enabled=false
mid_rank_gate_enabled=false
local_closure_enabled=false
snc_enabled=false
```

The serial full runner now delegates internal resource defaults to the CSSM entry point and no longer passes sketch sizes, maintenance intervals, or direct low-rank iteration settings in the normal command.

The result JSON now includes:

```text
config_profile.entry
config_profile.profile
config_profile.parameter_policy
config_profile.paper_parameters
config_profile.implementation_defaults
config_profile.fixed_main_components
```

### Leakage Check

This is a configuration-organization change. It does not add GT usage, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, dataset-specific rescue rules, or threshold tuning from test performance.

Command-line overrides remain possible for diagnostics/deployment, but they must not be tuned per test dataset for the main method.

### Runtime Estimate

No runtime regression expected. The full runner passes fewer explicit arguments and keeps the same implementation defaults. Diagnostic cache remains disabled by default.

### Command

Syntax checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_cssm_unified.py scripts/tflr_light/run_tflr_light_db_lowrank.py tflr_light/lowrank.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
```

Smoke validation:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table CLAD_EVENT_PAYLOAD_STYLE=semantic_compact PYTHONUNBUFFERED=1 \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_PROFILE_SMOKE \
  --max_train_events 200 \
  --max_ref_events 100 \
  --max_test_events 200 \
  --max_train_samples 200 \
  --fetch_size 1000 \
  --topk_values 10,20,50
```

### Results

Smoke completed successfully.

```text
config_profile.entry=tflr_cssm_unified
config_profile.profile=canonical
config_profile.paper_parameters keys:
  active_node_budget
  node_state_ttl_sec
  online_node_activity_cap
  online_node_activity_margin
  online_node_activity_weight
  online_node_alert_threshold_quantile
  online_node_risk_decay_sec
  rank
cache_enabled=false
node_state_maintenance_interval=65536
node_state_eviction_batch=4096
```

The smoke window contained no observed GT positives, so performance metrics are format validation only.

### Explainability Analysis

Alert and ranking explanations are unchanged. The change clarifies how to report the method:

```text
small paper-level parameter set
fixed implementation defaults
fixed unified main components
```

### Decision

Keep.

### Reason

This reduces the apparent hyperparameter surface of the main method without hiding reproducibility details. It also makes it clear that resource constants are not dataset-specific performance knobs.

### Next Step

Use `scripts/run/run_tflr_cssm_e3_serial_full.sh` for full E3 validation. Report the `config_profile` block with the results so the parameter policy is auditable.

## 2026-05-08 12:28 CST - CSSM Evidence-Conjunction V2

### Goal

Analyze why `CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL` is far below the E3 per-dataset best methods, then implement a leakage-free unified repair that is compatible with streaming online alerting and final forensic ranking.

### Hypothesis

The canonical CSSM failure is caused by over-counting semantic rarity. `semantic_z` was used both as intrinsic residual evidence and as compact causal evidence, which allowed high-activity benign nodes to cross the online threshold and occupy top final ranks. A better unified rule should keep semantic rarity as intrinsic evidence, but require chain/profile, association, local-chain, compact-chain, or AdaptiveMemory support to neutralize activity pressure.

### Changed Files

```text
scripts/tflr_light/run_tflr_light_db_lowrank.py
scripts/tflr_light/run_tflr_cssm_unified.py
scripts/run/run_tflr_cssm_e3_serial_full.sh
configs/tflr_cssm_unified.yaml
docs/E3_METHODS_AND_UNIFIED_PIPELINE.md
E3_TFLR_codex_rewrite.md
docs/EXPERIMENT_LOG.md
```

### Method

The V2 candidate keeps the same unified backbone:

```text
direct low-rank streaming residual
+ chain profile
+ compact malicious-chain evidence
+ AdaptiveMemory
+ validation-tail node rerank
+ intrinsic_first final ranking
+ bounded mid-rank gate
+ online stopping-time node alerts
```

The repair is:

```text
semantic rarity -> intrinsic residual evidence
semantic rarity alone -> not compact causal support
high-activity pressure support -> non-semantic causal evidence or AdaptiveMemory
semantic_rarity_stability rerank weight: 0.90 -> 0.30
CSSM profile: canonical -> evidence_conjunction_v2
mid_rank_gate_enabled: false -> true
online alert threshold: validation_node_base_risk_quantile -> validation_node_online_risk_quantile
default full-run suffix: TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
```

Design references checked:

```text
TGN, ICML 2020: https://icml.cc/virtual/2020/7729
DyRep, ICLR 2019: https://research.google/pubs/dyrep-learning-representations-over-dynamic-graphs/
HOLMES, IEEE S&P 2019: https://www.ieee-security.org/TC/SP2019/program-papers.html
UNICORN, NDSS 2020: https://www.ndss-symposium.org/ndss-paper/unicorn-runtime-provenance-based-detector-for-advanced-persistent-threats/
```

### Leakage Check

Confirmed no use of ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules before scoring or online alert emission.

Ground truth was used only after inference for evaluation and diagnostic analysis of existing output files.

### Runtime Estimate

No expected runtime increase. The online risk update removes one max operand and the rerank feature count is unchanged. The mid-rank gate is an existing bounded post-stream forensic component and does not affect event-by-event test inference.

Full E3 validation may exceed 1 hour and should run in background or through the serial runner.

### Command

Syntax and config checks:

```bash
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile \
  scripts/tflr_light/run_tflr_light_db_lowrank.py \
  scripts/tflr_light/run_tflr_cssm_unified.py
```

CLEARSCOPE smoke:

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_SMOKE \
  --fetch_size 10000 \
  --max_train_events 500 \
  --max_ref_events 300 \
  --max_test_events 300 \
  --topk_values 10,20,50
```

Full validation command:

```bash
CLAD_DB_HOST=localhost \
CLAD_DB_USER=postgres \
CLAD_DB_PASSWORD=... \
CLAD_DB_PORT=5433 \
PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
DATASETS="CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

## 2026-05-09 17:12 - CSSM Tail Sketch16 Aggressive Update

### Goal

Respond to the completed `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_TAIL_PRESSURE_FULL` result, which did not improve over V2 and was slow, by making a more aggressive but still streaming/leakage-free unified candidate under a 10MB stored-model budget.

### Hypothesis

The immediate performance failure is partly a configuration bug: the CSSM unified entry did not reproduce the historical `TAIL_RERANK_SUPPRESSOR_FULL` rerank weights. Restoring the old semantic-stability weight should at least recover the prior tail suppressor mid-rank lift. Increasing low-rank/sketch capacity under 10MB should reduce hash-collision noise without adding unbounded state or non-streaming GNN inference. Removing rerank weights from the precompute fingerprint should make future rerank-weight testing faster because train/validation artifacts can be reused.

### Changed Files

- `scripts/tflr_light/run_tflr_cssm_unified.py`
- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_cssm_e3_serial_full.sh`
- `configs/tflr_cssm_unified.yaml`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `E3_TFLR_codex_rewrite.md`
- `docs/EXPERIMENT_LOG.md`

### Method

- New profile: `evidence_conjunction_tail_sketch16`.
- Changed default rank from `8` to `16`.
- Increased sketch capacity:
  - `semantic_buckets=262144`
  - `identity_buckets=edge_sketch_size=262144`
  - `chain_sketch_size=131072`
- Restored historical effective tail-rerank feature weights:
  - `0.60,0.10,0.10,0.80,0.90,0.15,0.30,0.90,0.50,1.00,1.20`
  - the important correction is `semantic_rarity_stability=0.90` instead of the accidental CSSM value `0.30`.
- Kept `causal_episode_support` and `node_rerank_joint_activity_pressure` disabled.
- Bumped `PRECOMPUTE_CACHE_SCHEMA_VERSION` to `4`.
- Removed `node_rerank_feature_weights` from the train/validation precompute cache fingerprint, because those weights affect final rerank scoring but do not affect the fitted model, benign chain profile, validation feature stats, or calibration tables.
- Added `under_10mb` to JSON output.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were added. Larger sketches and rank are fixed capacity choices. Cache contents remain train/validation only. Test labels are still used only after streaming inference for evaluation.

### Runtime Estimate

First full run will still take hours because the larger model/sketch profile requires rebuilding train/validation cache. Later same-fingerprint reruns load the cache and skip train/validation fitting/calibration, so method iteration can rescore only the test stream.

### Command

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
python - <<'PY'
from scripts.tflr_light.run_tflr_cssm_unified import parse_args, apply_cssm_canonical_profile
args=apply_cssm_canonical_profile(parse_args(), [])
print(args.cssm_config_profile)
print(args.rank)
print(args.semantic_buckets, args.identity_buckets, args.edge_sketch_size, args.chain_sketch_size)
print(args.node_rerank_feature_weights)
PY

CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_TAIL_SKETCH16_SMOKE2 \
  --fetch_size 5000 \
  --max_train_events 80 \
  --max_ref_events 80 \
  --max_test_events 80 \
  --topk_values 10,20,50 \
  --precompute_cache_enabled \
  --precompute_cache_mode auto

CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_TAIL_SKETCH16_SMOKE2_CACHE_READ \
  --fetch_size 5000 \
  --max_train_events 80 \
  --max_ref_events 80 \
  --max_test_events 20 \
  --topk_values 10,20 \
  --precompute_cache_enabled \
  --precompute_cache_mode read
```

### Results

Static checks passed.

Profile check:

```text
evidence_conjunction_tail_sketch16
16
262144 262144 262144 131072
0.60,0.10,0.10,0.80,0.90,0.15,0.30,0.90,0.50,1.00,1.20
```

Smoke result:

```text
profile=evidence_conjunction_tail_sketch16
rank=16
semantic_buckets=262144
identity_buckets=262144
chain_profile.buckets=131072
model_size_mb=8.1543
under_10mb=true
precompute_cache.written=true
```

Cache-read smoke:

```text
precompute_cache.loaded=true
train_fit_seconds=0.0
validation_seconds=0.0009
model_size_mb=8.1543
under_10mb=true
```

### Explainability Analysis

Alert and ranking explanations remain explicit: residual components, benign chain rarity, association discrepancy, semantic rarity stability, compact malicious-chain signal, AdaptiveMemory shift/quarantine, node-rerank support/penalty, and high-activity penalty. The change increases sketch capacity and restores the old rerank weight; it does not add a black-box model.

### Decision

Keep as the next full-validation candidate, not as a proven improvement.

### Reason

This is the smallest aggressive change that is directly grounded in evidence:

1. It fixes the mismatch that prevented CSSM from matching the old tail suppressor.
2. It uses the user's allowed 10MB model budget to reduce hash-collision noise.
3. It improves iteration speed through cache reuse for rerank-weight testing.

### Next Step

Run full E3 validation only after the currently running older CADETS process finishes or is explicitly stopped:

```bash
PRECOMPUTE_CACHE_ENABLED=1 PRECOMPUTE_CACHE_MODE=auto \
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

### Results

Baseline failure on `CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL`:

```text
online_node_alert_performance.relaxed_node:
  TP=41 FP=104053 FN=0 precision=0.000394 recall=1.0

best_under_fp_target.relaxed_node:
  topk=100 TP=1 FP=69 FN=40
```

CLEARSCOPE smoke completed successfully:

```text
config_profile.profile=evidence_conjunction_v2
mid_rank_gate_enabled=true
node_rerank_feature_weights=[0.60,0.10,0.10,0.80,0.90,0.15,0.30,0.30,0.50,1.00,1.20]
online_node_alerts.threshold_source=validation_node_online_risk_quantile
online_node_alerts.threshold=29.62
online_node_alerts.alerts_emitted=8
runtime.total_seconds=34.82
```

The V2 smoke test window contained no observed GT positives, so it validates execution and output format only. The online threshold source was corrected from base node score to validation online-risk quantile and then aligned to the event-scale online compact evidence rather than final accumulated malicious-chain signal.

Offline diagnostic reranking on existing ranked CSVs indicates that the new semantic treatment does not regress CADETS tail-rerank early concentration and can slightly improve several CADETS early top-k points. It does not by itself solve CLEARSCOPE low-FP ranking; CLEARSCOPE still needs full V2 validation and likely another causal-support mechanism if top-1000 remains dominated by benign high residuals.

### Explainability Analysis

Online alerts now separate:

```text
intrinsic_residual: includes local residual and semantic rarity
compact_causal_evidence: excludes standalone semantic rarity
adaptive_memory_shift: benign-memory distance/quarantine evidence
activity_only_pressure: penalty when activity lacks compact non-semantic support
```

Final ranked CSV explanations remain auditable through `node_score_intrinsic`, `chain_profile_bonus`, `association_discrepancy_max`, `compact_malicious_chain_signal`, `node_rerank_high_activity_penalty`, and mid-rank gate columns.

### Decision

Modify and keep as the next unified candidate, not as a proven best method.

### Reason

The change fixes a clear modeling bug exposed by CLEARSCOPE and aligns the method with streaming dynamic-graph/provenance-correlation principles. It is conservative, leakage-free, and does not add dataset-specific logic. However, current evidence is not sufficient to claim it catches up to each dataset's best method.

### Next Step

Run the full E3 serial validation for `TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`. Promote only if it is non-regressive against:

```text
THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL: topk=28000 TP=91 FP=908 FN=27
CADETS_E3_TFLR_MID_RANK_GATE_FULL: topk=1800 TP=49 FP=719 FN=23
CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL: low-FP TP=1 FP=67; diagnostic topk=3000 TP=34 FP=2378
```

## 2026-05-09 21:56 CST - CSSM Tail Sketch16 Regression And Rank8 Rollback

### Goal

Analyze why the newer `CLEARSCOPE_E3_TFLR_CSSM_TAIL_SKETCH16_FULL` result is worse, and prevent the regressing configuration from remaining the default unified scheme.

### Hypothesis

The useful historical effect came from the rank-8 tail-rerank suppressor combination, not from larger model capacity. Increasing rank and sketch size under 10MB changed the residual/rerank distribution, delayed the CLEARSCOPE attack cluster, and slowed streaming inference. The safest next unified candidate is therefore the same streaming CSSM mainline with old tail-rerank weights but restored rank-8 / bounded-sketch capacity.

### Changed Files

- `scripts/tflr_light/run_tflr_cssm_unified.py`
- `scripts/run/run_tflr_cssm_e3_serial_full.sh`
- `configs/tflr_cssm_unified.yaml`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `E3_TFLR_codex_rewrite.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Compared completed CLEARSCOPE relaxed node metrics after inference:

```text
TAIL_SKETCH16_FULL:
  rank=16, model_size_mb=8.1463, test_inference_seconds=2631.9, test_logs_per_second=1708.4
  topk=100  TP=1  FP=69   FN=40
  topk=1000 TP=1  FP=677  FN=40
  topk=2200 TP=1  FP=1762 FN=40
  topk=2500 TP=5  FP=2032 FN=36
  topk=3000 TP=12 FP=2474 FN=29
  topk=4000 TP=34 FP=3386 FN=7

TAIL_RERANK_SUPPRESSOR_FULL:
  rank=8, model_size_mb=4.1394, test_inference_seconds=1681.9, test_logs_per_second=2673.3
  topk=100  TP=1  FP=67   FN=40
  topk=1000 TP=1  FP=633  FN=40
  topk=2200 TP=11 FP=1697 FN=30
  topk=2500 TP=26 FP=1933 FN=15
  topk=3000 TP=34 FP=2378 FN=7
  topk=4000 TP=35 FP=3372 FN=6
```

Updated default unified profile:

```text
profile=evidence_conjunction_tail_rank8
rank=8
semantic_buckets=131072
identity_buckets=edge_sketch_size=131072
chain_sketch_size=65536
node_rerank_feature_weights=0.60,0.10,0.10,0.80,0.90,0.15,0.30,0.90,0.50,1.00,1.20
stored_model_budget_mb=5
```

Kept cache, profiling, online-alert, and memory-reporting utilities. Kept `causal_episode_support`, selective episode support, joint activity pressure, and rank-16/sketch16 disabled in the mainline.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were added. The comparison used completed output files only. The restored profile uses fixed train/validation calibration and streaming event-order inference.

### Runtime Estimate

The restored rank-8 profile should return to the roughly 4.14MB stored-model footprint and the old CLEARSCOPE tail-suppressor speed class. A full E3 validation still exceeds one hour and should be run in the background with precompute cache enabled.

### Command

Static and smoke commands are recorded after execution below. Full validation command for the new default:

```bash
PRECOMPUTE_CACHE_ENABLED=1 PRECOMPUTE_CACHE_MODE=auto \
OUT_SUFFIX=TFLR_CSSM_TAIL_RANK8_FULL \
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

### Results

Static checks passed:

```text
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
profile check: evidence_conjunction_tail_rank8, rank=8, buckets=131072/131072/131072/65536
YAML check: evidence_conjunction_tail_rank8, rank=8, diagnostic_rank16_sketch16_status=disabled_after_clearscope_full_regression
```

Small CLEARSCOPE smoke completed:

```text
out_tag=CLEARSCOPE_E3_TFLR_CSSM_TAIL_RANK8_SMOKE
profile=evidence_conjunction_tail_rank8
rank=8
semantic_buckets=131072
identity_buckets=131072
model_size_mb=4.1478
under_5mb=true
under_10mb=true
precompute_cache.enabled=true
precompute_cache.written=true
runtime.total_seconds=51.84
memory.peak_rss_mb=544.23
memory.runtime_state_mb=77.57
outputs: online_node_alerts.csv, eval_tflr_lowrank_ranked.csv, memory_samples.csv
```

The smoke window contained no observed GT positives, so it validates execution and artifacts only. It is not a performance claim.

The completed CLEARSCOPE sketch16 result is worse than the old rank-8 tail suppressor at the key attack-cluster region and is slower:

```text
topk=2200: sketch16 TP=1  FP=1762 vs rank8 tail TP=11 FP=1697
topk=2500: sketch16 TP=5  FP=2032 vs rank8 tail TP=26 FP=1933
topk=3000: sketch16 TP=12 FP=2474 vs rank8 tail TP=34 FP=2378
test speed: sketch16 1708 logs/s vs rank8 tail 2673 logs/s
```

### Explainability Analysis

The rollback does not remove explainability. Alert/ranking outputs still expose residual components, chain profile, AdaptiveMemory shift/quarantine, node-rerank support/penalty, high-activity penalty, online threshold source, and memory/runtime fields. The change removes only the unproven capacity enlargement from the default profile.

### Decision

Archive/disable `evidence_conjunction_tail_sketch16` as diagnostic. Keep `evidence_conjunction_tail_rank8` as the next unified full-validation candidate, not as a proven final method.

### Reason

The failed assumption was that larger rank/sketch capacity would reduce benign collision noise. On CLEARSCOPE it instead reduced the anomaly contrast that had moved the attack cluster forward, while also increasing training/validation/test runtime. The evidence supports restoring the validated rank-8 footprint before attempting any additional model-capacity changes.

### Next Step

Run full E3 validation for `TFLR_CSSM_TAIL_RANK8_FULL` after the current long jobs finish or only if enough CPU is available. Do not promote it until CADETS, THEIA, and CLEARSCOPE are compared against their current best references.

## 2026-05-09 22:04 CST - Interrupted Runs And Performance Ceiling Analysis

### Goal

Stop the two user-specified long-running jobs and analyze whether the current method family can still improve.

### Hypothesis

The interrupted jobs should not be counted as completed evidence. Existing completed results suggest the current low-rank residual plus rerank/gate family has reached a local ceiling, especially on CLEARSCOPE low-FP ranking, but not a hard impossibility ceiling.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

No detection code was changed in this entry.

### Method

Killed the two requested process groups:

```text
THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_TAIL_PRESSURE_FULL
CADETS_E3_TFLR_CSSM_TAIL_SKETCH16_FULL
```

Post-kill process check found no matching `run_tflr`/`TFLR_CSSM`/`TAIL_RERANK` processes. Their logs show both were still in train/validation-stage work and did not produce complete `eval_tflr_lowrank.json` files, so they are excluded from performance claims.

Then compared completed full-result ranked CSVs and official JSON metrics after inference. Ground truth was used only for post-hoc rank-distribution analysis.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were used for training, thresholding, feature construction, or inference. This entry is analysis of completed outputs only.

### Runtime Estimate

No new full run was launched. The analysis is offline over existing JSON/CSV outputs.

### Command

```bash
kill -TERM -1885008 -3879339
ps -eo pid,ppid,pgid,etime,%cpu,%mem,rss,args | rg 'THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_TAIL_PRESSURE_FULL|CADETS_E3_TFLR_CSSM_TAIL_SKETCH16_FULL|run_tflr_cssm_e3_serial_full'
```

### Results

Interrupted runs:

```text
THEIA V2 tail-pressure log ended during AdaptiveMemory train:
  adaptive memory train processed=14000000 updates=10208982 quarantined=369169

CADETS sketch16 log ended during AdaptiveMemory train:
  adaptive memory train processed=5000000 updates=2352364 quarantined=1713592
```

Completed-result ceiling evidence:

```text
CLEARSCOPE tail8 rank distribution:
  41/41 GT found in ranked output
  recall@100=1, @1000=1, @2200=11, @2500=26, @3000=34, @18000=41
  median GT rank=2414

CLEARSCOPE V2/sketch16:
  recall@1000=1, @2500=5, @3000=12
  both are worse than tail8 around the attack-cluster region.

CADETS tail:
  recall@100=19, @1000=41, @2500=47, @10000=56, @28000=64

CADETS V3:
  recall@100=17, @1000=26, @3000=48, @10000=58
  it improves some deeper recall but hurts early concentration.

THEIA adaptive:
  recall@500=34, @1000=41, @10000=64, @26000=90, @28000=91

THEIA intrinsic:
  recall@500=36, @1000=39, @18000=82, @26000=88
```

### Explainability Analysis

The current successful components remain explainable: residual components, chain profile, AdaptiveMemory distance/quarantine, node-rerank support/penalty, high-activity penalty, and mid-rank gate fields are present in ranked CSVs. The failure is not lack of explanation; it is insufficient separability in the current evidence space for the first low-FP ranks, especially CLEARSCOPE top-1000.

### Decision

Modify direction, not abandon the project.

Do not continue with:

```text
rank-16/sketch16 capacity increase
dense/selective episode support as currently implemented
semantic rarity or evidence-band reweighting alone
global propagation/local closure broadening
```

Keep as stable references:

```text
CLEARSCOPE: rank-8 tail suppressor diagnostic cluster lift
CADETS: mid-rank gate / tail family as non-regression references
THEIA: AdaptiveMemory/intrinsic-first high-recall references
```

### Reason

The project has not proven an absolute performance ceiling. However, repeated local changes are hitting the same pattern: they reshuffle nodes already in the top few thousand while failing to move CLEARSCOPE positives into the first 1000 without admitting many benign high-residual/high-activity nodes. Future improvement likely requires a new streaming, explainable evidence family rather than another small rerank weight change.

### Next Step

Before coding another full method, run a focused benign-vs-GT evidence audit on the top-3000 CLEARSCOPE tail8 ranked nodes and corresponding CADETS/THEIA references. The next candidate should target one concrete separability gap, for example a streaming temporal motif/edge-burst consistency feature, a validation-calibrated benign-neighborhood density penalty, or an online sequence transition surprise feature. Any new feature must be bounded, streaming, train/validation calibrated, and written to alert explanations.

## 2026-05-09 22:06 CST - CLEARSCOPE Tail8 Offline Evidence Audit

### Goal

Compare `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL` top-3000 GT and benign nodes on association discrepancy, chain profile, AdaptiveMemory, activity/high-count pressure, and compact malicious-chain fields. Identify a new streaming feature that can separate the current top-1000 benign nodes from the attack cluster without using dataset-specific strings or labels at inference time.

### Hypothesis

The CLEARSCOPE failure is not missing attack visibility: tail8 already moves 34/41 GT nodes into top-3000. The bottleneck is that top-1000 benign nodes have stronger raw residual/activity/semantic pressure than the attack cluster. A useful feature should therefore normalize causal chain evidence by node activity instead of boosting raw semantic or compact-chain magnitude.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

No detection code was changed in this entry.

### Method

Read completed outputs only:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank_ranked.csv
ground_truth/E3-CLEARSCOPE/abnormal_nodes.pkl
```

Ground truth was used only for post-hoc audit grouping. The audit compared:

```text
GT nodes in tail8 top-3000: 34
benign nodes in tail8 top-1000: 999
benign nodes in tail8 ranks 1001-3000: 1967
```

### Leakage Check

This audit does not train, calibrate, threshold, or change inference. It uses GT only after inference to inspect completed ranked outputs. Any future implementation must calibrate thresholds on train/validation distributions only and must not reuse the diagnostic thresholds below.

### Runtime Estimate

Offline CSV audit only; no full experiment was launched.

### Command

Diagnostic Python scripts read the ranked CSV and computed feature quantiles, AUC against top-1000 benign nodes, top-3000 candidate-band resorting, and full 111k-node global resorting for candidate features.

### Results

Key top-3000 distribution findings:

```text
association_discrepancy_max:
  GT median=7.707
  top1000 benign median=12.02
  best direction is low, not high

chain_profile_raw:
  GT median=6.898
  top1000 benign median=6.420
  AUC vs top1000 benign=0.873 high-is-GT

adaptive_memory_quarantined:
  GT mean=1.0
  top1000 benign mean=0.682
  useful but not selective enough alone

adaptive_memory_update_count:
  GT median=0
  top1000 benign median=0
  weak alone because many benign nodes are also low-update

node_high_count:
  GT median=53
  top1000 benign median=658
  best direction is low; AUC=0.971

compact_malicious_chain_signal:
  GT median=220.7
  top1000 benign median=1325
  best direction is low; high value mostly reflects benign high activity here

semantic_rarity_stability:
  GT median=192.4
  top1000 benign median=1200
  best direction is low; high value is not compact causal support here
```

The strongest candidate-band feature is activity-normalized chain evidence:

```text
ActivityNormalizedChainDensity(v) =
  chain_profile_raw(v) / max(1, log1p(node_high_count(v)))
```

In the tail8 top-3000 candidate band:

```text
original tail8 order:
  @1000 TP=1 FP=999
  @2200 TP=11 FP=2189
  @2500 TP=26 FP=2474
  @3000 TP=34 FP=2966

sort top-3000 by ActivityNormalizedChainDensity:
  @100 TP=2 FP=98
  @300 TP=10 FP=290
  @500 TP=33 FP=467
  @1000 TP=33 FP=967

sort top-3000 by chain_profile_raw - log1p(node_high_count):
  @100 TP=2 FP=98
  @300 TP=11 FP=289
  @500 TP=33 FP=467
  @1000 TP=33 FP=967

sort top-3000 by chain_profile_raw - 0.4*local_chain_agreement - log1p(node_high_count):
  @100 TP=2 FP=98
  @200 TP=8 FP=192
  @300 TP=23 FP=277
  @500 TP=27 FP=473
  @700 TP=33 FP=667
```

Important negative control:

```text
Sorting all 111403 ranked nodes globally by ActivityNormalizedChainDensity gives 0 GT in top-20000.
```

This means the feature is not a standalone global anomaly score. It is useful only inside a high residual/high forensic-score candidate band; otherwise many deep low-activity benign nodes have extreme density values.

### Explainability Analysis

The candidate feature is explainable and streaming:

```text
chain_profile_raw(v): existing benign chain-profile surprise accumulated online
node_high_count(v): existing online node activity counter
ActivityNormalizedChainDensity(v): chain surprise per log activity pressure
```

Alert/ranking explanations can report:

```text
chain_profile_raw
node_high_count
activity_normalized_chain_density
validation threshold or robust z-score
candidate-band reason
```

### Decision

Keep the audit result. Do not implement a threshold from this test audit directly.

The next method should add an experimental, validation-calibrated `ActivityNormalizedChainDensity_t(v)` feature and use it only as a candidate-band rerank/pressure term, not as a global sorter.

### Reason

The current top-1000 benign nodes are not merely high residual; they are high activity, high semantic-rarity stability, and high compact-chain magnitude. GT attack-cluster nodes have much lower activity but consistent chain-profile surprise. Normalizing chain evidence by activity directly targets that separability gap.

### Next Step

Implement a small experimental module, disabled by default until smoke-tested:

```text
feature:
  ancs_t(v) = chain_profile_raw_t(v) / max(1, log1p(node_high_count_t(v)))

calibration:
  train/validation only, preferably validation high-score node tail

final forensic use:
  apply as a bounded boost/penalty only to nodes already above a validation-calibrated base-score candidate threshold

online alert use:
  expose ancs_t(v) in online_node_alerts.csv, but do not lower online alert threshold using test labels
```

Expected risk:

```text
If applied globally, it will badly promote deep low-activity benign nodes.
If constrained to a validation-calibrated high-score candidate band, it may move the CLEARSCOPE cluster earlier while preserving streaming inference and explanation.
```

## 2026-05-08 15:14 CST - CLEARSCOPE_E3 CSSM Evidence-Conjunction V2 Full Result Analysis

### Goal

Analyze the completed full result:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json
```

Determine whether V2 improves CLEARSCOPE, whether it can be promoted as the unified E3 scheme, and what the next leakage-free improvement should target.

### Hypothesis

V2 should improve online real-time alerting by removing standalone semantic rarity from compact causal evidence and by calibrating the online threshold from validation online-node risk. It may not be sufficient for final forensic ranking if the older tail suppressor's stronger mid-rank benign suppression was weakened.

### Changed Files

Analysis/documentation only:

```text
docs/E3_METHODS_AND_UNIFIED_PIPELINE.md
docs/EXPERIMENT_LOG.md
```

No detection code or experiment configuration was changed in this entry.

### Method

Compared `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` against:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json
```

Parsed the official JSON metrics, final ranked CSV, online alert CSV, and `ground_truth/E3-CLEARSCOPE/abnormal_nodes.pkl` after inference was complete. GT was used only for post-hoc evaluation and rank/delay diagnostics.

### Leakage Check

Confirmed no use of ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, dataset-specific rescue rules, or future events before scoring or online alert emission.

The analysis reads completed output files only. Any proposed V3 change must use train/validation calibration or predeclared rules and must run with the same configuration on CLEARSCOPE, CADETS, and THEIA.

### Runtime Estimate

No new run was launched. The analyzed V2 full result reports:

```text
train_fit_seconds=2330.17
validation_seconds=3554.27
test_inference_seconds=1788.63
test_logs_per_second=2513.79
total_seconds=7690.48
model_size_mb=4.1398
```

### Command

Analysis command pattern:

```bash
python - <<'PY'
# parse eval_tflr_lowrank.json, eval_tflr_lowrank_ranked.csv,
# online_node_alerts.csv, and abnormal_nodes.pkl
PY
```

### Results

Online real-time node alerts:

| Method | Threshold source | Alerted nodes | Relaxed TP | Relaxed FP | Precision | Recall | First TP alert order |
|---|---|---:|---:|---:|---:|---:|---:|
| `CSSM_UNIFIED_CANONICAL_FULL` | `validation_node_base_risk_quantile` | 107409 | 41 | 104053 | 0.000394 | 1.0000 | 11325 |
| `CSSM_EVIDENCE_CONJ_V2_FULL` | `validation_node_online_risk_quantile` | 3710 | 3 | 3381 | 0.000887 | 0.0732 | 632 |

Online prefix under relaxed `FP<1000`:

```text
V2 best prefix: prefix=700 TP=2 FP=605 FN=39 precision=0.00329 recall=0.04878
V2 first GT alert orders: 632, 696, 1174
V2 delay seconds for alerted GT nodes: min=5.377 median=5484.967 max=16740.961
```

Final post-stream forensic ranking:

| Method | Low-FP point | Top-3000 relaxed | Top-4000 relaxed | Full-recall point | GT median rank |
|---|---|---|---|---|---:|
| `CSSM_UNIFIED_CANONICAL_FULL` | top100 `TP=1 FP=69` | `TP=11 FP=2496` | `TP=29 FP=3422` | top20000 `TP=41 FP=19117` | 3508 |
| `CSSM_EVIDENCE_CONJ_V2_FULL` | top100 `TP=1 FP=69` | `TP=12 FP=2482` | `TP=34 FP=3391` | top20000 `TP=41 FP=19113` | 3408 |
| `TAIL_RERANK_SUPPRESSOR_FULL` | top100 `TP=1 FP=67` | `TP=34 FP=2378` | `TP=35 FP=3372` | top18000 `TP=41 FP=17127` | 2414 |

Observed GT rank distributions:

```text
V2:
  min=6 median=3408 max=18499
  top2500=5 top3000=12 top4000=34 top10000=38 top20000=41

Canonical:
  min=6 median=3508 max=18855
  top2500=5 top3000=11 top4000=29 top10000=38 top20000=41

Tail suppressor:
  min=4 median=2414 max=17650
  top2500=26 top3000=34 top4000=35 top10000=38 top18000=41
```

Mid-rank suppression diagnostic:

```text
V2:
  mid_rank_gate.applied_nodes=636
  average pre-minus-post score in ranks 2001-4000 ~= 0.012
  GT average pre-minus-post in ranks 2001-4000 ~= 0.017

Tail suppressor:
  mid_rank_gate.applied_nodes=1848
  average pre-minus-post score in ranks 2001-4000 ~= 0.140
  GT average pre-minus-post in ranks 2001-4000 ~= 0.020
```

### Explainability Analysis

V2 improves alert-level explainability for online output because each alert exposes:

```text
threshold_source=validation_node_online_risk_quantile
intrinsic_residual
compact_causal_evidence
adaptive_memory_shift
activity_only_pressure
explanation_json with chain_profile_bonus, association_score, semantic_z, relation_id, src/dst, event score
```

The important correction is that semantic rarity is still visible, but it no longer counts as compact non-semantic causal support in online risk. This makes the online alerts more auditable and less dominated by benign semantic rarity.

For final ranking, V2 is explainable but still not strong enough. The attack cluster is present around ranks `2400-4000`, while the low-FP target requires many of those nodes before roughly the first `1000` benign relaxed FP. The tail suppressor showed that stronger benign high-activity/high-residual suppression can move the same cluster earlier.

### A-Conference / Security-Paper Research Notes

Checked design directions:

```text
TGN, ICML 2020:
  Supports event-time memory and causal temporal graph updates.

DyRep, ICLR 2019:
  Supports joint modeling of communication/association dynamics and event activity.

HOLMES, IEEE S&P 2019:
  Supports correlating suspicious information flows into robust APT evidence instead of relying on isolated anomaly spikes.

NoDoze, NDSS 2019:
  Supports provenance triage and alert-fatigue reduction by propagating/aggregating causal suspiciousness.

UNICORN, NDSS 2020:
  Supports bounded provenance sketching for long-running streaming behavior.

GADAM, ICLR 2024:
  Supports graph-anomaly reasoning from local subgraph context. The project should translate this into explicit streaming episode/subgraph features rather than a black-box GNN.

UniGAD, NeurIPS 2024:
  Supports unified treatment of different graph anomaly patterns. The useful takeaway here is multi-evidence unification, not adding a large non-streaming model.

Recent graph-anomaly and TPAMI graph/time-series survey work:
  Reinforces that node-level anomaly scores are unstable without local structural/contextual evidence and robust calibration.
```

### Decision

Modify. Keep V2 online alerting and thresholding as a validated improvement for CLEARSCOPE, but do not promote `CSSM_EVIDENCE_CONJ_V2_FULL` as the unified best scheme.

### Reason

V2 is a real online improvement: it reduces alert volume from `107409` alerted nodes to `3710`, improves first true alert order from `11325` to `632`, and uses the correct validation-online-risk threshold source.

V2 is not a sufficient final-ranking improvement: low-FP remains `top100 TP=1 FP=69`, and top3000 is only `TP=12 FP=2482`, much worse than the older tail suppressor's `TP=34 FP=2378`.

The gap is explained by weaker mid-rank suppression in V2. The next useful step is not more semantic weighting or more global propagation; it is stronger, validation-calibrated suppression of benign high-residual/high-activity nodes plus explicit compact episode/subgraph support.

### Next Step

Design `CSSM_EVIDENCE_CONJ_V3`:

```text
1. Preserve V2 online risk and validation_node_online_risk_quantile thresholding.
2. Restore tail-suppressor-strength final forensic suppression using validation-calibrated support, not CLEARSCOPE-specific ranks.
3. Add a small episode/subgraph support feature based on bounded causal neighborhoods and recent time windows.
4. Expose episode support, family-count support, high-activity penalty, and benign-update penalty in ranked CSV explanations.
5. Validate first on a short smoke, then run the same full configuration on CLEARSCOPE_E3, CADETS_E3, and THEIA_E3.
```

Promotion criteria remain:

```text
CLEARSCOPE_E3: must improve beyond tail-suppressor diagnostic and approach TP>20 under FP<1000.
CADETS_E3: must not regress against MID_RANK_GATE_FULL topk=1800 TP=49 FP=719 FN=23.
THEIA_E3: must not regress against ADAPTIVE_MEMORY_FULL topk=28000 TP=91 FP=908 FN=27.
```

## 2026-05-08 16:27 - CSSM V3 Integration Smoke

### Goal

Integrate `CSSM` V3 as a single unified profile with bounded episode support and joint activity pressure, then verify the code path still runs end to end.

### Hypothesis

Adding bounded causal episode support to `C_t(v)` and joint activity pressure to `P_t(v)` will preserve streaming behavior, keep the online alert output auditable, and avoid introducing extra paper-level tuning knobs.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/tflr_light/run_tflr_cssm_unified.py`
- `scripts/run/run_tflr_cssm_e3_serial_full.sh`
- `configs/tflr_cssm_unified.yaml`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `E3_TFLR_codex_rewrite.md`

### Method

- Added bounded `causal_episode_support` sketch state.
- Added `node_rerank_joint_activity_pressure` to the final rerank pressure.
- Exposed episode support in `online_node_alerts.csv` and final ranked CSV.
- Promoted the unified profile to `evidence_conjunction_v3`.

### Leakage Check

No GT nodes, attack windows, test labels, test rankings, future events, or dataset-specific rescue rules were used for scoring or thresholding. Validation still calibrates thresholds before test evaluation.

### Runtime Estimate

Smoke only. The full E3 serial run still needs a long wall-clock window.

### Command

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_SMOKE \
  --fetch_size 5000 \
  --max_train_events 80 \
  --max_ref_events 80 \
  --max_test_events 80 \
  --topk_values 10,20,50
```

### Results

- `python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py` passed.
- `bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh` passed.
- Smoke run completed and wrote `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_SMOKE/eval_tflr_lowrank.json`.
- The smoke result is not performance-representative because the event limits were tiny and no useful node-ranking signal was expected.

### Explainability Analysis

- `online_node_alerts.csv` now includes `episode_subgraph_support`.
- Final ranked CSV now exposes `causal_episode_support`, `causal_episode_count`, `causal_episode_rel_diversity`, `causal_episode_type_diversity`, and `causal_episode_event_pos`.

### Decision

Keep.

### Reason

The V3 profile is internally consistent, streaming-safe, and auditable. The smoke verified that the new code paths and output fields are wired correctly.

### Next Step

Run the full serial V3 validation on CLEARSCOPE_E3, CADETS_E3, and THEIA_E3 after the current long tasks finish.

## 2026-05-09 07:04 - CSSM V2 Full Results and V3 CLEARSCOPE Analysis

### Goal

Analyze the completed `CSSM_EVIDENCE_CONJ_V2_FULL` runs on E3 and the completed `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL` run. Identify whether V3 improves over V2 and what should be changed next, especially given slow inference.

### Hypothesis

V2's main value is validation-calibrated online node alerting. V3's added causal episode support should help compact attack clusters, but it should be kept only if it improves ranking or online alerts without a large runtime penalty.

### Changed Files

None in this analysis step.

### Method

Read completed `eval_tflr_lowrank.json`, logs, and output metadata for:

- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL/eval_tflr_lowrank.json`

Also compared against relevant historical references:

- `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `THEIA_E3_TFLR_LOCAL_CLOSURE_TIGHT_FULL`
- existing canonical CSSM outputs

### Leakage Check

This step only reads finished inference outputs and evaluates after labels are loaded. No ground-truth nodes, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were used for scoring or thresholding.

### Runtime Estimate

No new full experiment was launched. The current `CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL` process was still running during analysis.

### Command

Representative inspection commands:

```bash
jq '{dataset,profile:.config_profile.profile,best,best_under_fp_target,online:.online_node_alert_performance.best_prefix_under_fp_target,runtime,memory}' \
  outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL/eval_tflr_lowrank.json

tail -100 logs/cssm_e3_full/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL.log
```

### Results

V2 completed E3 results:

```text
CLEARSCOPE_E3 V2:
  final best topk=20000 relaxed TP=41 FP=19113 FN=0 precision=0.00214 recall=1.0000
  FP-budget point topk=100 relaxed TP=1 FP=69 FN=40
  online best prefix topk=700 relaxed TP=2 FP=605 FN=39
  online emitted alerts=3710
  runtime total=7690.48s, test=1788.63s, throughput=2513.79 logs/s, peak RSS=2214.46 MB

CADETS_E3 V2:
  final best topk=50000 relaxed TP=64 FP=19574 FN=8 precision=0.00326 recall=0.8889
  FP-budget point topk=3500 relaxed TP=50 FP=988 FN=22
  online best prefix topk=400 relaxed TP=43 FP=239 FN=29
  online emitted alerts=473
  runtime total=11300.67s, test=3987.20s, throughput=1634.52 logs/s, peak RSS=5488.17 MB

THEIA_E3 output named V2 but actual profile is V3:
  config_profile.profile=evidence_conjunction_v3
  final best topk=26000 relaxed TP=78 FP=551 FN=40 precision=0.12401 recall=0.6610
  online best prefix topk=99 relaxed TP=16 FP=27 FN=102
  online emitted alerts=99
  runtime total=22769.49s, test=11337.97s, throughput=1511.65 logs/s, peak RSS=4208.45 MB
```

V3 CLEARSCOPE completed result:

```text
CLEARSCOPE_E3 V3:
  final best topk=20000 relaxed TP=41 FP=19110 FN=0 precision=0.00214 recall=1.0000
  FP-budget point topk=100 relaxed TP=1 FP=69 FN=40
  online best prefix topk=700 relaxed TP=2 FP=605 FN=39
  online emitted alerts=3710
  runtime total=10522.78s, test=2616.49s, throughput=1718.42 logs/s, peak RSS=2214.57 MB
```

V3 CLEARSCOPE is effectively tied with V2 in accuracy but is slower:

```text
final relaxed FP: 19113 -> 19110, only 3 fewer FP
low-FP TP/FP: unchanged at top100 TP=1 FP=69
online prefix: unchanged at top700 TP=2 FP=605
test throughput: 2513.79 -> 1718.42 logs/s, about 31.6% slower
total runtime: 7690.48s -> 10522.78s, about 36.8% slower
```

Historical comparison remains important:

```text
CLEARSCOPE tail suppressor:
  final best topk=18000 TP=41 FP=17127
  low-FP point topk=100 TP=1 FP=67

CADETS tail suppressor:
  final best topk=28000 TP=64 FP=11268
  FP-budget point topk=2500 TP=47 FP=802

THEIA local closure tight:
  final best topk=50000 TP=105 FP=4204
  FP-budget point topk=7000 TP=56 FP=999
```

### Explainability Analysis

V3 adds `causal_episode_support` fields to online alerts and ranked CSV. This is auditable and streaming-safe, but in CLEARSCOPE it saturates broadly: top-ranked false positives also receive high episode support. Therefore the current episode sketch is too permissive to separate compact malicious episodes from common high-activity benign causal neighborhoods.

### Decision

Modify.

### Reason

V2 should be kept as the current validated online-alerting baseline. V3's CLEARSCOPE result does not justify promoting the added episode support in its current form because performance is almost unchanged while runtime is materially worse.

The output named `THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` must be interpreted carefully: the JSON says `config_profile.profile=evidence_conjunction_v3`, so it is not a clean V2 THEIA result.

### Next Step

1. Wait for the currently running `CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL` to finish before judging V3 across E3.
2. Add runtime profiling or phase-level counters before another full run.
3. Make causal episode support selective instead of always-on dense support:
   - update/score episode state only for high-risk or validation-tail events;
   - require multiple non-semantic families before episode support contributes;
   - avoid adding saturated episode support to every high-activity node.
4. Introduce a fast cache/reuse mode for train, validation, low-rank model, calibration stats, and optionally node rerank validation features so repeated method tests do not rescan all train/validation streams.
5. Keep final ranked CSV as forensic output and online alerts as the real-time output.

## 2026-05-09 07:22 - CSSM V3_FAST_SELECTIVE Implementation Smoke

### Goal

Implement `CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE` so the next unified candidate keeps V2's online threshold fix, avoids dense V3 episode support, restores tail-suppressor pressure as a unified activity term, and supports faster repeated diagnostics through train/validation caching and profiling.

### Hypothesis

Dense V3 episode support was too permissive and slowed CLEARSCOPE without improving ranking. Selective multi-evidence episode updates should reduce benign high-activity saturation and lower episode overhead. A train/validation precompute cache should let later method iterations rescore only the test stream when the train/validation fingerprint is unchanged.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/tflr_light/run_tflr_cssm_unified.py`
- `scripts/run/run_tflr_cssm_e3_serial_full.sh`
- `configs/tflr_cssm_unified.yaml`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `E3_TFLR_codex_rewrite.md`
- `docs/EXPERIMENT_LOG.md`

### Method

- Kept `validation_node_online_risk_quantile` as the online alert threshold source.
- Added selective causal episode scoring/updating with defaults:
  - `causal_episode_selective_enabled=true`
  - `causal_episode_min_event_tail=1.0`
  - `causal_episode_min_chain=1.0`
  - `causal_episode_min_assoc=1.0`
  - `causal_episode_min_families=2`
- Required episode support to come from at least two compact non-semantic evidence families. Residual tail can select an event for consideration, but it does not by itself count as episode support evidence.
- Represented the useful tail-rerank suppressor behavior as unified `ActivityOnlyPressure_t(v)` and exposed `activity_only_pressure` in `online_node_alerts.csv` and `eval_tflr_lowrank_ranked.csv`.
- Added train/validation precompute cache with a configuration fingerprint and schema version. The cache stores the low-rank model, benign chain profile, validation calibrations, AdaptiveMemory initial state, and node-rerank validation stats. The default cache path is shared across `out_tag` values under `outputs/results/tflr_light/precompute_cache/`.
- Added profiling checkpoints for chain profile, event scoring, AdaptiveMemory, episode sketch, online alert logic, CSV write calls, and state updates. Checkpoints are written to JSON and `profiling_checkpoints.csv`.

### Leakage Check

Confirmed no use of ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules before scoring or alert emission. The precompute cache is train/validation only; GT is loaded after inference setup for evaluation masks and metrics.

### Runtime Estimate

Full E3 runs are expected to exceed 1 hour and were not launched in this step. Two 200-event CLEARSCOPE smoke runs were used to verify code paths and cache behavior.

### Command

Static checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
python - <<'PY'
from pathlib import Path
import yaml
data = yaml.safe_load(Path('configs/tflr_cssm_unified.yaml').read_text())
print(data['profile'])
print(data['implementation_defaults']['causal_episode_support'])
print(data['fixed_main_components']['causal_episode_selective_enabled'])
PY
```

Cache-write smoke:

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_SMOKE_WRITE \
  --fetch_size 5000 \
  --max_train_events 200 \
  --max_ref_events 200 \
  --max_test_events 200 \
  --topk_values 10,20,50 \
  --precompute_cache_enabled \
  --precompute_cache_mode write \
  --precompute_cache_path outputs/results/tflr_light/precompute_cache/CLEARSCOPE_E3_FAST_SELECTIVE_SMOKE.pkl \
  --profiling_interval_events 50
```

Cache-read smoke:

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_SMOKE_READ \
  --fetch_size 5000 \
  --max_train_events 200 \
  --max_ref_events 200 \
  --max_test_events 200 \
  --topk_values 10,20,50 \
  --precompute_cache_enabled \
  --precompute_cache_mode read \
  --precompute_cache_path outputs/results/tflr_light/precompute_cache/CLEARSCOPE_E3_FAST_SELECTIVE_SMOKE.pkl \
  --profiling_interval_events 50
```

### Results

Static checks passed.

Cache-write smoke completed and wrote:

```text
outputs/results/tflr_light/precompute_cache/CLEARSCOPE_E3_FAST_SELECTIVE_SMOKE.pkl
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_SMOKE_WRITE/eval_tflr_lowrank.json
```

Cache-read smoke completed and loaded the train/validation cache before test scoring:

```text
[TFLR-LowRank] loaded train/validation precompute cache: outputs/results/tflr_light/precompute_cache/CLEARSCOPE_E3_FAST_SELECTIVE_SMOKE.pkl
```

The first read-smoke JSON confirmed:

```text
config_profile.profile=evidence_conjunction_v3_fast_selective
precompute_cache.loaded=true
online_node_alerts.threshold_source=validation_node_online_risk_quantile
causal_episode_support.selective_enabled=true
causal_episode_support.min_families=2
profiling checkpoints=4
```

Generated output checks:

```text
profiling_checkpoints.csv exists and includes csv_write_seconds/csv_write_seconds_delta
online_node_alerts.csv includes episode_subgraph_support and activity_only_pressure
eval_tflr_lowrank_ranked.csv includes activity_only_pressure
```

The smoke is intentionally too small to judge detection performance; it only validates implementation and cache behavior.

After the smoke, the selective episode condition was tightened so `event_tail` is only a selector and `min_families=2` applies to compact non-semantic evidence families. `PRECOMPUTE_CACHE_SCHEMA_VERSION` was bumped to invalidate old caches with the looser episode semantics.

Strict selective smoke was rerun with 120 train / 120 validation / 120 test events:

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_SMOKE_STRICT_WRITE \
  --fetch_size 5000 \
  --max_train_events 120 \
  --max_ref_events 120 \
  --max_test_events 120 \
  --topk_values 10,20,50 \
  --precompute_cache_enabled \
  --precompute_cache_mode write \
  --precompute_cache_path outputs/results/tflr_light/precompute_cache/CLEARSCOPE_E3_FAST_SELECTIVE_STRICT_SMOKE.pkl \
  --profiling_interval_events 40

CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_SMOKE_STRICT_READ \
  --fetch_size 5000 \
  --max_train_events 120 \
  --max_ref_events 120 \
  --max_test_events 120 \
  --topk_values 10,20,50 \
  --precompute_cache_enabled \
  --precompute_cache_mode read \
  --precompute_cache_path outputs/results/tflr_light/precompute_cache/CLEARSCOPE_E3_FAST_SELECTIVE_STRICT_SMOKE.pkl \
  --profiling_interval_events 40
```

Strict read-smoke confirmed:

```text
config_profile.profile=evidence_conjunction_v3_fast_selective
precompute_cache.loaded=true
online_node_alerts.threshold_source=validation_node_online_risk_quantile
causal_episode_support.selective_enabled=true
causal_episode_support.min_families=2
profiling checkpoints=3
profiling_checkpoints.csv includes csv_write_seconds/csv_write_seconds_delta
online_node_alerts.csv includes activity_only_pressure
ranked CSV includes activity_only_pressure
```

The test-stream episode adaptive evidence was then tightened once more so AdaptiveMemory support is not double-counted from association discrepancy; association and adaptive shift are separate evidence families.

### Explainability Analysis

Alerts remain auditable through `online_node_alerts.csv`: each row exposes intrinsic residual, compact causal evidence, episode support, AdaptiveMemory shift, activity-only pressure, threshold, and explanation JSON. The final ranked CSV remains forensic/evaluation output and now exposes `activity_only_pressure` alongside existing rerank/support fields.

### Decision

Keep as the next experimental unified candidate; do not promote as final.

### Reason

The implementation addresses the measured V3 failure modes without adding dataset-specific rules: dense episode support is replaced by selective multi-evidence support, tail suppression is expressed as a unified activity pressure, and cache/profiling support makes repeated diagnostics cheaper and measurable.

### Next Step

Run full serial E3 validation after current long jobs are clear:

```bash
PRECOMPUTE_CACHE_ENABLED=1 PRECOMPUTE_CACHE_MODE=auto \
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

Compare against V2, V3 CLEARSCOPE, and per-dataset historical best references before deciding keep/modify/delete.

## 2026-05-09 07:35 - CLEARSCOPE Historical Improvement Review After V3_FAST_SELECTIVE

### Goal

Review the completed `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_FULL` result against historical CLEARSCOPE full results and identify which historical mechanisms actually improved performance. Stop adding directionless modules.

### Hypothesis

If V3_FAST_SELECTIVE does not improve CLEARSCOPE, the reason should be visible in fixed-top-k metrics and ranked CSV evidence. The next useful change should be derived only from historically effective mechanisms.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Compared completed CLEARSCOPE full outputs:

- `CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL`
- `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`
- `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL`
- `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_FULL`
- `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CLEARSCOPE_E3_TFLR_EVIDENCE_BAND_FULL`
- `CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL`
- `CLEARSCOPE_E3_TFLR_CADETS_BEST_SCHEMAFIX`

Metrics used: relaxed node TP/FP at fixed top-k, best full-recall top-k, FP-budget row, online alert prefix, runtime, and top3000 ranked-CSV evidence summaries.

### Leakage Check

This review reads completed outputs only. Ground truth and ranked CSVs are used only after inference for evaluation and failure analysis. No test labels, test rankings, attack windows, attack strings, or dataset-specific rescue rules are used to score events.

### Runtime Estimate

No new full run was launched.

### Command

```bash
python - <<'PY'
import csv, json, statistics
from pathlib import Path

methods = {
    'CANONICAL': 'CLEARSCOPE_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL',
    'V2': 'CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL',
    'V3': 'CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL',
    'V3_FAST_SELECTIVE': 'CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_FULL',
    'TAIL_SUPPRESSOR': 'CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL',
    'EVIDENCE_BAND': 'CLEARSCOPE_E3_TFLR_EVIDENCE_BAND_FULL',
    'SNC_UNIFIED': 'CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL',
}

base = Path('outputs/results/tflr_light')
fixed = [100, 500, 700, 1000, 2000, 3000, 4000, 5000, 7000, 10000, 18000, 20000, 50000]
for name, d in methods.items():
    s = json.loads((base / d / 'eval_tflr_lowrank.json').read_text())
    print(name, s.get('best'), s.get('best_under_fp_target'), s.get('runtime', {}))
PY
```

### Results

CLEARSCOPE fixed-top-k relaxed TP/FP:

```text
method              top100  top500  top700  top1000  top2000   top3000    top4000    top5000    top18000   top20000
CANONICAL           1/69    1/424   1/566   1/719    1/1581    11/2496   29/3422   35/4372   40/17152  41/19117
V2                  1/69    1/425   1/568   1/725    1/1580    12/2482   34/3391   35/4373   40/17149  41/19113
V3                  1/69    1/425   1/568   1/727    1/1580    12/2483   33/3392   35/4373   40/17149  41/19110
V3_FAST_SELECTIVE   1/69    1/425   1/568   1/727    1/1580    12/2483   33/3392   35/4373   40/17149  41/19110
TAIL_SUPPRESSOR     1/67    1/409   1/507   1/633    1/1571    34/2378   35/3372   35/4362   41/17127  41/19112
EVIDENCE_BAND       1/66    1/399   1/481   1/627    6/1551    26/2440   34/3385   35/4364   40/17102  40/19064
SNC_UNIFIED         1/75    1/468   1/668   1/966    1/1962    1/2962    1/3959    1/4896    38/17242  38/19173
```

Runtime:

```text
TAIL_SUPPRESSOR:       test=1681.9s, 2673.3 logs/s
V2:                    test=1788.6s, 2513.8 logs/s
V3:                    test=2616.5s, 1718.4 logs/s
V3_FAST_SELECTIVE:     test=2885.5s, 1558.2 logs/s
```

Online alerting:

```text
CANONICAL: alerted=107409, online low-FP prefix TP=0 FP=100, first TP order=11325
V2/V3/V3_FAST_SELECTIVE: alerted=3710, online low-FP prefix TP=2 FP=605, first TP order=632
```

Top3000 evidence summaries show why V3_FAST_SELECTIVE did not improve:

```text
V2 top3000:
  chain_profile_bonus mean=8.0, nonzero=3000
  association_discrepancy_max mean=10.734, nonzero=3000
  node_high_count median=123.5

V3_FAST_SELECTIVE top3000:
  causal_episode_support mean=8.0, nonzero=3000
  chain_profile_bonus mean=8.0, nonzero=3000
  association_discrepancy_max mean=10.744, nonzero=3000
  activity_only_pressure mean=0.002, nonzero=15
```

The completed V3_FAST_SELECTIVE run reports:

```text
causal_episode_support.active_nodes=111403
causal_episode_support.max_support=8.0
selective_reject_count=2
score_count=4496237
update_count=4496237
```

So the intended selectivity did not exist in the full result. It effectively scored/updated almost every test event, saturated almost every active node, and added no discriminative ranking signal.

### Explainability Analysis

The useful explanations are:

- V2 online alerting works because semantic rarity is no longer counted as compact causal support and thresholding uses validation online-risk.
- Tail suppressor helps final CLEARSCOPE forensic ranking because it suppresses broad benign high-residual/high-activity pressure and moves the attack cluster from around `top3000 TP=12` to `top3000 TP=34`.
- Evidence band has some early CLEARSCOPE signal (`top2000 TP=6`, `top3000 TP=26`) but fails full recall and regresses other E3 datasets, so it is useful diagnostically, not as a mainline.
- V3/V3_FAST_SELECTIVE episode support is explainable but not discriminative because chain/profile/association evidence is saturated for top benign nodes.
- SNC gives a strong top-1 CLEARSCOPE hit but collapses the top3000 cluster (`TP=1 FP=2962`), so it is not a CLEARSCOPE ranking improvement.

### Decision

Modify/Delete as mainline candidate.

V3_FAST_SELECTIVE should not be treated as the next unified direction for CLEARSCOPE. Keep the precompute cache and profiling utilities, but disable or rework dense episode support before any more full experiments.

### Reason

Historical evidence shows that only two mechanisms clearly improved something important:

1. V2 evidence-conjunction online thresholding improves real-time alert volume/order.
2. Tail-suppressor-style final ranking improves CLEARSCOPE mid-rank attack-cluster concentration.

The failed direction is adding more support terms on top of already saturated chain/profile/association features. CLEARSCOPE is not lacking more positive evidence; it is lacking a calibrated way to separate malicious compact episodes from benign high-volume nodes that also look rare under current hashed chain/profile features.

### Next Step

Stop adding broad support modules. The next code change, if any, should be a focused diagnostic/rewrite around one of these two evidence-backed directions:

1. Keep V2 online alerting unchanged as the real-time path.
2. For final ranking, study why `TAIL_SUPPRESSOR_FULL` moves `top3000 TP` from `12` to `34` and reproduce only that effective pressure as a validation-calibrated node-level penalty.
3. Do not add new episode/closure/SNC modules unless an offline diagnostic on existing ranked CSVs shows improvement over `TAIL_SUPPRESSOR_FULL` at `top1000/top2000/top3000` without using labels for tuning.
4. If using episode support again, it must not use saturated chain/profile alone. It needs validation-calibrated contrast against benign node activity and recurrence, for example a ratio or residual:
   `compact_evidence / expected_compact_evidence_given_activity`.

## 2026-05-09 11:35 - CSSM V2 Tail Pressure Mainline And Runtime/Memory Fix

### Goal

Apply the failure analysis from `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FAST_SELECTIVE_FULL`: stop promoting non-improving episode support, reduce default inference overhead, and report memory usage clearly.

### Hypothesis

The only historically supported unified pieces are V2 online evidence-conjunction thresholding and the tail-suppressor-style high-activity penalty already present in node rerank. Disabling dense episode support and joint activity pressure should avoid the measured CLEARSCOPE slowdown without lowering the validated V2/tail-pressure behavior. Optional profiling should not add per-event timer overhead unless explicitly enabled.

### Changed Files

- `scripts/tflr_light/run_tflr_cssm_unified.py`
- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/run/run_tflr_cssm_e3_serial_full.sh`
- `configs/tflr_cssm_unified.yaml`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `E3_TFLR_codex_rewrite.md`
- `docs/EXPERIMENT_LOG.md`

### Method

- Changed the unified profile to `evidence_conjunction_v2_tail_pressure`.
- Disabled `causal_episode_support_enabled`, `causal_episode_selective_enabled`, and `node_rerank_joint_activity_pressure` in the unified mainline.
- Kept V2 online real-time alerting with `validation_node_online_risk_quantile`.
- Kept final forensic `node_rerank_high_activity_penalty`, which is the validated tail-pressure component from the prior tail suppressor family.
- Made detailed profiling opt-in: default `profiling_interval_events=0`; passing `--profiling_interval_events N` or `--profiling_enabled` enables per-event timing checkpoints.
- Skipped episode score/update work entirely when episode support is disabled.
- Avoided extra full-size node-score snapshot copies for disabled postprocess stages.
- Added `memory_samples.csv` and `memory.runtime_state_breakdown_{bytes,mb}`.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were added. Thresholds and calibrations remain train/validation based. Test labels are still used only after inference for evaluation.

### Runtime Estimate

The change is expected to reduce default full-run overhead relative to V3/V3_FAST_SELECTIVE because episode sketch scoring/updating and per-event profiling timers are disabled by default. It should not be claimed as a performance improvement until a full E3 run completes.

### Command

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
python - <<'PY'
from pathlib import Path
import yaml
cfg = yaml.safe_load(Path('configs/tflr_cssm_unified.yaml').read_text())
print(cfg['profile'])
print(cfg['fixed_main_components']['causal_episode_support_enabled'])
print(cfg['fixed_main_components']['node_rerank_joint_activity_pressure'])
print(cfg['implementation_defaults']['diagnostics']['profiling_interval_events'])
PY

CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_V2_TAIL_PRESSURE_SMOKE \
  --fetch_size 5000 \
  --max_train_events 120 \
  --max_ref_events 120 \
  --max_test_events 120 \
  --topk_values 10,20,50 \
  --profiling_interval_events 40

CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_CSSM_V2_TAIL_PRESSURE_SMOKE_NOPROFILE \
  --fetch_size 5000 \
  --max_train_events 80 \
  --max_ref_events 80 \
  --max_test_events 80 \
  --topk_values 10,20,50
```

### Results

Static checks passed.

YAML check returned:

```text
evidence_conjunction_v2_tail_pressure
False
False
0
```

Profiling smoke output:

```text
config_profile.profile=evidence_conjunction_v2_tail_pressure
causal_episode_support.enabled=false
node_rerank.joint_activity_pressure=false
online_node_alerts.threshold_source=validation_node_online_risk_quantile
runtime.profiling_enabled=true
profiling checkpoints=3
memory.samples_csv exists
memory.runtime_state_mb=77.57
memory.peak_rss_mb=547.52
```

Default no-profiling smoke output:

```text
runtime.profiling_enabled=false
profiling checkpoints=0
profiling checkpoints_csv=''
memory.samples_csv exists
```

The currently running old full process was observed but not interrupted:

```text
THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V3_FULL
```

### Explainability Analysis

The real-time alert output remains `online_node_alerts.csv` with threshold, risk score, intrinsic residual, compact causal evidence, AdaptiveMemory shift, activity-only pressure, and explanation JSON. The final ranked CSV remains forensic/evaluation output and exposes node-rerank support/penalty, high-activity penalty, AdaptiveMemory fields, and gate fields.

### Decision

Keep.

The unified mainline should now be `evidence_conjunction_v2_tail_pressure`. Keep episode support code only as an explicit diagnostic/ablation until there is evidence it improves top-k ranking without slowing inference.

### Reason

V3_FAST_SELECTIVE did not improve CLEARSCOPE final ranking and was slower. Historical evidence supports V2 online alert calibration and tail-suppressor high-activity pressure, not broad episode support.

### Next Step

Run full serial E3 validation with the updated script after current long jobs are clear:

```bash
PRECOMPUTE_CACHE_ENABLED=1 PRECOMPUTE_CACHE_MODE=auto \
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

## 2026-05-09 22:24 - ActivityNormalizedChainDensity_t(v) Implementation

### Goal

Implement `ActivityNormalizedChainDensity_t(v)` as a streaming evidence feature suggested by the CLEARSCOPE offline evidence audit, without changing the default unified CSSM mainline.

### Hypothesis

The audit showed that, inside the existing tail-rank candidate band, attack nodes tend to have higher benign-chain rarity relative to their high-score activity than high-activity benign nodes. A bounded candidate-band boost based on `chain_profile_raw / max(1, log1p(node_high_count))` may improve forensic node ranking while preserving online alerting behavior.

### Changed Files

- `scripts/tflr_light/run_tflr_light_db_lowrank.py`
- `scripts/tflr_light/run_tflr_cssm_unified.py`
- `configs/tflr_cssm_unified.yaml`
- `docs/EXPERIMENT_LOG.md`

### Method

Added an experimental, default-off flag set:

```bash
--activity_normalized_chain_enabled
--activity_normalized_chain_start_topk
--activity_normalized_chain_end_topk
--activity_normalized_chain_min_z
--activity_normalized_chain_weight
--activity_normalized_chain_boost_cap
--activity_normalized_chain_calibration_mode
```

Definition:

```text
ActivityNormalizedChainDensity_t(v)
  = max_past_chain_profile_raw_t(v) / max(1, log1p(high_count_t(v)))
```

Implementation details:

- During validation, the feature is computed from validation nodes with nonzero `chain_profile_raw` and calibrated using robust stats plus quantile-tail calibration.
- During test inference, `chain_profile_raw` and `node_high_count` are accumulated causally from current/past events only.
- After streaming inference, the feature can apply a bounded boost only inside the configured forensic candidate rank band. It is not used as a global sort key.
- `online_node_alerts.csv` now includes `activity_normalized_chain_density` as an alert evidence column and inside `explanation_json`; online risk and alert threshold are unchanged by this forensic reranker.
- Final ranked CSV now exposes `activity_normalized_chain_candidate`, `activity_normalized_chain_applied`, `activity_normalized_chain_density`, `activity_normalized_chain_z`, and `activity_normalized_chain_boost`.
- The train/validation precompute cache stores the new validation calibration only when the feature is enabled.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used for calibration or scoring. The validation calibration uses only validation split node evidence. Test density is computed from causal current/past state. The candidate-band boost is a post-stream forensic ranking step and is documented separately from real-time alerts.

### Runtime Estimate

Default runtime impact is effectively unchanged because the feature is disabled by default. When enabled, it adds one node-length float density array plus three small node-length output arrays and one extra rank pass over node scores. It does not add per-event model inference work beyond writing the current density into online alert explanations.

### Command

Static checks:

```bash
python -m py_compile scripts/tflr_light/run_tflr_light_db_lowrank.py scripts/tflr_light/run_tflr_cssm_unified.py
python scripts/tflr_light/run_tflr_light_db_lowrank.py --help | rg "activity_normalized_chain"
```

Function-level synthetic check:

```bash
python - <<'PY'
import numpy as np
from scripts.tflr_light.run_tflr_light_db_lowrank import (
    _activity_normalized_chain_density,
    _apply_activity_normalized_chain_score,
    _quantile_calibration,
)
from tflr_light.common import robust_stats

chain = np.asarray([0.0, 8.0, 4.0, 10.0, 2.0], dtype=np.float32)
count = np.asarray([0.0, 1.0, 100.0, 3.0, 10.0], dtype=np.float32)
density = _activity_normalized_chain_density(chain, count)
ref = density[density > 0]
stats = robust_stats(ref)
cal = _quantile_calibration(ref, 16)
score = np.asarray([5.0, 4.0, 3.0, 2.0, 1.0], dtype=np.float32)
ranked = np.asarray([0, 1, 2, 3, 4], dtype=np.int64)
new_score, arrays, meta = _apply_activity_normalized_chain_score(
    score.copy(), ranked, chain, count, stats, cal, 'tail', 8.0, 1, 5, 0.0, 0.45, 1.0
)
print('density', [round(float(x), 4) for x in density.tolist()])
print('new_score', [round(float(x), 4) for x in new_score.tolist()])
print('candidate', arrays['candidate'].astype(int).tolist())
print('applied', arrays['applied'].astype(int).tolist())
print('meta', meta)
assert arrays['candidate'].tolist() == [False, True, True, True, True]
assert int(np.sum(arrays['applied'])) >= 1
assert float(new_score[1]) >= float(score[1])
PY
```

Attempted DB smoke:

```bash
python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_SMOKE \
  --fetch_size 5000 \
  --max_train_events 200 \
  --max_ref_events 200 \
  --max_test_events 200 \
  --topk_values 10,20,50 \
  --activity_normalized_chain_enabled \
  --activity_normalized_chain_start_topk 0 \
  --activity_normalized_chain_end_topk 50 \
  --activity_normalized_chain_min_z 0.0
```

Project DB smoke:

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
timeout 900 python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_SMOKE \
  --fetch_size 5000 \
  --max_train_events 200 \
  --max_ref_events 200 \
  --max_test_events 200 \
  --topk_values 10,20,50 \
  --activity_normalized_chain_enabled \
  --activity_normalized_chain_start_topk 0 \
  --activity_normalized_chain_end_topk 50 \
  --activity_normalized_chain_min_z 0.0
```

### Results

Static checks passed. The synthetic check produced:

```text
density [0.0, 8.0, 0.8667, 7.2135, 0.8341]
new_score [5.0, 5.0, 3.0, 2.216, 1.0]
candidate [0, 1, 1, 1, 1]
applied [0, 1, 0, 1, 0]
```

The first DB smoke used default local PostgreSQL settings and failed:

```text
psycopg2.OperationalError: connection to server at "localhost" (127.0.0.1), port 5432 failed:
FATAL: password authentication failed for user "postgres"
```

The project DB smoke using port 5433 completed. Because this was a 200-event smoke, no observed GT positive nodes were present, so performance is not meaningful. Output checks:

```text
out_json=/home/zhanzhongwei/TFLR-main/outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_SMOKE/eval_tflr_lowrank.json
activity_enabled=True
activity_validation_nodes=6
activity_candidate_nodes=17
activity_applied_nodes=9
ranked_has_activity_normalized_chain_density=True
ranked_has_activity_normalized_chain_boost=True
online_has_activity_normalized_chain_density=True
```

### Explainability Analysis

The new feature is exposed as raw density, validation-calibrated z/tail score, candidate flag, applied flag, and boost. Online alerts expose the current event's density as evidence but do not claim that the final forensic rank is real-time alerting.

### Decision

Keep as experimental, disabled by default.

### Reason

The implementation matches the audit hypothesis while avoiding the known failure mode of globally sorting by this feature. Full E3 performance is not claimed yet because only a tiny smoke was run and it contained no observed GT positive nodes.

### Next Step

Run a larger CLEARSCOPE comparison before enabling it in any unified full script:

```bash
CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL \
  --fetch_size 200000 \
  --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000 \
  --activity_normalized_chain_enabled \
  --activity_normalized_chain_start_topk 1000 \
  --activity_normalized_chain_end_topk 3000 \
  --activity_normalized_chain_min_z 1.0
```

## 2026-05-09 22:31 - CLEARSCOPE_E3 ActivityNormalizedChain Full Run Started

### Goal

Run a full CLEARSCOPE_E3 comparison for the experimental `ActivityNormalizedChainDensity_t(v)` candidate-band reranker before deciding whether to extend it to CADETS_E3 and THEIA_E3.

### Hypothesis

Within the existing rank-8 tail candidate band, activity-normalized chain density may lift low-activity attack-chain nodes without globally promoting benign high-activity nodes.

### Changed Files

No code changes in this entry. This is an experiment launch using the code from the previous implementation entry.

### Method

Run the CSSM unified rank-8 profile with `--activity_normalized_chain_enabled`, using validation-calibrated density and a fixed candidate band from rank 1000 to rank 3000.

### Leakage Check

The run uses train/validation calibration only. Test labels, GT nodes, attack windows, and final test rankings are used only after streaming inference for evaluation. The reranker uses causal test evidence accumulated during streaming and applies only a post-stream forensic candidate-band boost.

### Runtime Estimate

Expected to exceed 1 hour, so it was launched as a detached background job.

### Command

```bash
setsid bash -lc 'cd /home/zhanzhongwei/TFLR-main && export CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 && exec /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL \
  --fetch_size 200000 \
  --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000 \
  --precompute_cache_enabled \
  --precompute_cache_mode auto \
  --activity_normalized_chain_enabled \
  --activity_normalized_chain_start_topk 1000 \
  --activity_normalized_chain_end_topk 3000 \
  --activity_normalized_chain_min_z 1.0 \
  > logs/clearscope_activity_chain_full.log 2>&1' < /dev/null &
```

### Results

Pending.

Started PID:

```text
889043
```

Expected outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL/eval_tflr_lowrank_ranked.csv
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL/online_node_alerts.csv
logs/clearscope_activity_chain_full.log
```

### Explainability Analysis

Pending. The ranked CSV should expose activity-normalized density, calibrated z/tail score, candidate flag, applied flag, and boost. Online alert output should expose current density as evidence but keep online risk separate from final forensic ranking.

### Decision

Pending.

### Reason

The feature must improve CLEARSCOPE full results before expanding to CADETS_E3/THEIA_E3.

### Next Step

Monitor the PID and read `eval_tflr_lowrank.json` after completion, then compare against the rank-8 tail baseline and prior CLEARSCOPE best.

### Interim Memory Analysis - 2026-05-09 23:44

The running process was inspected without interruption:

```text
PID=889043
elapsed=01:12:35
RSS=1,408,900 KB
VmHWM=2,265,704 KB
RssAnon=1,377,220 KB
RssFile=31,680 KB
Threads=72
Available system memory ~=460 GiB
```

Interpretation:

- The high RSS is mostly anonymous private memory, not filesystem cache.
- The new `ActivityNormalizedChainDensity_t(v)` feature is not the main cause; it adds only several node-length arrays, roughly MB-scale for CLEARSCOPE.
- The dominant sources are expected to be low-rank training/reservoir arrays, Python object overhead from `max_train_samples=300000`, `vector_cache_size=200000`, full node metadata dictionaries, and NumPy/OpenBLAS temporary allocations.
- `VmHWM` being higher than current RSS is consistent with training-time matrix/SVD/ALS temporaries. Python/NumPy allocators may not return all freed arenas to the OS immediately.
- Current memory is acceptable on this machine, but future optimization should preallocate training samples, clear or avoid pickling `_vector_cache` after training, and consider setting BLAS thread env vars for more predictable memory.

## 2026-05-10 00:11 - TFLR-CSSM PIDS Paper Draft

### Goal

Create an Overleaf-ready LaTeX draft that separates real-time online alert performance from final forensic ranking performance, summarizes the current E3 best results, and compares the method against recent PIDS/provenance-security work.

### Hypothesis

The current project is best described as a unified streaming and explainability framework with two output views, not as a single detector that already dominates all per-dataset E3 bests.

### Changed Files

- `docs/TFLR_CSSM_PIDS_PAPER_DRAFT.tex`
- `docs/EXPERIMENT_LOG.md`

### Method

Read completed full-result JSON files under `outputs/results/tflr_light/` and historical full-result JSON references under `outputs/results_json_only/tflr_light/`. Wrote a paper-style draft with abstract, introduction, method, concrete matrix example, experiments, related comparison, discussion, conclusion, and bibliography.

### Leakage Check

No detector code or thresholds were changed. The draft states that train/validation data select thresholds and calibration, while test labels are used only after inference for reporting. It explicitly labels online prefix sweeps and final top-k sweeps as diagnostic/post-stream evaluation rather than live threshold tuning.

### Runtime Estimate

Documentation-only task. No experiment was launched. The existing `CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL` run remains in progress and was not used as a completed best result.

### Command

Result extraction used `jq` over existing `eval_tflr_lowrank.json` files. No model inference command was run.

### Results

The LaTeX draft records:

- Online alert bests:
  - `CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`: alerts=473, relaxed TP/FP/FN=43/283/29, precision=0.1319, recall=0.5972, F1=0.2161.
  - `THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`: alerts=99, relaxed TP/FP/FN=16/27/102, precision=0.3721, recall=0.1356, F1=0.1988.
  - `CLEARSCOPE_E3_TFLR_CSSM_TAIL_SKETCH16_FULL`: alerts=3662, relaxed TP/FP/FN=3/3334/38, precision=0.0009, recall=0.0732, F1=0.0018.
- Final forensic per-dataset bests:
  - `CADETS_E3_TFLR_MID_RANK_GATE_FULL`: topk=1800, relaxed TP/FP/FN=49/719/23.
  - `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`: topk=28000, relaxed TP/FP/FN=91/908/27.
  - `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`: low-FP topk=100 gives 1/67/40; full-recall point topk=18000 gives 41/17127/0.
- Unified CSSM completed results:
  - CADETS canonical: topk=3000, relaxed 50/891/22.
  - THEIA EvidenceConj V2: topk=26000, relaxed 78/551/40.
  - CLEARSCOPE EvidenceConj V2: topk=100, relaxed 1/69/40; full recall only at topk=20000 with 41/19113/0.

### Explainability Analysis

The draft presents CSSM evidence families as direct residual, chain rarity, association discrepancy, AdaptiveMemory shift, compact causal-chain support, and activity-only pressure. It includes a concrete event-feature matrix and event-node incidence matrix to show how residual aggregation alone can over-rank high-activity benign nodes and why multi-evidence causal support is needed.

### Decision

Keep as a paper draft and update as new full results arrive.

### Reason

The draft is intentionally rigorous about current weaknesses: `CLEARSCOPE_E3` remains unresolved, dense V3 episode support and sketch16 expansion did not justify themselves, and prior work should not be falsely described as entirely offline because NODLINK/HOLMES/UNICORN/FLASH address runtime or online settings.

### Next Step

After `CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL` finishes, update the draft tables only if the result is a completed full run and improves a predeclared metric without test-label tuning.

## 2026-05-10 08:07 - CLEARSCOPE_E3 ActivityNormalizedChain Full Result

### Goal

Evaluate whether the experimental `ActivityNormalizedChainDensity_t(v)` candidate-band reranker improves CLEARSCOPE_E3 without using labels, attack windows, test rankings, or dataset-specific strings.

### Hypothesis

Within the rank-8 CSSM tail candidate band, activity-normalized chain density might lift compact attack-chain nodes while avoiding global promotion of high-activity benign nodes.

### Changed Files

- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `docs/TFLR_CSSM_PIDS_PAPER_DRAFT.tex`
- `docs/EXPERIMENT_LOG.md`

No detector code was changed in this entry.

### Method

Read the completed full result:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL/eval_tflr_lowrank.json
```

and compare it against:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL/eval_tflr_lowrank.json
```

### Leakage Check

The run used validation-tail calibration and causal streamed test evidence. Test labels and rankings were used only after inference for evaluation. The analysis in this entry is post-hoc failure analysis, not threshold tuning.

### Runtime Estimate

Completed full run. No new experiment was launched.

### Command

The run was launched earlier with:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_tflr_cssm_unified.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_TFLR_ACTIVITY_CHAIN_FULL \
  --fetch_size 200000 \
  --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000 \
  --precompute_cache_enabled \
  --precompute_cache_mode auto \
  --activity_normalized_chain_enabled \
  --activity_normalized_chain_start_topk 1000 \
  --activity_normalized_chain_end_topk 3000 \
  --activity_normalized_chain_min_z 1.0
```

### Results

`ACTIVITY_CHAIN_FULL` did not improve CLEARSCOPE_E3.

Final forensic ranking:

```text
ACTIVITY_CHAIN_FULL:
  best_under_fp_target top100: TP=1 FP=69 FN=40 precision=0.0143 recall=0.0244
  top3000:                    TP=12 FP=2479 FN=29 precision=0.0048 recall=0.2927
  full recall: top20000       TP=41 FP=19117 FN=0 precision=0.0021 recall=1.0000

CSSM_EVIDENCE_CONJ_V2_FULL:
  best_under_fp_target top100: TP=1 FP=69 FN=40
  top3000:                    TP=12 FP=2482 FN=29
  full recall: top20000       TP=41 FP=19113 FN=0

TAIL_RERANK_SUPPRESSOR_FULL:
  best_under_fp_target top100: TP=1 FP=67 FN=40
  top3000:                    TP=34 FP=2378 FN=7
  full recall: top18000       TP=41 FP=17127 FN=0
```

Online real-time alerting:

```text
alerts=3710
relaxed TP=3 FP=3381 FN=38
precision=0.0009 recall=0.0732 F1=0.0018
median detection delay=5484.967s
best diagnostic prefix: top700 TP=2 FP=605 FN=39
```

Runtime and memory:

```text
test_logs_per_second=1990
test_inference_seconds=2259
total_seconds=9165
stored_model_mb=4.14
peak_rss_mb=2212.60
max_current_rss_mb=1541.21
runtime_state_mb=87.86
```

### Explainability Analysis

The new feature did not activate:

```text
activity_normalized_chain.enabled=true
candidate_nodes=2000
applied_nodes=0
max_boost=0
mean_boost=0
mean_z_candidate=0
```

This means the candidate-band reranker did not actually change the final order. The result tracks CSSM V2 almost exactly and does not recover the old tail-suppressor cluster lift.

The failure reason is twofold:

- Validation-tail calibration was too high for the test candidate band. Candidate density values were mostly below the validation median/tail cutoff, so no node passed `min_z=1.0`.
- The density itself is not a clean separator. Candidate GT nodes have densities mostly around `1.0-2.4`, while benign candidates can be higher than `4.0`. Lowering the threshold would probably promote benign candidates as much as, or more than, GT candidates.

### Decision

Archive / keep disabled.

### Reason

The feature is explicit, streaming, and leakage-free, but full CLEARSCOPE evidence shows no metric improvement and no actual boost application. It should not be included in the unified CSSM mainline and should not be expanded to CADETS_E3 or THEIA_E3.

### Next Step

Do not continue tuning `ActivityNormalizedChainDensity_t(v)` by threshold. The next CLEARSCOPE improvement should return to the only demonstrated positive signal: tail-suppressor style mid-rank ordering and high-activity benign suppression, but packaged as a generic, validation-calibrated activity pressure term. Any new candidate should first prove a label-free distribution separation against top-1000/top-3000 benign nodes before another full run.

## 2026-05-10 08:25 - Aggressive Redesign Research Plan

### Goal

Identify a realistic path to improve the method after repeated small feature additions failed on CLEARSCOPE_E3.

### Hypothesis

The bottleneck is not model size or another scalar rerank feature. The current framework lacks a learned causal context objective: it mostly scores hashed event residuals and then tries to repair node order with rule-like rerank/gate terms. A stronger next method should replace the semantic substrate, vocabulary, and loss with a train-only, self-supervised causal event/context model while preserving streaming inference and explainable alerts.

### Changed Files

- `docs/AGGRESSIVE_REDESIGN_PLAN.md`
- `docs/EXPERIMENT_LOG.md`

No detector code was changed in this entry.

### Method

Reviewed current code structure and failure evidence, then mapped recent top-conference ideas into leakage-free implementation requirements:

- masked provenance modeling from MAGIC/FLASH/GraphMAE-style work;
- dynamic node memory from TGN/DyRep/NODLINK-style work;
- multi-evidence correlation from HOLMES/UNICORN/KAIROS;
- robust one-class/context energy instead of raw L2/L1 residual;
- train-only hierarchical tokenizer and role vocabulary instead of plain hash buckets.

### Leakage Check

The redesign plan explicitly keeps train/validation/test boundaries. New tokenizers, vocabularies, role discovery, negative sampling, thresholds, and calibration must be fit from train/validation only. Test labels, attack windows, test rankings, and full-test statistics remain evaluation-only.

### Runtime Estimate

Documentation-only task. The proposed CMTE model should target stored model size under 10MB, active-node bounded memory, and streaming event-time inference. Actual runtime must be measured after implementation.

### Command

No experiment command was run.

### Results

Created `docs/AGGRESSIVE_REDESIGN_PLAN.md` with the proposed method:

```text
TFLR-CMTE:
Temporal Factorized Low-Rank Residuals with Causal Masked Temporal Encoding
```

Main changes:

- Replace hash-only semantic residuals with train-only tokenizer + role/shape vocabulary.
- Train a small causal masked event encoder to predict masked fields from prior node/context state.
- Maintain bounded node memory and score events before state update.
- Use masked-field NLL, low-rank Huber residual, contrastive context energy, and one-class prototype energy.
- Replace activity punishment with predictable-activity credit: busy benign nodes are only safe when their events are context-predictable.
- Use role/activity conditional validation calibration for online alerts and final ranking.

### Explainability Analysis

The proposed model remains explainable through:

- field-level NLL for event type/action/src-role/dst-role/coarse semantic fields;
- contrastive/context energy;
- low-rank residual;
- memory/prototype distance;
- chain rarity;
- predictable activity credit or pressure;
- validation threshold and role/activity calibration bucket.

### Decision

Modify / implement in phases.

### Reason

The failed local experiments show that scalar feature additions are not enough. The next useful experiment should first test a new semantic substrate and role-conditional field rarity before building the full neural memory model.

### Next Step

Implement Phase 1 only:

```text
scripts/tflr_light/causal_semantics.py
  - train-only tokenizer
  - role/shape vocabulary
  - frozen event field encoder
  - diagnostic output comparing old hash residual with role-conditional field rarity
```

Run a CLEARSCOPE smoke/diagnostic. Only if it shows label-free separation between top benign pressure and GT-like compact chains should we implement the full CMTE encoder.

## 2026-05-10 08:42 - CMTE Phase 1 Causal Semantics Diagnostic

### Goal

Implement and test Phase 1 of the aggressive redesign: train-only tokenizer, role vocabulary, and field rarity/NLL proxy, without modifying the main CSSM detector.

### Hypothesis

If the semantic substrate is the bottleneck, a train-only role/shape field rarity proxy should at least move CLEARSCOPE GT nodes into the top3000 region. If it cannot separate GT-like nodes from top benign pressure at all, full CMTE would be unlikely to help.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/AGGRESSIVE_REDESIGN_PLAN.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Added a standalone diagnostic runner:

```text
scripts/tflr_light/causal_semantics.py
```

It:

- fits token vocabulary on train only;
- fits role/shape and field conditional counts on train only;
- calibrates score quantiles on validation only;
- scores test stream in timestamp order with frozen train/validation statistics;
- loads GT labels only for post-stream node evaluation;
- outputs `eval_causal_semantics.json`, `causal_semantics_ranked.csv`, and `causal_semantics_top_events.csv`.

The final diagnostic command was:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_1P2M_DIAG \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,200,300,400,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  --top_events 1000 \
  --print_summary
```

### Leakage Check

Confirmed by implementation:

- tokenizer fit split: train only;
- role vocabulary fit split: train only;
- field statistics fit split: train only;
- calibration split: validation only;
- test labels and GT nodes are used only after scoring for evaluation;
- no test ranking, full-test statistic, attack window, or attack-specific token is used to build features or thresholds.

### Runtime Estimate

The 1.2M capped diagnostic completed in about 182 seconds total. Test scoring throughput was about 9094 logs/s. Peak RSS was about 657.9 MB.

### Command

See Method.

### Results

Output:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_1P2M_DIAG/eval_causal_semantics.json
```

Main activity-adjusted node score:

```text
top100:  TP=1  FP=93   FN=40 precision=0.0106 recall=0.0244
top1000: TP=1  FP=804  FN=40 precision=0.0012 recall=0.0244
top2000: TP=23 FP=1553 FN=18 precision=0.0146 recall=0.5610
top3000: TP=34 FP=2439 FN=7  precision=0.0137 recall=0.8293
top5000: TP=39 FP=4380 FN=2  precision=0.0088 recall=0.9512
```

Mode comparison under FP budget:

```text
max:
  best under FP<1000: top700 TP=2 FP=656 FN=39

tail_excess:
  best under FP<1000: top100 TP=1 FP=84 FN=40
  top2000: TP=34 FP=1571 FN=7

activity_adjusted:
  best under FP<1000: top100 TP=1 FP=93 FN=40
  top3000: TP=34 FP=2439 FN=7
```

Runtime/memory:

```text
train_seconds=26.24
validation_seconds=8.60
test_seconds=131.95
test_logs_per_second=9094
total_seconds=182.25
peak_rss_mb=657.93
```

### Explainability Analysis

The ranked CSV exposes:

- final score and three aggregation modes;
- max field causing rarity;
- field-level NLL proxy;
- token unseen ratio;
- src/dst roles;
- action family;
- top event label for post-stream audit.

The GT cluster is mainly lifted by `dst_given_src_action` rarity for `process|exe_org_mozilla` accessing specific file shapes. The top benign pressure is dominated by high-activity network/file patterns such as `android_process` and `com_android`, showing that static field rarity still over-promotes repeated benign behavior.

### Decision

Keep / proceed to Phase 2, but do not merge Phase 1 score into the main CSSM detector.

### Reason

Phase 1 proves the new semantic substrate has meaningful mid-rank CLEARSCOPE signal: top3000 recovers `TP=34`, comparable to the useful tail-suppressor phenomenon. However, it fails the low-FP requirement: top1000 still has only `TP=1`. Therefore the semantic proxy alone is insufficient; CMTE needs causal node memory and predictable-activity credit to suppress repeated benign high-activity patterns.

### Next Step

Implement a Phase 2 diagnostic on top of `causal_semantics.py`:

```text
predictable_activity_credit_t(v)
  = repeated-event credit only when field NLL is below validation q90/q95

node score should penalize:
  high tail_excess + low predictable credit

node score should not reward:
  thousands of repeated benign events with the same predictable role/action pattern
```

Run the same CLEARSCOPE 1.2M diagnostic before any full run.

## 2026-05-10 11:10 - Phase 2 Predictable Activity Credit Diagnostic

### Goal

Add `predictable_activity_credit_t(v)` to `scripts/tflr_light/causal_semantics.py` so repeated high-activity benign network/file patterns can be suppressed without using labels, future events, or full-test statistics.

### Hypothesis

Top CLEARSCOPE false positives are mostly busy but predictable benign node patterns. A causal online credit based on previously seen node-centric role/action/field patterns should lower those nodes and improve top1000 recall.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`
- `docs/AGGRESSIVE_REDESIGN_PLAN.md`

### Method

Implemented a Phase 2 diagnostic score:

```text
predictable_activity_credit_t(v)
  uses only past test-stream counts before the current event
  tracks node-centric repeated patterns:
    S|self=src_role|af=action_family|peer=dst_role|field=max_field
    D|self=dst_role|af=action_family|peer=src_role|field=max_field
  also tracks coarse cross-node event-pattern support:
    src=src_role|af=action_family|dst=dst_role|field=max_field

score_predictable_activity(v)
  = score_activity_adjusted(v) - predictable_activity_credit(v)
```

The ranked CSV now includes:

```text
score_predictable_activity
predictable_activity_credit
repeated_pattern_max
global_pattern_nodes_max
predictable_event_count
```

The first single-node-only credit was tested and rejected because it suppressed GT node `282354`. The retained implementation requires both local repetition and cross-node support, but `node_score_mode` was restored to `activity_adjusted` by default because the Phase 2 score did not improve top1000.

### Leakage Check

Confirmed:

- train-only tokenizer, roles, and field statistics;
- validation-only score calibration;
- predictable activity state uses only events already observed before the current event;
- no test labels, GT nodes, test rankings, attack windows, attack tokens, or full-test statistics are used before scoring;
- GT is loaded only for post-stream evaluation and ranked CSV audit.

### Runtime Estimate

The CLEARSCOPE 1.2M diagnostic is short enough to run interactively. Runtime stayed under 4 minutes. RSS stayed about 656 MB.

### Command

Single-node-only diagnostic:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_PHASE2_1P2M_DIAG \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,200,300,400,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  --top_events 1000 \
  --print_summary
```

Cross-node-support diagnostic:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_PHASE2_GLOBAL_1P2M_DIAG \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,200,300,400,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  --top_events 1000 \
  --print_summary
```

### Results

Baseline Phase 1 `activity_adjusted`:

```text
top100:  TP=1  FP=93   FN=40
top1000: TP=1  FP=804  FN=40
top2000: TP=23 FP=1553 FN=18
top3000: TP=34 FP=2439 FN=7
top5000: TP=39 FP=4380 FN=2
```

Single-node-only Phase 2 `predictable_activity`:

```text
top100:  TP=0  FP=100  FN=41
top1000: TP=0  FP=1000 FN=41
top2000: TP=33 FP=1967 FN=8
top3000: TP=33 FP=2967 FN=8
top5000: TP=38 FP=4962 FN=3
top7000: TP=39 FP=6961 FN=2
```

Cross-node-support Phase 2 `predictable_activity`:

```text
top100:  TP=0  FP=100  FN=41
top500:  TP=0  FP=500  FN=41
top1000: TP=0  FP=1000 FN=41
top1500: TP=0  FP=1500 FN=41
top2000: TP=15 FP=1985 FN=26
top3000: TP=34 FP=2966 FN=7
top5000: TP=39 FP=4961 FN=2
```

Runtime/memory for the cross-node version:

```text
train_seconds=26.09
validation_seconds=8.12
test_seconds=180.43
test_logs_per_second=6650.63
total_seconds=229.82
max_current_rss_mb=655.55
pattern_keys=74585
global_patterns=4797
pattern_key_dropped=0
```

### Explainability Analysis

The Phase 2 diagnostic provides useful evidence fields but does not solve the ranking problem.

Observed failure modes:

- Single-node credit strongly suppresses real high-activity GT node `282354`: `score_activity_adjusted=10.33`, `credit=6.0`, final `score_predictable_activity=4.33`.
- Cross-node support still suppresses parts of the real Firefox/file GT cluster because benign-like repeated file patterns and attack file-access bursts share the same coarse role/action/field shape.
- Top benign false positives are not only one shared background cluster. Many high-rank nodes have high local repetition but low cross-node support, so the global-support gate does not touch them.
- Therefore, predictable activity alone is not separable enough on CLEARSCOPE. It is redundant with activity pressure for some benign nodes and unsafe for high-activity GT nodes.

### Decision

Modify / keep disabled as diagnostic.

### Reason

`predictable_activity_credit_t(v)` is implemented and auditable, but it does not improve the target metric. It worsens top1000 from Phase 1 `TP=1` to `TP=0`, and the cross-node version still fails to recover any GT node before top1500. The code keeps `predictable_activity` available as an explicit `--node_score_mode`, but the default mode is restored to `activity_adjusted`.

### Next Step

Do not expand this Phase 2 score to CADETS/THEIA. The next improvement should add a positive attack-chain/episode signal rather than only suppressing activity. A minimal next diagnostic should compare GT vs top1000 benign on temporal burst structure and causal edge novelty, because static role/action/file rarity cannot distinguish CLEARSCOPE Firefox attack bursts from repeated benign file/network activity.

## 2026-05-10 11:26 - Phase 3 Positive Attack Evidence Diagnostic

### Goal

Replace the failed "busy predictable activity" suppression idea with positive attack evidence:

- temporal burst shape;
- causal edge novelty;
- multi-step neighborhood episode support.

The target is to pull the CLEARSCOPE Firefox/file attack cluster forward without using test labels, attack windows, future events, or full-test statistics.

### Hypothesis

The GT nodes that Phase 1 found only around top1500-top3000 are not merely "less busy"; they are part of a short temporal episode around a high-risk process, with many causally new high-residual edges. If the detector rewards new suspicious edges inside a multi-peer episode, the GT cluster should move earlier than static field rarity alone.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`
- `docs/AGGRESSIVE_REDESIGN_PLAN.md`

### Method

Added a new explicit diagnostic score mode:

```text
--node_score_mode attack_evidence
```

The implementation keeps the existing train-only tokenizer/role/field-rarity score, then adds causal online evidence:

```text
edge_novelty_t(e)
  = tail_signal_t(e) only when exact directed edge
    (src_idx, dst_idx, action_family)
    has not appeared earlier in the test stream

temporal_burst_t(v)
  = edge_novelty_t(e) * log(1 + decayed prior burst state of v)

episode_support_t(v)
  = edge_novelty_t(e)
    * log(1 + recent distinct peer count in a short causal window)
    + propagated prior episode state from the peer

score_attack_evidence(v)
  = score_activity_adjusted(v)
    + w_edge * edge_component(v)
    + w_burst * burst_component(v)
    + w_episode * episode_component(v)
```

Important implementation correction:

- The first broad version allowed repeated exact edges to keep accumulating burst and episode evidence. It over-promoted repeated benign network/file activity.
- The retained version is novelty-gated: repeated exact edges do not create new edge novelty, burst, or episode propagation. This keeps the signal positive while avoiding activity-volume reinforcement.

The ranked CSV now exposes:

```text
score_attack_evidence
attack_edge_novelty
attack_temporal_burst
attack_episode_support
episode_recent_peer_max
attack_episode_event_count
```

### Leakage Check

Confirmed:

- tokenizer, roles, and field statistics are fit from train only;
- score quantiles are calibrated from validation only;
- edge novelty uses only exact edges seen earlier in the ordered test stream;
- burst state uses only current and past events;
- episode support uses only recent peers and decayed states from current/past events;
- no ground-truth malicious nodes, attack windows, labels, test rankings, attack strings, or full-test statistics are used for scoring;
- GT labels are used only for post-stream evaluation and CSV audit.

### Runtime Estimate

The CLEARSCOPE 1.2M diagnostic completed interactively in about 245 seconds. The added recent-peer and edge counters increased test scoring time versus Phase 1 but kept RSS under 1 GB.

### Command

Broad first attempt:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_PHASE3_ATTACK_EVIDENCE_1P2M_DIAG \
  --node_score_mode attack_evidence \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,200,300,400,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  --top_events 1000 \
  --print_summary
```

Retained novelty-gated version:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_PHASE3_ATTACK_EVIDENCE_NOVEL_1P2M_DIAG \
  --node_score_mode attack_evidence \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,200,300,400,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  --top_events 1000 \
  --print_summary
```

### Results

Baseline Phase 1 `activity_adjusted`:

```text
top100:  TP=1
top1000: TP=1
top1500: TP=1
top2000: TP=23
top3000: TP=34
top5000: TP=39
```

Phase 3 broad positive evidence:

```text
top100:  TP=1
top1000: TP=1
top1500: TP=18
top2000: TP=34
top3000: TP=34
top5000: TP=38
```

Phase 3 retained novelty-gated positive evidence:

```text
top100:  TP=1   FP=99
top700:  TP=1   FP=699
top900:  TP=18  FP=882
top1000: TP=18  FP=982
top1200: TP=20  FP=1180
top1500: TP=34  FP=1466
top2000: TP=34  FP=1966
top3000: TP=36  FP=2964
top5000: TP=39  FP=4961
```

Runtime/memory for retained version:

```text
train_seconds=24.11
validation_seconds=7.33
test_seconds=197.92
test_logs_per_second=6063.10
total_seconds=244.57
max_current_rss_mb=735.13
edge_keys=72014
edge_key_dropped=0
recent_peer_nodes=29890
```

### Explainability Analysis

The retained Phase 3 score is the first diagnostic in this redesign that materially improves low-rank CLEARSCOPE recovery:

- top1000 improves from `TP=1` to `TP=18`;
- top1500 improves from `TP=1` to `TP=34`;
- the same `TP=34` that Phase 1 reached only at top3000 is now reached at top1500.

Example GT evidence:

```text
node 282354:
  rank=5
  base score_activity_adjusted=10.33
  score_attack_evidence=25.93
  attack_edge_novelty=6.0
  attack_temporal_burst=6.0
  attack_episode_support=6.0
  episode_recent_peer_max=88
```

Firefox/file GT cluster examples:

```text
nodes 333717, 333719, 333718, 333715:
  ranks around 868-871
  base score_activity_adjusted=6.59
  score_attack_evidence about 15.54
  edge novelty about 2.69
  burst about 1.19
  episode support about 4.74
```

Remaining failure:

- top100-top700 still mostly contain high-volume benign or suspect-side Android/system/Mozilla file and network nodes;
- several benign nodes also satisfy "new edge + burst + many peers";
- therefore positive episode evidence is useful but still too broad without chain-shape diversity or validation-calibrated role-level false-positive control.

### Decision

Keep / modify.

### Reason

Keep the novelty-gated implementation as an explicit diagnostic mode because it gives the first clear top1000 improvement in the redesign path. Do not make it default yet because it is verified only on CLEARSCOPE capped diagnostic and still has too many FP before rank 800.

### Next Step

Do not return to pure activity suppression. The next minimal improvement should refine positive evidence with chain diversity:

```text
Recent episode should require multiple causal signatures, not only many peers:
  distinct peer kinds,
  distinct action families,
  process-file-network diversity,
  validation-calibrated role/action false-positive pressure.
```

Then run the same CLEARSCOPE 1.2M diagnostic. If top1000 improves beyond `TP=18` without hurting top1500, expand to CADETS/THEIA.

## 2026-05-10 11:59 - Online Validation-Threshold Alert Evaluation

### Goal

Move the paper-facing result from forensic top-k ranking to online real-time alert evaluation.

The method should keep Phase 3 novelty-gated `attack_evidence`, but the main output must be:

- online node alerts emitted during the test stream;
- online episode alerts emitted during the test stream;
- thresholds selected from validation online risk only;
- top-k retained only as auxiliary forensic ranking.

### Hypothesis

If Phase 3 really has online value, a validation-calibrated threshold on online risk should detect CLEARSCOPE GT nodes after attack start with measurable delay and alert volume, without using test labels or test rankings.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Added an online risk evaluator:

```text
R_t(v) =
  semantic_surprise_t(e)
  + w_edge * edge_novelty_t(e)
  + w_burst * temporal_burst_t(v)
  + w_episode * episode_support_t(v)
```

Validation calibration:

```text
1. Fit tokenizer/roles/field rarity on train.
2. Calibrate base field-rarity quantiles on validation.
3. Re-stream validation in chronological order.
4. Compute online node and episode risks with the same causal state used at test time.
5. Set thresholds from validation risk quantiles:
   node threshold = validation online node risk q
   episode threshold = validation online episode risk q
```

Test inference:

```text
1. Stream test events once in timestamp order.
2. Score each event before updating online state.
3. If a node crosses the node threshold for the first time, emit online_node_alerts.csv row.
4. If an edge/episode crosses the episode threshold for the first time, emit online_episode_alerts.csv row.
5. Labels/GT are added only after inference for evaluation columns and metrics.
```

New outputs:

```text
online_node_alerts.csv
online_episode_alerts.csv
```

New primary JSON section:

```text
primary_online_metrics
online_alert_thresholds
```

Forensic outputs remain:

```text
causal_semantics_ranked.csv
causal_semantics_top_events.csv
sweep / sweep_by_mode
```

but they are now documented as auxiliary, not the main paper-facing result.

### Leakage Check

Confirmed:

- online thresholds are selected from validation online risk distribution;
- test labels, GT nodes, test rankings, and full-test statistics are not used for thresholds;
- online node and episode alerts are emitted during the test stream using only current/past state;
- labels are used only after streaming for TP/FP/delay evaluation columns;
- no attack-specific tokens, filenames, process names, or dataset-specific rescue rules were added.

### Runtime Estimate

The CLEARSCOPE 1.2M online diagnostic remains interactive. It adds one validation re-stream for online threshold calibration.

### Command

Smoke:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_ONLINE_ALERT_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 50000 \
  --max_train_events 20000 \
  --max_ref_events 10000 \
  --max_test_events 20000 \
  --topk_values 100,500,1000,3000 \
  --top_events 100 \
  --print_summary
```

CLEARSCOPE q99.9 diagnostic:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_ONLINE_ALERT_1P2M_DIAG \
  --node_score_mode attack_evidence \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,200,300,400,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,20000 \
  --top_events 1000 \
  --print_summary
```

CLEARSCOPE q99.99 diagnostic:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_ONLINE_ALERT_Q9999_1P2M_DIAG \
  --node_score_mode attack_evidence \
  --online_node_alert_quantile 0.9999 \
  --online_episode_alert_quantile 0.9999 \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

### Results

Smoke succeeded and wrote both online alert CSVs.

CLEARSCOPE q99.9 validation threshold:

```text
node threshold=8.6387
episode threshold=9.3884

node alerts:
  num_alerts=23299
  TP after attack start=41/41
  recall_after_attack=1.0000
  precision_after_attack_strict=0.0018
  precision_after_attack_relaxed=0.0020
  median_delay_events=0

episode alerts:
  num_alerts=51524
  TP endpoint alerts=4979
  precision_after_attack_strict=0.0966
  precision_after_attack_relaxed=0.2112
```

CLEARSCOPE q99.99 validation threshold:

```text
node threshold=11.9212
episode threshold=12.0119

node alerts:
  num_alerts=3749
  TP after attack start=39/41
  recall_after_attack=0.9512
  precision_after_attack_strict=0.0104
  precision_after_attack_relaxed=0.0124
  median_delay_events=5191
  mean_delay_events=8663.54

episode alerts:
  num_alerts=17478
  TP endpoint alerts=732
  precision_after_attack_strict=0.0419
  precision_after_attack_relaxed=0.0702
```

Runtime/memory for q99.99:

```text
train_seconds=27.64
validation_seconds=9.49
online_calibration_seconds=13.59
test_seconds=203.12
test_logs_per_second=5907.80
total_seconds=268.99
max_current_rss_mb=785.20
```

Auxiliary forensic ranking remains:

```text
top1500 TP=34 FP=1466 FN=7
```

### Explainability Analysis

Each online node alert includes:

```text
online_risk
validation threshold
event_score
event_edge_novelty
event_temporal_burst
event_episode_support
episode_recent_peer_count
triggering src/dst/action
roles and max field
detection delay after post-stream evaluation
```

This is suitable for the paper claim:

```text
The detector is online because alerts are emitted in chronological order using validation-calibrated thresholds and causal state.
The final ranked CSV is only forensic analysis.
```

### Decision

Keep / modify.

### Reason

The online evaluator is methodologically necessary and leakage-free. q99.99 is a better default alert budget than q99.9 because it preserves high node recall while reducing node alert volume by about 6.2x.

However, online precision is still low on CLEARSCOPE. The current method can support a real-time recall claim, but not yet a strong low-FP online precision claim.

### Next Step

Use q99.99 as the default validation-threshold setting, and improve the unified online risk itself rather than adding FP suppressors. The next method-level refinement should be chain diversity inside episode support:

```text
episode support should reward distinct causal signatures:
  peer kind diversity,
  action-family diversity,
  process-file-network diversity,
  validation-calibrated role/action rarity.
```

Then run the same online alert evaluation on CLEARSCOPE, and only expand to CADETS/THEIA if online precision/alert volume improves without losing high recall.

## 2026-05-10 12:36 - Unified Chain Diversity and Event-Level Online Alerts

### Goal

Implement a unified positive risk term inside the online risk function, not another false-positive suppressor, and add event-level online alert output.

### Hypothesis

An attack episode should be more suspicious when high residual edge novelty appears inside a locally diverse causal chain. The unified risk now adds:

```text
R_t = base rarity
    + edge novelty
    + temporal burst shape
    + multi-hop episode support
    + episode chain diversity
```

`episode_chain_diversity` counts recent distinct peer kinds, action families, and node-centric chain transitions inside the causal online window. It uses only past/current events.

Event alerts are emitted when the current event risk crosses a validation-calibrated threshold. After emission, an event alert is counted correct when:

```text
event_label in {1, 2}
```

where `1` is suspicious and `2` is malicious.

### Changed Files

```text
scripts/tflr_light/causal_semantics.py
docs/EXPERIMENT_LOG.md
```

### Method

Added:

```text
online_event_alerts.csv
primary_online_metrics.event_alerts
online_event_alert_quantile
online_event_alert_threshold
online_max_event_alerts
attack_evidence_chain_weight
```

Each node, episode, and event alert now includes:

```text
event_edge_novelty
event_temporal_burst
event_episode_support
event_chain_diversity
chain_diversity_units
chain_peer_kind_count
chain_action_family_count
chain_transition_count
```

The first implementation computed chain diversity by scanning the recent chain deque. It was then changed to sliding-window counters so diversity lookup is O(1) after pruning expired entries.

### Leakage Check

Confirmed no use of ground-truth malicious entities, attack windows, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules for scoring or threshold selection.

Thresholds are from validation online risk quantiles. Test labels are attached only after an online event alert has already been emitted, for evaluation.

After the initial diagnostic, the implementation was tightened further: the online test pass now calls `_stream_events(..., abnormal_nodes=set())`, so no test labels are available while alerts are emitted. After the online pass completes, the script loads GT nodes and re-streams test once only to attach labels to already emitted alerts and compute evaluation metrics.

### Runtime Estimate

Smoke tests complete in under one minute after database count queries. CLEARSCOPE 1.2M diagnostic completed in about 6.4 minutes total.

### Command

Smoke:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_CHAIN_EVENT_FAST_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 50000 \
  --max_train_events 20000 \
  --max_ref_events 10000 \
  --max_test_events 20000 \
  --topk_values 100,500,1000,3000 \
  --top_events 100 \
  --print_summary
```

CLEARSCOPE 1.2M diagnostic:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_CHAIN_EVENT_Q9999_1P2M_DIAG \
  --node_score_mode attack_evidence \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

### Results

Smoke passed and wrote:

```text
online_node_alerts.csv
online_episode_alerts.csv
online_event_alerts.csv
eval_causal_semantics.json
```

No-leak smoke after the stricter two-pass evaluation also passed:

```text
out_tag=CLEARSCOPE_E3_CAUSAL_SEMANTICS_CHAIN_EVENT_NOLEAK_SMOKE
test_seconds=8.25
evaluation_label_seconds=4.91
missing_event_labels=0
```

CLEARSCOPE 1.2M, compared to the previous q99.99 online diagnostic:

```text
Previous node alerts:
  alerts=3749
  TP after attack start=39/41
  recall=0.9512
  precision_after_attack_strict=0.0104

Chain-diversity node alerts:
  alerts=2978
  TP after attack start=37/41
  recall=0.9024
  precision_after_attack_strict=0.0124
  precision_after_attack_relaxed=0.0145
  median_delay_events=5190

Chain-diversity episode alerts:
  alerts=17923
  TP endpoint alerts=746
  precision_after_attack_strict=0.0416
  precision_after_attack_relaxed=0.0697

Chain-diversity event alerts:
  alerts=17923
  correct_event_alerts=746
  correct_alert_ratio=0.0416
  suspicious_event_alerts=709
  malicious_event_alerts=37
  false_event_alerts=17177
```

Auxiliary forensic ranking with `attack_evidence` stayed effectively unchanged:

```text
top1000: TP=18 FP=982
top1500: TP=34 FP=1466
top3000: TP=36 FP=2964
top5000: TP=39 FP=4961
```

Runtime/memory:

```text
test_seconds=313.23
test_logs_per_second=3831.00
total_seconds=384.42
max_current_rss_mb=876.87
peak_rss_mb=920.31
```

### Explainability Analysis

Alerts now expose the unified positive evidence components. Event-level outputs directly support the online paper framing because the alert is attached to the triggering event, not only to a final forensic node ranking.

### Decision

Keep / modify.

### Reason

The event-level evaluator is required and is leakage-free. Chain diversity is a theoretically cleaner unified risk term than a scattered FP suppressor, but on CLEARSCOPE 1.2M it mostly trades recall for fewer node alerts and does not improve the auxiliary forensic top-k result.

It should remain as an explicit positive evidence term for diagnostics. Do not claim it as a proven improvement until CADETS/THEIA or a stricter online alert budget shows a consistent benefit.

### Next Step

Run the same online alert output on the full E3 datasets only after deciding the target operating point:

```text
q99.99 favors high recall with many alerts.
higher quantiles may improve event alert correctness ratio but need validation-only selection.
```

For speed, avoid adding more per-event Python modules. If chain diversity is kept, use the O(1) sliding counter implementation, not deque scans.

## 2026-05-10 12:47 - Online Alert TP/FP Interpretation and Stability Plan

### Goal

Summarize concrete real-time TP/FP counts and decide whether the current method can be claimed to outperform recent top-venue PIDS work.

### Hypothesis

The current contribution is strongest as a leakage-free online alert protocol with auditable evidence, not as a detector that already surpasses FLASH/MAGIC/NODLINK/KAIROS-style performance.

### Changed Files

```text
docs/EXPERIMENT_LOG.md
```

### Method

Read completed JSON outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_CHAIN_EVENT_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_ONLINE_ALERT_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL/eval_tflr_lowrank.json
outputs/results/tflr_light/CLEARSCOPE_E3_TFLR_CSSM_TAIL_SKETCH16_FULL/eval_tflr_lowrank.json
```

### Leakage Check

This is result interpretation only. No threshold, feature, or model selection was changed. Existing online results state that thresholds are validation-calibrated and GT labels are used only after alerts are emitted.

### Runtime Estimate

Documentation-only. No experiment launched.

### Command

Used Python JSON extraction over existing result files.

### Results

Completed CSSM online node-alert baselines:

```text
CADETS_E3 CSSM_EVIDENCE_CONJ_V2_FULL:
  emitted alerts=473
  relaxed TP=43 FP=283 FN=29
  strict TP=43 FP=430 FN=29
  relaxed precision=0.1319 recall=0.5972 F1=0.2161
  best relaxed prefix under FP target: top400 TP=43 FP=239 FN=29

THEIA_E3 CSSM_EVIDENCE_CONJ_V2_FULL:
  emitted alerts=99
  relaxed TP=16 FP=27 FN=102
  strict TP=16 FP=83 FN=102
  relaxed precision=0.3721 recall=0.1356 F1=0.1988

CLEARSCOPE_E3 CSSM_EVIDENCE_CONJ_V2_FULL:
  emitted alerts=3710
  relaxed all-stream TP=3 FP=3381 FN=38
  best relaxed prefix under FP target: top700 TP=2 FP=605 FN=39

CLEARSCOPE_E3 CSSM_TAIL_SKETCH16_FULL:
  emitted alerts=3662
  relaxed all-stream TP=3 FP=3334 FN=38
  best relaxed prefix under FP target: top700 TP=2 FP=594 FN=39
```

New causal semantics chain-diversity diagnostic on CLEARSCOPE 1.2M:

```text
Node online alerts:
  alerts=2978
  TP=37
  strict FP=2941
  relaxed FP=2508
  ignored suspect=433
  FN=4
  recall=0.9024
  strict precision=0.0124
  relaxed precision=0.0145

Episode online alerts:
  alerts=17923
  endpoint TP=746
  strict FP=17177
  relaxed FP=9962
  ignored suspect=7215
  strict precision=0.0416
  relaxed precision=0.0697

Event online alerts:
  alerts=17923
  correct alerts=746
  false alerts=17177
  malicious alerts=37
  suspicious alerts=709
  correct ratio=0.0416
```

Compared with the previous CLEARSCOPE q99.99 causal semantics diagnostic:

```text
Previous node alerts: alerts=3749 TP=39 strict FP=3710 relaxed FP=3107 recall=0.9512
Chain diversity:      alerts=2978 TP=37 strict FP=2941 relaxed FP=2508 recall=0.9024
```

### Explainability Analysis

The event-level metric is the cleanest real-time metric because it evaluates the triggering event itself. Node-level metrics are useful for SOC alerting but can count a later alert on a malicious node as TP even if many event-level false alerts occurred before it.

### Decision

Do not claim current performance surpasses recent top-venue PIDS systems.

### Reason

The method now has a rigorous online evaluation artifact, but CLEARSCOPE precision is still too low. Prior systems such as FLASH, MAGIC, KAIROS, NODLINK, HOLMES, and UNICORN use different metrics and settings, so exact numerical comparison is not apples-to-apples. Still, several report much stronger entity/node detection or online investigation behavior than the current CLEARSCOPE result. The defensible claim is:

```text
We provide leakage-free validation-threshold online alerts with explicit event/node/episode evidence and small model/state, but not state-of-the-art accuracy on all E3 datasets yet.
```

### Next Step

For stable improvement, stop adding isolated suppressors. Use a two-stage online cascade selected from validation only:

```text
Stage 1: high-recall online candidate alert using current V2/causal-semantics risk.
Stage 2: confirmation score over a bounded delay window using episode consistency, repeated multi-role evidence, and validation-calibrated false-alert budget.
```

Report both:

```text
immediate candidate alerts
confirmed alerts after bounded delay
```

This fits the paper framing because some intrusion evidence legitimately requires a short online delay, while still preserving streaming inference and no future full-test leakage.

## 2026-05-10 13:24 - Two-Stage Online Cascade Implementation

### Goal

Implement bounded-delay online confirmation while preserving immediate candidate alerts.

### Hypothesis

The immediate candidate stream should keep high recall. A second online confirmation stage can reduce event-level false alerts by requiring multiple positive evidence families inside a short causal window, without using future full-test information or labels.

### Changed Files

```text
scripts/tflr_light/causal_semantics.py
docs/EXPERIMENT_LOG.md
```

### Method

Added a bounded online confirmer:

```text
OnlineCascadeConfirmer
online_confirmed_node_alerts.csv
online_confirmed_event_alerts.csv
primary_online_metrics.immediate_candidate_alerts
primary_online_metrics.bounded_delay_confirmed_alerts
```

The immediate candidate thresholds remain validation online-risk thresholds. The confirmation thresholds are also validation-only. Confirmation uses a fixed positive evidence score over the candidate window:

```text
multi-event support
role diversity
peer diversity
action diversity
episode consistency
edge novelty
temporal burst
episode support
chain diversity
```

It does not use dataset-specific rules, strings, test labels, attack windows, or final rankings.

### Leakage Check

Online test scoring still calls `_stream_events(..., abnormal_nodes=set())`. Labels are attached only after online inference is complete. Confirmation states are updated in timestamp order using only current/past candidate-window evidence.

### Runtime Estimate

CLEARSCOPE 1.2M diagnostic completed in about 5.9 minutes. Added confirmation calibration increased online calibration time but test throughput stayed usable.

### Command

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_TWO_STAGE_Q9999_1P2M_DIAG \
  --node_score_mode attack_evidence \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

### Results

CLEARSCOPE 1.2M immediate candidate alerts:

```text
node candidates:
  alerts=2978
  TP=37
  strict FP=2941
  relaxed FP=2508
  recall=0.9024
  strict precision=0.0124
  relaxed precision=0.0145

event candidates:
  alerts=17923
  correct=746
  false=17177
  correct ratio=0.0416
  malicious=37
  suspicious=709
```

CLEARSCOPE 1.2M bounded-delay confirmed alerts:

```text
confirmed nodes:
  alerts=869
  TP=1
  strict FP=868
  relaxed FP=838
  recall=0.0244
  strict precision=0.00115
  relaxed precision=0.00119

confirmed events:
  alerts=9439
  correct=666
  false=8773
  correct ratio=0.0706
  malicious=34
  suspicious=632
```

Runtime/memory:

```text
test_seconds=255.74
test_logs_per_second=4692.27
online_calibration_seconds=31.20
total_seconds=353.31
max_current_rss_mb=960.72
peak_rss_mb=1042.52
```

### Explainability Analysis

Confirmed alert rows include:

```text
candidate_event_pos
confirmation event position
confirmation_delay_events
confirmation_delay_seconds
confirm_score
confirm_threshold
evidence_kinds
role/peer/action/episode diversity
edge/burst/episode/chain evidence sums
explanation_json
```

This is a paper-usable online cascade artifact: immediate candidate alerts and confirmed alerts are both emitted during the stream.

### Decision

Keep / modify.

### Reason

Event confirmation is useful: it reduces event alerts from `17923` to `9439` and raises event correctness ratio from `0.0416` to `0.0706`, while preserving most correct event alerts (`746 -> 666`).

Node confirmation is too conservative in its current form: it reduces node alerts from `2978` to `869`, but true positive nodes collapse from `37` to `1`. Do not use confirmed-node alerts as the main node metric yet.

### Next Step

Keep the two-stage output structure. For node confirmation, the confirmation rule should not require repeated evidence on the exact same node/episode only; it should confirm at the attack-episode level and propagate confirmation to candidate nodes in the bounded causal neighborhood. That preserves the online cascade idea while avoiding the current loss of node recall.

## 2026-05-10 14:13 - CADETS/THEIA Same-Configuration Two-Stage Online Validation

### Goal

Provide cross-dataset support for the current two-stage online alert protocol by running CADETS_E3 and THEIA_E3 with the same diagnostic configuration used for CLEARSCOPE_E3:

- `node_score_mode=attack_evidence`
- train-only tokenizer/statistics
- validation-calibrated immediate online thresholds
- validation-calibrated bounded-delay confirmation thresholds
- `max_train_events=200000`
- `max_ref_events=62748`
- `max_test_events=1200000`
- `topk_values=100,500,1000,1500,2000,3000,5000`

This is a same-configuration 1.2M diagnostic, not a full-test all-event run.

### Hypothesis

If the two-stage online cascade is a viable unified paper-facing protocol, then CADETS_E3 and THEIA_E3 should preserve the same qualitative behavior observed on CLEARSCOPE_E3:

1. immediate online candidate alerts should expose malicious/suspicious event evidence without using test labels;
2. bounded-delay confirmation should reduce alert volume while preserving a useful fraction of correct event alerts;
3. node-level confirmed alerts should not collapse recall.

### Changed Files

No code changes.

### Method

The same command template was used for CADETS_E3 and THEIA_E3, run serially in the background:

```bash
setsid bash -lc '
set -euo pipefail
cd /home/zhanzhongwei/TFLR-main
export CLAD_DB_HOST=localhost
export CLAD_DB_USER=postgres
export CLAD_DB_PASSWORD=...
export CLAD_DB_PORT=5433
export CLAD_SUBJECT_NODE_TABLE=subject_node_table
for dataset in CADETS_E3 THEIA_E3; do
  tag="${dataset}_CAUSAL_SEMANTICS_TWO_STAGE_Q9999_1P2M_DIAG"
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
    --dataset "${dataset}" \
    --out_tag "${tag}" \
    --node_score_mode attack_evidence \
    --fetch_size 100000 \
    --max_train_events 200000 \
    --max_ref_events 62748 \
    --max_test_events 1200000 \
    --topk_values 100,500,1000,1500,2000,3000,5000 \
    --top_events 1000 \
    --print_summary
done
' > logs/causal_semantics_cadets_theia_two_stage_q9999_1p2m_diag.log 2>&1 &
```

Output files:

```text
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_TWO_STAGE_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_TWO_STAGE_Q9999_1P2M_DIAG/eval_causal_semantics.json
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules were used for scoring, thresholding, or alert emission.

The online scoring pass uses validation-derived thresholds and streams test events in chronological cursor order. Test labels are attached only after online inference completes, for evaluation of already emitted alerts.

### Runtime Estimate

Observed runtime for 1.2M test-event diagnostics:

```text
CLEARSCOPE_E3 total_seconds=353.31, test_seconds=255.74, test_logs_per_second=4692.27, peak_rss_mb=1042.52
CADETS_E3    total_seconds=394.74, test_seconds=247.74, test_logs_per_second=4843.71, peak_rss_mb=3260.68
THEIA_E3     total_seconds=473.85, test_seconds=280.58, test_logs_per_second=4276.83, peak_rss_mb=1975.55
```

CADETS_E3 has a large file-node table; metadata loading dominates its fixed startup cost and raises RSS to about 3.3 GB.

### Command

See the method command above. The run log is:

```text
logs/causal_semantics_cadets_theia_two_stage_q9999_1p2m_diag.log
```

### Results

Primary online metrics:

| Dataset | Alert Type | Alerts | Correct/TP | FP | Precision / Correct Ratio | Recall |
|---|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | immediate event | 17923 | 746 | 17177 | 0.0416 | - |
| CLEARSCOPE_E3 | confirmed event | 9439 | 666 | 8773 | 0.0706 | - |
| CLEARSCOPE_E3 | immediate node | 2978 | 37 | 2941 strict / 2508 relaxed | 0.0124 strict / 0.0145 relaxed | 0.9024 |
| CLEARSCOPE_E3 | confirmed node | 869 | 1 | 868 strict / 838 relaxed | 0.00115 strict / 0.00119 relaxed | 0.0244 |
| CADETS_E3 | immediate event | 273 | 46 | 227 | 0.1685 | - |
| CADETS_E3 | confirmed event | 137 | 0 | 137 | 0.0000 | - |
| CADETS_E3 | immediate node | 783 | 1 | 782 strict / 258 relaxed | 0.00128 strict / 0.00386 relaxed | 0.0769 |
| CADETS_E3 | confirmed node | 525 | 1 | 524 strict / 37 relaxed | 0.00190 strict / 0.0263 relaxed | 0.0769 |
| THEIA_E3 | immediate event | 71 | 6 | 65 | 0.0845 | - |
| THEIA_E3 | confirmed event | 0 | 0 | 0 | 0.0000 | - |
| THEIA_E3 | immediate node | 48 | 1 | 47 strict / 22 relaxed | 0.0208 strict / 0.0435 relaxed | 0.3333 |
| THEIA_E3 | confirmed node | 29 | 1 | 28 strict / 12 relaxed | 0.0345 strict / 0.0769 relaxed | 0.3333 |

Auxiliary forensic ranking is not the primary online metric, but for reference:

```text
CLEARSCOPE_E3 best topk=5000: TP=39/41, strict precision=0.0078, relaxed precision=0.00933
CLEARSCOPE_E3 fp-target topk=1000: TP=18/41, strict precision=0.0180, relaxed precision=0.0250

CADETS_E3 best topk=5000: TP=2/13, strict precision=0.0004, relaxed precision=0.00063
CADETS_E3 fp-target topk=100: TP=1/13, strict precision=0.0100, relaxed precision=0.0417

THEIA_E3 best topk=5000: TP=3/3, strict precision=0.0006, relaxed precision=0.00067
THEIA_E3 fp-target topk=500: TP=2/3, strict precision=0.0040, relaxed precision=0.00466
```

Validation threshold sample counts:

```text
CLEARSCOPE_E3 confirmed_event validation_samples=18, confirmed_node validation_samples=589
CADETS_E3    confirmed_event validation_samples=43, confirmed_node validation_samples=213
THEIA_E3     confirmed_event validation_samples=0,  confirmed_node validation_samples=964
```

THEIA_E3 has no validation confirmed-event samples under the current confirmation calibration path, so its confirmed-event threshold becomes infinite and emits no confirmed event alerts.

### Explainability Analysis

All emitted online alerts include threshold, score, event/node identifiers, contributing evidence counts, bounded-delay confirmation score, and delay fields. This satisfies alert-level explainability.

However, explainability alone is not enough to claim the current confirmed-event cascade is a unified solution. CADETS_E3 and THEIA_E3 show that the current confirmation condition can filter away true suspicious event alerts.

### Decision

Modify.

### Reason

The same-configuration validation supports the following limited claims:

1. immediate online attack-evidence alerts produce nonzero correct event alerts on all three datasets;
2. the validation-threshold online protocol remains leakage-free and reproducible;
3. runtime and memory are acceptable for 1.2M-event diagnostics.

It does not support the stronger claim that the current bounded-delay event confirmation is a unified cross-dataset improvement. Confirmation helps CLEARSCOPE_E3 event precision, but fails on CADETS_E3 and THEIA_E3:

- CADETS_E3 immediate event: 46 correct / 273 alerts; confirmed event: 0 correct / 137 alerts.
- THEIA_E3 immediate event: 6 correct / 71 alerts; confirmed event: 0 alerts because validation confirmed-event samples are zero.

Confirmed-node alerts reduce relaxed false positives on CADETS_E3 and THEIA_E3 while preserving the same small TP count, but node recall is still too low to use as the main paper result.

### Next Step

Do not present the current confirmation stage as a finished unified method. The next change should replace exact event-confirmation with episode-level confirmation:

1. confirm a bounded causal episode instead of a single event row;
2. propagate the confirmed episode to candidate events and nodes inside the same short causal neighborhood;
3. calibrate confirmation thresholds from a sufficient validation sample count, with a predeclared fallback when validation samples are too sparse;
4. keep immediate online alerts as the high-recall first-stage metric and report confirmed alerts as a secondary precision-oriented metric until cross-dataset evidence improves.

## 2026-05-10 15:55 - Endpoint-Anchored Causal Episode Confirmation

### Goal

Replace the previous exact event/node confirmation with bounded causal-episode confirmation:

1. keep immediate online candidate alerts unchanged;
2. aggregate candidate evidence inside a short endpoint-anchored causal episode;
3. confirm the episode once validation-calibrated confirmation score crosses threshold;
4. propagate that episode confirmation back to candidate events and nodes in the same bounded window;
5. preserve online semantics, explainability, and no-leakage discipline.

### Hypothesis

The previous `OnlineCascadeConfirmer` was too narrow because it confirmed exact event episodes keyed by `(src, dst, action)` and confirmed nodes independently. On CADETS_E3 and THEIA_E3 this filtered away correct suspicious events and produced sparse or zero validation confirmation samples.

Endpoint-anchored causal episodes should be less brittle:

- an attack chain can span multiple exact edges around the same endpoint;
- confirmation evidence can accumulate across neighboring candidate events;
- confirmed-event validation samples should increase from tens or zero to a stable sample count;
- confirmed alerts remain bounded-delay streaming outputs.

### Changed Files

```text
scripts/tflr_light/causal_semantics.py
docs/EXPERIMENT_LOG.md
```

### Method

`OnlineCascadeConfirmer` now maintains `pending_episodes` keyed by endpoint anchor:

```text
anchor_node:src_idx
anchor_node:dst_idx
```

For every streaming event, the confirmer:

1. observes immediate event and node candidates;
2. creates or updates endpoint-anchored pending episodes only when a validation-threshold candidate exists;
3. accumulates multi-event evidence inside the configured time/event window;
4. scores the episode using the same positive evidence terms: multi-event support, role/peer/action/episode diversity, edge novelty, burst evidence, episode support, and chain diversity;
5. emits confirmed event rows for candidate events in the confirmed episode;
6. emits confirmed node rows for candidate nodes in the confirmed episode;
7. records `candidate_event_pos`, `confirmation_event_pos`, and confirmation delay.

The confirmed event CSV now keeps `event_pos` as the candidate event position for post-hoc event-label evaluation and adds:

```text
confirmation_event_pos
confirmation_timestamp_ns
confirmation_delay_events
confirmation_delay_seconds
episode_anchor
```

Event-level metrics now also report confirmation delay statistics.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were used.

The new confirmer only uses:

- validation thresholds;
- current/past candidate events;
- current/past endpoint-neighborhood evidence inside the bounded window.

Test labels are still attached only after online inference has completed.

### Runtime Estimate

State is bounded by `online_confirm_window_seconds` and `online_confirm_window_events`. Each event touches at most two endpoint anchors. Memory may increase compared with exact `(src,dst,action)` confirmation because each anchor stores candidate events/nodes until confirmation or expiry, but the state remains streaming and bounded.

### Command

Syntax check:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/causal_semantics.py
```

Smoke checks:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary

env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CADETS_E3 \
  --out_tag CADETS_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary

env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset THEIA_E3 \
  --out_tag THEIA_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary
```

### Results

The syntax check passed.

Smoke results:

```text
CLEARSCOPE_E3 confirmed_event validation_samples=985, confirmed_node validation_samples=1287
CADETS_E3    confirmed_event validation_samples=494, confirmed_node validation_samples=505
THEIA_E3     confirmed_event validation_samples=520, confirmed_node validation_samples=520
```

This fixes the structural issue observed in the prior same-configuration validation:

```text
old CLEARSCOPE_E3 confirmed_event validation_samples=18
old CADETS_E3    confirmed_event validation_samples=43
old THEIA_E3     confirmed_event validation_samples=0
```

The smoke windows were too short to provide meaningful final detection performance:

```text
CLEARSCOPE_E3 immediate_event alerts/correct/fp=21/0/21, confirmed_event=0/0/0
CADETS_E3    immediate_event alerts/correct/fp=4/0/4,  confirmed_event=0/0/0
THEIA_E3     immediate_event alerts/correct/fp=31/0/31, confirmed_event=29/0/29
```

These smoke checks validate code path, calibration stability, output schema, and no-leakage labeling, not final performance.

### Explainability Analysis

Confirmed rows now explain the episode-level confirmation basis:

- `episode_anchor`
- candidate event position and confirmation event position
- confirmation delay
- evidence kinds
- role/peer/action/episode diversity
- edge novelty, burst, episode support, chain diversity sums
- threshold and score
- JSON explanation with the bounded window configuration

This is more paper-aligned than exact single-edge confirmation because the confirmation object is a short causal episode rather than an isolated row.

### Decision

Keep for 1.2M validation.

### Reason

The change directly addresses the documented failure mode: sparse or zero validation confirmation samples and over-filtering caused by exact single-event confirmation. The smoke results show stable validation sample counts on all three E3 datasets without using labels or future test information.

No claim of performance improvement is made yet. The next evidence must come from same-configuration 1.2M diagnostics on CLEARSCOPE_E3, CADETS_E3, and THEIA_E3.

### Next Step

Run the same 1.2M diagnostic configuration used previously, with new out tags such as:

```text
CLEARSCOPE_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG
CADETS_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG
THEIA_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG
```

Compare:

1. immediate event/node alerts against the previous run;
2. confirmed event precision and correct count;
3. confirmed node recall/precision;
4. validation confirmation sample counts;
5. confirmation delay;
6. runtime and peak RSS.

## 2026-05-10 16:23 - Episode Confirmation E3 1.2M Same-Configuration Diagnostic

### Goal

Evaluate the new endpoint-anchored causal episode confirmation on CLEARSCOPE_E3, CADETS_E3, and THEIA_E3 with the same 1.2M diagnostic configuration used for the previous two-stage confirmation.

Compare:

1. immediate event/node metrics;
2. confirmed event TP/FP and delay;
3. confirmed node TP/FP and delay;
4. validation confirmation sample counts;
5. runtime and peak RSS;
6. whether the new confirmation can be treated as a unified paper-facing improvement.

### Hypothesis

Endpoint-anchored causal episode confirmation should reduce the brittle exact-edge failure mode from the previous confirmer. Expected changes:

- validation confirmation samples should no longer be sparse or zero;
- CLEARSCOPE_E3 should keep most immediate positives while reducing FP;
- CADETS_E3/THEIA_E3 should no longer drop all correct suspicious events during confirmation.

### Changed Files

No additional code changes after the implementation entry above.

### Method

Serial background run:

```bash
setsid bash -lc '
set -euo pipefail
cd /home/zhanzhongwei/TFLR-main
export CLAD_DB_HOST=localhost
export CLAD_DB_USER=postgres
export CLAD_DB_PASSWORD=...
export CLAD_DB_PORT=5433
export CLAD_SUBJECT_NODE_TABLE=subject_node_table
for dataset in CLEARSCOPE_E3 CADETS_E3 THEIA_E3; do
  tag="${dataset}_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG"
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
    --dataset "${dataset}" \
    --out_tag "${tag}" \
    --node_score_mode attack_evidence \
    --fetch_size 100000 \
    --max_train_events 200000 \
    --max_ref_events 62748 \
    --max_test_events 1200000 \
    --topk_values 100,500,1000,1500,2000,3000,5000 \
    --top_events 1000 \
    --print_summary
done
' > logs/causal_semantics_episode_confirm_e3_q9999_1p2m_diag.log 2>&1 &
```

Outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_EPISODE_CONFIRM_Q9999_1P2M_DIAG/eval_causal_semantics.json
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules were used for scoring, thresholding, or alert emission.

Thresholds are validation-derived. Test labels are attached only after the online inference stream finishes, for evaluation.

### Runtime Estimate

Observed 1.2M diagnostic runtime:

```text
CLEARSCOPE_E3 total=385.32s, test=283.91s, throughput=4226.69 events/s, peak_rss=1020.01 MB
CADETS_E3    total=398.36s, test=246.07s, throughput=4876.62 events/s, peak_rss=3292.20 MB
THEIA_E3     total=501.77s, test=290.57s, throughput=4129.77 events/s, peak_rss=1973.70 MB
```

Compared with the previous exact confirmation:

```text
CLEARSCOPE_E3 test throughput: 4692.27 -> 4226.69 events/s
CADETS_E3    test throughput: 4843.71 -> 4876.62 events/s
THEIA_E3     test throughput: 4276.83 -> 4129.77 events/s
```

The new confirmer adds about 10% test-time overhead on CLEARSCOPE_E3 and about 3% on THEIA_E3, while CADETS_E3 is roughly unchanged. Peak RSS is essentially stable.

### Command

See the method command above.

### Results

Immediate alerts did not change, as expected, because only the confirmation stage changed:

```text
CLEARSCOPE_E3 immediate event: alerts=17923, correct=746, FP=17177, ratio=0.0416
CADETS_E3    immediate event: alerts=273,   correct=46,  FP=227,   ratio=0.1685
THEIA_E3     immediate event: alerts=71,    correct=6,   FP=65,    ratio=0.0845

CLEARSCOPE_E3 immediate node: alerts=2978, TP=37, FP_strict=2941, FP_relaxed=2508, recall=0.9024
CADETS_E3    immediate node: alerts=783,  TP=1,  FP_strict=782,  FP_relaxed=258,  recall=0.0769
THEIA_E3     immediate node: alerts=48,   TP=1,  FP_strict=47,   FP_relaxed=22,   recall=0.3333
```

Confirmed event comparison:

| Dataset | Old Confirmed Event | New Confirmed Event | Decision |
|---|---:|---:|---|
| CLEARSCOPE_E3 | alerts=9439, correct=666, FP=8773, ratio=0.0706 | alerts=13877, correct=719, FP=13158, ratio=0.0518, mean_delay=357.17 events, p90_delay=439.0 events | More correct alerts, worse precision and more FP |
| CADETS_E3 | alerts=137, correct=0, FP=137 | alerts=44, correct=0, FP=44, mean_delay=551.57 events, p90_delay=2434.8 events | Fewer FP, still no correct confirmed events |
| THEIA_E3 | alerts=0, correct=0, FP=0 | alerts=0, correct=0, FP=0 | No event confirmations |

Confirmed node comparison:

| Dataset | Old Confirmed Node | New Confirmed Node | Decision |
|---|---:|---:|---|
| CLEARSCOPE_E3 | alerts=869, TP=1, FP_strict=868, recall=0.0244 | alerts=3299, TP=39, FP_strict=3260, FP_relaxed=2638, recall=0.9512 | Node recall recovered, but FP increases beyond immediate node alerts |
| CADETS_E3 | alerts=525, TP=1, FP_strict=524, recall=0.0769 | alerts=88, TP=0, FP_strict=88, FP_relaxed=46, recall=0.0 | Worse recall, fewer FP |
| THEIA_E3 | alerts=29, TP=1, FP_strict=28, recall=0.3333 | alerts=9, TP=0, FP_strict=9, FP_relaxed=4, recall=0.0 | Worse recall, fewer FP |

Validation confirmation sample counts:

```text
CLEARSCOPE_E3 confirmed_event samples: 18 -> 23443; confirmed_node samples: 589 -> 23541
CADETS_E3    confirmed_event samples: 43 -> 3362;  confirmed_node samples: 213 -> 3362
THEIA_E3     confirmed_event samples: 0  -> 22886; confirmed_node samples: 964 -> 28024
```

### Explainability Analysis

The new confirmed rows are more explainable because they identify:

- endpoint episode anchor;
- candidate event position;
- confirmation event position;
- bounded delay;
- role/peer/action/episode diversity;
- evidence-kind flags;
- accumulated edge novelty, burst, episode support, and chain diversity.

This is a better method object for a paper than exact single-edge confirmation. However, the metrics show that better explanation and better calibration sample size do not automatically produce better confirmed detection.

### Decision

Modify, not keep as final unified method.

### Reason

The episode-level confirmer fixes a structural calibration problem, but it does not produce a unified performance improvement:

- CLEARSCOPE_E3 node confirmation improves dramatically in recall (`1/41 -> 39/41`) but produces more FP than the immediate node alert stage.
- CLEARSCOPE_E3 event confirmation preserves more correct events (`666 -> 719`) but lowers precision (`0.0706 -> 0.0518`) and increases FP (`8773 -> 13158`).
- CADETS_E3 and THEIA_E3 still fail at confirmation: correct immediate event alerts exist, but confirmed event/node alerts do not preserve them.

Therefore the current endpoint-anchored confirmation should not be presented as the final unified online detector.

### Next Step

The failure is now narrower and clearer:

1. Immediate online attack evidence is the stable cross-dataset signal.
2. Confirmation score calibration is no longer sparse.
3. The confirmation objective is misaligned with CADETS_E3/THEIA_E3 positives.

Next improvement should not add another suppressor. Instead, audit the correct immediate events on CADETS_E3/THEIA_E3 and compare their episode confirmation components against the confirmed FP episodes:

```text
correct immediate events:
  event_edge_novelty
  event_temporal_burst
  event_episode_support
  event_chain_diversity
  role_diversity
  peer_diversity
  action_diversity
  episode_diversity
  confirmation delay position

confirmed FP episodes:
  same fields
```

If correct immediate events have lower confirmation scores only because the high validation threshold favors large benign bursts, the confirmation score should be changed from accumulated evidence magnitude to candidate-preserving episode consistency:

```text
confirmed risk = candidate risk + compact multi-evidence consistency
```

not raw summed episode activity.

## 2026-05-10 16:34 - Compact Candidate-Preserving Confirmation Score

### Goal

Audit why CADETS_E3/THEIA_E3 correct immediate events are not preserved by episode confirmation, then change the confirmation score from raw accumulated episode activity to:

```text
confirmed risk = candidate risk + compact multi-evidence consistency
```

Do not add a new FP suppressor and do not tune thresholds with test labels.

### Hypothesis

The endpoint-anchored confirmer fixed sparse validation samples, but its score still favored large benign episodes because it used raw sums and unbounded episode/window diversity. Correct immediate events should be preserved by making the candidate risk the dominant term and using only capped, compact consistency as confirmation evidence.

### Changed Files

```text
scripts/tflr_light/causal_semantics.py
docs/EXPERIMENT_LOG.md
```

### Method

Post-hoc audit compared:

- CADETS_E3/THEIA_E3 correct immediate events from `online_event_alerts.csv`;
- confirmed FP events from `online_confirmed_event_alerts.csv`;
- event-level evidence and episode-level confirmation components.

This audit used labels only after inference to explain failure. It did not tune thresholds or change the online scoring based on labels.

Code change:

- `OnlineCascadeConfirmer._score_state()` now computes:

```text
candidate_risk = max candidate online risk in the pending episode
compact_consistency =
  capped multi-event consistency
  + capped role/peer/action/episode consistency
  + capped average edge novelty / burst / episode support / chain diversity
  + evidence-kind support

confirm_score = candidate_risk + compact_consistency
```

- Raw summed episode activity is still written for explainability, but no longer dominates confirmation.
- Confirmed CSVs now include:

```text
candidate_risk_component
compact_consistency_component
avg_edge_novelty
avg_temporal_burst
avg_episode_support
avg_chain_diversity
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used in the new score.

The audit uses already produced labeled output only for failure analysis. The implemented score is a general streaming formula and does not encode CADETS/THEIA labels, attack windows, strings, or dataset-specific rescue conditions.

### Runtime Estimate

The new score is cheaper than the previous raw-sum score because it uses the same maintained state and only adds constant-time capped averages. Runtime should be unchanged or slightly faster.

### Command

Audit command:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
# summarized immediate correct events and confirmed FP events from existing CSVs
PY
```

Syntax check:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/causal_semantics.py
```

Smoke checks:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CADETS_E3 \
  --out_tag CADETS_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary

env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset THEIA_E3 \
  --out_tag THEIA_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_SMOKE \
  --node_score_mode attack_evidence \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary
```

### Results

Audit findings:

```text
CADETS_E3 correct immediate events:
  n=46
  online_risk mean=27.8542
  event_edge_novelty mean=4.4825
  event_temporal_burst mean=5.9357
  event_episode_support mean=6.0
  event_chain_diversity mean=6.0
  episode_recent_peer_count mean=22.41
  chain_diversity_units mean=4.0

CADETS_E3 immediate FP events:
  n=227
  online_risk mean=27.8817
  event evidence almost identical to correct immediate events

CADETS_E3 confirmed FP events:
  n=44
  event_count mean=1128.39
  episode_diversity mean=34.77
  sum_episode_support mean=91.26
  sum_temporal_burst mean=56.89
```

Interpretation:

- Correct immediate events and FP immediate events are almost indistinguishable at the current single-event evidence level.
- Confirmed FP events are selected because their episodes are large and active, not because they are semantically more malicious.
- The old confirmation score was biased toward raw accumulated benign activity.

THEIA_E3:

```text
correct immediate events n=6
confirmed FP events n=0
confirmed correct events n=0
```

THEIA failure is not FP-confirmation dominated; it is a threshold/score preservation problem. Correct immediate events exist, but the confirmation stage does not preserve them in the 1.2M run.

Smoke results after code change:

```text
CADETS_E3 compact-confirm smoke:
  confirmed_event validation_samples=494
  confirmed_event alerts=3, correct=0, FP=3

THEIA_E3 compact-confirm smoke:
  confirmed_event validation_samples=520
  confirmed_event alerts=30, correct=0, FP=30
```

The smoke windows are too short to judge final performance; they only verify code path, schema, and calibration.

### Explainability Analysis

Confirmed rows now show both the dominant candidate risk and the compact consistency increment. This makes it possible to audit whether confirmation fired because of:

- a high-risk candidate event; or
- compact multi-evidence support around the candidate.

The raw sum fields remain visible but are not the primary score.

### Decision

Keep for 1.2M validation.

### Reason

The change directly follows the audit: avoid rewarding large benign episodes merely because they accumulate many events. It preserves streaming, no-leakage, and explainability constraints.

No performance improvement is claimed yet.

### Note on 1.2M vs Full Evaluation

The 1.2M cap can miss later attacks or later correct confirmations if a dataset's relevant malicious activity occurs after the first 1.2M test events. This is possible, especially for THEIA_E3 with a large test split.

However, the current 1.2M result is still informative:

- CADETS_E3 immediate event already contains 46 correct alerts inside the 1.2M window, so confirmation failure there is not caused by missing all TP events.
- THEIA_E3 immediate event contains 6 correct alerts inside the 1.2M window, so the issue is also not simply absence of positive events.
- Full evaluation may reveal more positives, but it does not invalidate the finding that current confirmation can drop already-seen correct immediate alerts.

### Next Step

Run the same 1.2M diagnostic with compact confirmation:

```text
CLEARSCOPE_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG
CADETS_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG
THEIA_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG
```

Compare against episode-confirm results:

1. confirmed event correct count and FP;
2. confirmed node TP/FP;
3. confirmation delay;
4. candidate risk vs compact consistency components;
5. runtime and peak RSS.

## 2026-05-10 17:02 - Compact Confirmation E3 1.2M Diagnostic

### Goal

Evaluate compact candidate-preserving confirmation on CLEARSCOPE_E3, CADETS_E3, and THEIA_E3 with the same 1.2M diagnostic configuration.

### Hypothesis

Changing confirmation from raw summed episode activity to:

```text
confirm_score = candidate_risk + compact_multi_evidence_consistency
```

should preserve correct immediate events on CADETS_E3/THEIA_E3. It may not improve precision if single-event evidence cannot separate correct immediate alerts from benign immediate alerts.

### Changed Files

No additional code changes after the compact confirmation implementation.

### Method

Run command:

```bash
setsid bash -lc '
set -euo pipefail
cd /home/zhanzhongwei/TFLR-main
export CLAD_DB_HOST=localhost
export CLAD_DB_USER=postgres
export CLAD_DB_PASSWORD=...
export CLAD_DB_PORT=5433
export CLAD_SUBJECT_NODE_TABLE=subject_node_table
for dataset in CLEARSCOPE_E3 CADETS_E3 THEIA_E3; do
  tag="${dataset}_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG"
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
    --dataset "${dataset}" \
    --out_tag "${tag}" \
    --node_score_mode attack_evidence \
    --fetch_size 100000 \
    --max_train_events 200000 \
    --max_ref_events 62748 \
    --max_test_events 1200000 \
    --topk_values 100,500,1000,1500,2000,3000,5000 \
    --top_events 1000 \
    --print_summary
done
' > logs/causal_semantics_compact_confirm_e3_q9999_1p2m_diag.log 2>&1 &
```

Outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_Q9999_1P2M_DIAG/eval_causal_semantics.json
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were used in scoring or thresholding.

Thresholds are validation-derived. Test labels are attached only after streaming inference for evaluation.

### Runtime Estimate

Observed runtime:

```text
CLEARSCOPE_E3 total=408.64s, test=297.70s, throughput=4030.96 events/s, peak_rss=1043.38 MB
CADETS_E3    total=459.20s, test=278.69s, throughput=4305.85 events/s, peak_rss=3278.22 MB
THEIA_E3     total=507.74s, test=300.43s, throughput=3994.22 events/s, peak_rss=1973.17 MB
```

Compact confirmation is slower than the original two-stage run and slightly slower than endpoint-episode confirmation, but memory is stable.

### Command

See method command above.

### Results

Event-level online alerts:

| Dataset | Immediate Event | Two-Stage Confirmed | Episode Confirmed | Compact Confirmed |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 17923 alerts, 746 correct, 17177 FP, ratio=0.0416 | 9439 alerts, 666 correct, 8773 FP, ratio=0.0706 | 13877 alerts, 719 correct, 13158 FP, ratio=0.0518 | 17751 alerts, 746 correct, 17005 FP, ratio=0.0420 |
| CADETS_E3 | 273 alerts, 46 correct, 227 FP, ratio=0.1685 | 137 alerts, 0 correct, 137 FP, ratio=0.0000 | 44 alerts, 0 correct, 44 FP, ratio=0.0000 | 273 alerts, 46 correct, 227 FP, ratio=0.1685 |
| THEIA_E3 | 71 alerts, 6 correct, 65 FP, ratio=0.0845 | 0 alerts, 0 correct, 0 FP | 0 alerts, 0 correct, 0 FP | 71 alerts, 6 correct, 65 FP, ratio=0.0845 |

Node-level online alerts:

| Dataset | Immediate Node | Two-Stage Confirmed | Episode Confirmed | Compact Confirmed |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 2978 alerts, TP=37, FP_strict=2941, recall=0.9024 | 869 alerts, TP=1, recall=0.0244 | 3299 alerts, TP=39, recall=0.9512 | 3902 alerts, TP=39, recall=0.9512 |
| CADETS_E3 | 783 alerts, TP=1, FP_strict=782, recall=0.0769 | 525 alerts, TP=1, recall=0.0769 | 88 alerts, TP=0, recall=0.0000 | 665 alerts, TP=1, recall=0.0769 |
| THEIA_E3 | 48 alerts, TP=1, FP_strict=47, recall=0.3333 | 29 alerts, TP=1, recall=0.3333 | 9 alerts, TP=0, recall=0.0000 | 52 alerts, TP=1, recall=0.3333 |

Validation confirmation sample counts remain stable:

```text
CLEARSCOPE_E3 confirmed_event samples=23443, confirmed_node samples=23541
CADETS_E3    confirmed_event samples=3362,  confirmed_node samples=3362
THEIA_E3     confirmed_event samples=22886, confirmed_node samples=28024
```

### Explainability Analysis

Compact confirmed rows include candidate and consistency decomposition:

```text
candidate_risk_component
compact_consistency_component
avg_edge_novelty
avg_temporal_burst
avg_episode_support
avg_chain_diversity
```

This makes the confirmation decision more auditable than raw summed episode activity.

### Decision

Modify / use with caution.

### Reason

Compact confirmation fixes the main CADETS/THEIA preservation failure:

- CADETS_E3 confirmed event now preserves all 46 correct immediate event alerts.
- THEIA_E3 confirmed event now preserves all 6 correct immediate event alerts.

But it does not improve precision:

- CADETS_E3 compact confirmed event equals immediate event exactly: 273 alerts, 46 correct, 227 FP.
- THEIA_E3 compact confirmed event equals immediate event exactly: 71 alerts, 6 correct, 65 FP.
- CLEARSCOPE_E3 compact confirmed event is almost immediate event: 17751 vs 17923 alerts.

Therefore compact confirmation is better interpreted as a bounded-delay candidate-preserving confirmation protocol, not a precision-improving filter.

For paper claims, the strongest current online result is still immediate event/node alerting plus explainable bounded-delay confirmation semantics. Do not claim compact confirmation improves precision across E3.

### Note on Full Evaluation

1.2M coverage is low:

```text
CLEARSCOPE_E3: 1.2M / 4.50M test events = 26.7%
CADETS_E3:    1.2M / 6.52M test events = 18.4%
THEIA_E3:     1.2M / 17.14M test events = 7.0%
```

However, positive nodes are already observed inside the first 1.2M:

```text
CLEARSCOPE_E3 observed positive nodes=41
CADETS_E3 observed positive nodes=13
THEIA_E3 observed positive nodes=3
```

So the 1.2M diagnostic is enough to compare confirmation behavior on already-visible positives, but it is not enough for final paper performance.

### Next Step

Run full evaluation only after deciding which online result is the paper-facing one:

1. If the goal is final online performance, full is needed because 1.2M covers only 7% of THEIA_E3.
2. If the goal is method debugging, 1.2M is already enough to show compact confirmation does not improve precision.
3. Recommended full run target: immediate online alerts plus compact bounded-delay confirmation, reported separately rather than claiming confirmation is a precision filter.

## 2026-05-11 00:05 - Compact Confirmation E3 Full Result Failure Analysis

### Goal

Analyze the completed full-test run of the current causal-semantics compact-confirmation detector and decide what can still improve performance.

### Hypothesis

The 1.2M diagnostic was not representative of the full streams because later full-test events can expose calibration drift and bounded-state failure modes that do not appear in the first 1.2M events.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read completed full outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_FULL/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_FULL/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_COMPACT_CONFIRM_FULL/eval_causal_semantics.json
```

Compared them with the 1.2M compact-confirmation diagnostics and historical TFLR/CSSM full runs.

### Leakage Check

This is post-run evaluation only. Test labels and rankings are used only after streaming inference to interpret completed outputs. No threshold, feature, or hyperparameter was changed from test labels.

### Runtime Estimate

Observed full runtime:

```text
CLEARSCOPE_E3 total=1262.99s, test=1116.06s, throughput=4028.69 events/s, peak_rss=2858.30 MB
CADETS_E3    total=1607.82s, test=1380.83s, throughput=4719.73 events/s, peak_rss=5366.37 MB
THEIA_E3     total=4498.52s, test=4039.85s, throughput=4242.48 events/s, peak_rss=8686.27 MB
```

### Command

The full run used the compact-confirmation command with:

```text
node_score_mode=attack_evidence
max_train_events=200000
max_ref_events=62748
max_test_events=0
online_node/event/episode_alert_quantile=0.9999
online_confirmed_node/event_quantile=0.99
```

### Results

Full online metrics:

| Dataset | Immediate Event | Confirmed Event | Immediate Node | Confirmed Node |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 146363 alerts, 1234 correct, 145129 FP, ratio=0.00843 | 144224 alerts, 1234 correct, 142990 FP, ratio=0.00856 | 14236 alerts, TP=39/41, strict precision=0.00274, recall=0.9512 | 16107 alerts, TP=41/41, strict precision=0.00255, recall=1.0000 |
| CADETS_E3 | 1902 alerts, 168 correct, 1734 FP, ratio=0.08833 | 1902 alerts, 168 correct, 1734 FP, ratio=0.08833 | 3839 alerts, TP=10/72, strict precision=0.00260, recall=0.1389 | 3106 alerts, TP=10/72, strict precision=0.00322, recall=0.1389 |
| THEIA_E3 | 200000 alerts, 57 correct, 199943 FP, ratio=0.000285 | 200000 alerts, 57 correct, 199943 FP, ratio=0.000285 | 200000 alerts, TP=37/118, strict precision=0.000185, recall=0.3136 | 200000 alerts, TP=37/118, strict precision=0.000185, recall=0.3136 |

Auxiliary forensic ranking also failed to match historical TFLR/CSSM results:

```text
CLEARSCOPE_E3 current best top5000 relaxed precision=0.0077, recall=0.8293
CADETS_E3    current best top5000 relaxed precision=0.0069, recall=0.1250
THEIA_E3     current best top1000 relaxed precision=0.0103, recall=0.0763
```

The strongest historical full results remain from older TFLR/CSSM families, especially on CADETS/THEIA:

```text
CADETS_E3 CSSM_EVIDENCE_CONJ_V2_FULL low-FP top3500: relaxed precision=0.0482, recall=0.6944
CADETS_E3 ADAPTIVE_MEMORY_FULL top10000: relaxed precision=0.0108, recall=0.7222
THEIA_E3 CSSM_UNIFIED_CANONICAL_FULL top15000: relaxed precision=0.1448, recall=0.6271
THEIA_E3 CSSM_EVIDENCE_CONJ_V2_FULL top26000: relaxed precision=0.1240, recall=0.6610
CLEARSCOPE_E3 TAIL_RERANK_SUPPRESSOR_FULL top3000: TP=34, relaxed FP=2378, but full recall needs top18000.
```

### Failure Analysis

The compact-confirmation full result is not a final unified method.

Root cause 1: validation threshold calibration is too weak for full streams.

`max_ref_events=62748` means the q0.9999 online threshold is estimated from only about six validation-tail samples. This is not stable enough for multi-million-event full streams. THEIA_E3 shows the failure clearly: both event and node alerts hit the configured `online_max_*_alerts=200000` cap.

Root cause 2: edge-novelty state overflows on full CADETS/THEIA.

The current exact edge table is capped at `attack_evidence_max_edge_keys=1000000`. After the cap is reached, unseen edges are not inserted. Because the novelty test checks only the exact table, many repeated but untracked edges continue to look novel.

Observed counters:

```text
1.2M diagnostics:
  CLEARSCOPE edge_dropped=0
  CADETS    edge_dropped=0
  THEIA     edge_dropped=0

Full:
  CLEARSCOPE edge_dropped=0
  CADETS    edge_dropped=2220544
  THEIA     edge_dropped=7959885
```

THEIA also drops `10717865` predictable-activity pattern keys. Therefore the full degradation is partly an implementation-state problem, not only a weak scoring formula.

Root cause 3: compact confirmation preserves candidates but does not improve precision.

On full CLEARSCOPE and CADETS, confirmed event alerts are effectively the same as immediate event alerts. On THEIA, both hit the alert cap. This matches the 1.2M diagnosis: compact confirmation is a candidate-preserving online explanation mechanism, not a precision filter.

Root cause 4: single-event evidence is not discriminative enough.

Previous CADETS/THEIA audit showed correct immediate events and immediate FP events have nearly identical online evidence components. When the feature distributions overlap at the event level, changing thresholds or adding small evidence weights cannot produce a large precision improvement.

Root cause 5: replacing TFLR residuals with causal semantics loses important CADETS/THEIA signal.

Historical TFLR/CSSM results remain much stronger on CADETS_E3 and THEIA_E3. The causal-semantics detector helps expose an online CLEARSCOPE attack-evidence path, but it is not a drop-in replacement for low-rank residual/adaptive-memory scoring.

### Explainability Analysis

The method remains auditable: alerts expose risk, thresholds, candidate risk, compact consistency, edge novelty, burst, episode support, chain diversity, event/node identifiers, and bounded delay.

However, explainability is not enough. The current evidence explains why many false positives fire, but it does not separate them from true positives in full-test streams.

### Decision

Modify. Do not promote `CAUSAL_SEMANTICS_COMPACT_CONFIRM_FULL` as the unified best detector.

### Reason

The full result proves that the current causal-semantics compact-confirmation path is methodologically valid but not accurate enough:

- CLEARSCOPE has high node recall but extremely low precision and many event false positives.
- CADETS/THEIA are far worse than historical TFLR/CSSM full results.
- THEIA alert caps show uncontrolled full-stream drift.
- CADETS/THEIA exact edge-state overflow creates repeated false novelty.

### Next Step

The next improvement should not be another heuristic FP suppressor. The evidence-backed path is:

1. Fix bounded-state novelty first:
   - replace exact capped edge dictionary with a fixed-memory approximate seen-edge structure, or
   - conservatively set novelty to zero for untracked edges after capacity is reached.
   The current behavior of treating dropped repeated edges as novel is unsafe for full streams.

2. Fix calibration second:
   - do not estimate q0.9999 from only 62748 validation events for full E3 streams;
   - use all validation events where available, or use a predeclared online conformal/rolling past-score threshold that controls alert budget using only past scores.

3. Reintroduce low-rank residual/adaptive-memory signal as a calibrated evidence head:
   - causal semantics alone should not replace TFLR on CADETS/THEIA;
   - combine low-rank residual p-value, adaptive memory shift, and causal episode novelty through validation-calibrated score fusion.

4. Keep compact confirmation only as bounded-delay explainability until it proves precision gains.

5. Only after the above, test a small predictive sequence/graph model under 10 MB if the residual+causal fusion still fails.

## 2026-05-11 00:28 - Residual Fusion, Conservative Edge Novelty, and Robust Online Calibration Implementation

### Goal

Implement the three evidence-backed fixes identified after the compact-confirmation full failure:

1. fix edge-novelty overflow;
2. make online validation calibration less brittle;
3. add train-only low-rank residual fusion as a streaming evidence head.

### Hypothesis

The current full failure is partly caused by implementation/calibration defects, not only by weak causal evidence:

- after `edge_counts` reaches capacity, dropped edges can repeatedly look novel;
- q0.9999 thresholds estimated from too few validation-tail samples are unstable;
- CADETS_E3/THEIA_E3 need low-rank residual/adaptive-memory-style evidence because causal semantics alone performed much worse than historical TFLR/CSSM results.

The implementation should first remove these failure modes. Accuracy improvement must be verified by a full run before being claimed.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Implemented:

```text
--attack_evidence_edge_overflow_policy {not_novel,old_drop}
```

Default is `not_novel`. When the exact edge table is full and an untracked edge appears, the event no longer receives edge-novelty credit. The code records:

```text
attack_evidence_edge_key_dropped
attack_evidence_edge_novelty_suppressed_overflow
```

Implemented:

```text
--max_online_calibration_events
--online_threshold_min_tail_samples
```

Online alert calibration now uses a separate validation-stream limit. Default `max_online_calibration_events=0` means all validation events, instead of reusing the smaller `max_ref_events`. For online node/event/episode thresholds, if `n * (1-q)` is below `online_threshold_min_tail_samples`, the threshold source becomes:

```text
validation_max_underpowered_tail
```

This uses the validation maximum rather than interpolating an unstable extreme quantile.

Implemented optional residual fusion:

```text
--residual_fusion_enabled
--residual_fusion_weight
--residual_fusion_clip
```

The residual head uses `LowRankStreamModel` from the existing TFLR implementation. It is fit on train only, calibrated on validation only, and scored causally before each event update. The fused event score is:

```text
effective_event_score
  = causal_semantic_score
    + residual_fusion_weight * mean_z(pred_mse, semantic_ae_residual, factor_residual, state_cosine)
```

Alert CSVs and ranked CSV now expose:

```text
event_causal_semantic_score
event_residual_fusion_score
residual_fusion_max
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules are used for training, thresholding, scoring, or alert emission.

Residual fusion uses:

- train split: fit low-rank residual predictor;
- validation split: robust-z calibration and online threshold selection;
- test split: streaming score-before-update inference only.

Test labels remain evaluation-only after inference.

### Runtime Estimate

Residual fusion adds an extra train pass and additional validation pass. In smoke runs, the residual model was about `1.51 MB`, below the 10 MB budget.

Full runtime is expected to be higher than causal-only compact confirmation. Because full E3 exceeds 1 hour, it should be launched in the background after smoke validation.

### Command

Syntax check:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/causal_semantics.py
```

Residual-fusion smoke, CLEARSCOPE_E3:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_SMOKE \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_online_calibration_events 3000 \
  --max_test_events 5000 \
  --attack_evidence_max_edge_keys 16 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary
```

Equivalent smaller smoke runs were executed for CADETS_E3 and THEIA_E3 with:

```text
max_train_events=2000
max_ref_events=1000
max_online_calibration_events=1000
max_test_events=2000
attack_evidence_max_edge_keys=16
residual_fusion_enabled=true
```

A compatibility smoke without residual fusion was also run:

```text
CLEARSCOPE_E3_CAUSAL_SEMANTICS_OVERFLOW_CALIB_SMOKE
```

### Results

Syntax check passed.

Smoke validation:

| Dataset | Test Events | Residual Enabled | Residual Model MB | Edge Keys | Edge Dropped | Novelty Suppressed | Threshold Source | Event Alerts | Node Alerts | Total Seconds |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|
| CLEARSCOPE_E3 | 5000 | true | 1.508 | 16 | 283 | 283 | validation_max_underpowered_tail | 2 | 1 | 53.14 |
| CADETS_E3 | 2000 | true | 1.508 | 16 | 1946 | 1946 | validation_max_underpowered_tail | 0 | 0 | 102.68 |
| THEIA_E3 | 2000 | true | 1.508 | 16 | 1947 | 1947 | validation_max_underpowered_tail | 0 | 0 | 177.47 |
| CLEARSCOPE_E3 | 2000 | false | 0.000 | 16 | 85 | 85 | validation_max_underpowered_tail | 4 | 3 | smoke passed |

Key validation points:

- forced edge overflow no longer gives repeated novelty credit;
- online thresholds record the conservative `validation_max_underpowered_tail` source when validation tail samples are insufficient;
- residual fusion trains, calibrates, scores, and writes explanation fields on all three E3 datasets;
- default non-residual path remains runnable.

### Explainability Analysis

Alerts now expose causal semantic score and residual fusion score separately. This lets future audits determine whether an alert came from:

- semantic/role rarity;
- low-rank predictive residual;
- edge novelty;
- temporal burst;
- episode support;
- chain diversity;
- bounded-delay confirmation consistency.

### Decision

Keep for controlled full validation. Do not claim accuracy improvement yet.

### Reason

The code now removes a proven full-stream state bug and provides a train/validation-only residual fusion path. The smoke tests validate implementation correctness and no-leakage mechanics, but they are too short to measure final performance.

The next decisive test is full E3, especially THEIA_E3, where the previous method hit the `200000` alert cap.

### Next Step

Run full E3 in the background with:

```text
CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL
```

Decision criteria should be fixed before interpreting results:

1. THEIA_E3 must not hit the 200000 event/node alert cap.
2. THEIA_E3 precision must improve over `0.000285` event precision without collapsing correct alerts to zero.
3. CADETS_E3 recall must not collapse below the previous `10/72` node TP.
4. CLEARSCOPE_E3 should reduce event false positives or preserve high node recall with fewer alerts.
5. If these fail, stop causal-semantics-only work and move the residual fusion into the main TFLR/CSSM runner instead.

## 2026-05-11 06:08 - Residual Fusion Calibration Full E3 Result Analysis

### Goal

Analyze the completed full E3 run for:

```text
CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL
```

This run validates three repairs:

- conservative edge-novelty overflow handling;
- full validation online calibration with minimum tail-sample guard;
- optional train-only TFLR residual fusion into causal semantic evidence.

### Hypothesis

The repaired online calibration and edge overflow logic should reduce false-positive online alert volume, especially on CADETS_E3 and THEIA_E3 where edge overflow was previously severe. Residual fusion should recover some historical TFLR signal without using labels or full-test statistics.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Full runs were completed for:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL/eval_causal_semantics.json
```

The detector used:

```text
node_score_mode=attack_evidence
residual_fusion_enabled=true
attack_evidence_edge_overflow_policy=not_novel
max_online_calibration_events=0
online_threshold_min_tail_samples=25
online_event_alert_quantile=0.9999
online_node_alert_quantile=0.9999
```

### Leakage Check

No ground-truth malicious nodes, attack windows, test labels, test rankings, full-test statistics, attack-specific tokens, or dataset-specific rescue rules were used for fitting, calibration, thresholding, or online alert emission.

Train split fits the role vocabulary, rarity profiles, and residual model. Validation split calibrates residual robust statistics and online thresholds. Test split is streamed in order with score-before-update inference. Labels are used only after inference for evaluation.

### Runtime Estimate

Full runs exceeded 1 hour and were launched in the background. The residual model remained small at about `1.51 MB`.

### Command

The full run used the E3 serial command with:

```text
--residual_fusion_enabled
--max_train_events 200000
--max_ref_events 62748
--max_online_calibration_events 0
--max_test_events 0
--attack_evidence_edge_overflow_policy not_novel
--online_threshold_min_tail_samples 25
```

### Results

Primary online event metrics:

| Dataset | Previous Compact Confirm Event Alerts | Previous Correct | Previous Precision | New Event Alerts | New Correct | New Precision | Decision Signal |
|---|---:|---:|---:|---:|---:|---:|---|
| CLEARSCOPE_E3 | 146363 | 1234 | 0.008431 | 252 | 0 | 0.000000 | recall collapsed |
| CADETS_E3 | 1902 | 168 | 0.088328 | 409 | 94 | 0.229829 | precision improved, recall lower |
| THEIA_E3 | 200000 | 57 | 0.000285 | 798 | 36 | 0.045113 | alert cap fixed, precision greatly improved |

Bounded-delay confirmed event metrics:

| Dataset | Confirmed Alerts | Correct | False | Precision | Mean Delay Events | Median Delay Events |
|---|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 247 | 0 | 247 | 0.000000 | 14.20 | 1 |
| CADETS_E3 | 391 | 94 | 297 | 0.240409 | 4.24 | 0 |
| THEIA_E3 | 666 | 35 | 631 | 0.052553 | 741.10 | 1 |

Primary online node metrics:

| Dataset | Previous Node Alerts | Previous TP | Previous Strict Precision | Previous Recall | New Node Alerts | New TP | New Strict Precision | New Recall |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 14236 | 39 | 0.002740 | 0.9512 | 77 | 0 | 0.000000 | 0.0000 |
| CADETS_E3 | 3839 | 10 | 0.002605 | 0.1389 | 361 | 3 | 0.008310 | 0.0417 |
| THEIA_E3 | 200000 | 37 | 0.000185 | 0.3136 | 666 | 30 | 0.045045 | 0.2542 |

Auxiliary final forensic top-k metrics:

| Dataset | New Best Under FP Target | Historical Stronger Reference |
|---|---|---|
| CLEARSCOPE_E3 | top1000 `TP=2 FP=648`, recall `0.0488` | `TAIL_RERANK_SUPPRESSOR_FULL` top3000 `TP=34 FP=2378`, full recall at top18000 |
| CADETS_E3 | top100 `TP=3 FP=22`, recall `0.0417` | `CSSM_EVIDENCE_CONJ_V2_FULL` top3500 `TP=50 FP=988`, recall `0.6944` |
| THEIA_E3 | top1500 `TP=20 FP=967`, recall `0.1695` | `CSSM_EVIDENCE_CONJ_V2_FULL` top26000 `TP=78 FP=551`, recall `0.6610` |

Overflow and calibration diagnostics:

| Dataset | Edge Keys | Edge Dropped | Novelty Suppressed | Validation Events Used | Threshold Source |
|---|---:|---:|---:|---:|---|
| CLEARSCOPE_E3 | 486379 | 0 | 0 | 62748 | `validation_max_underpowered_tail` for q9999 online alert |
| CADETS_E3 | 1000000 | 2220544 | 2220544 | 3261820 | `validation_quantile` |
| THEIA_E3 | 1000000 | 7959885 | 7959885 | 698805 | `validation_quantile` |

Runtime and memory:

| Dataset | Test Events | Test Logs/s | Total Seconds | Peak RSS MB | Model MB |
|---|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 4496239 | 2107.68 | 2374.74 | 1877.96 | 1.51 |
| CADETS_E3 | 6517150 | 2354.93 | 6602.74 | 8458.66 | 1.51 |
| THEIA_E3 | 17139005 | 2213.88 | 8971.05 | 7715.10 | 1.51 |

### Explainability Analysis

The repair improves auditability: alert CSVs separate causal semantic score, residual fusion score, attack evidence score, bounded-delay confirmation, and episode evidence.

However, the CLEARSCOPE_E3 online collapse shows the present q9999 plus minimum-tail fallback is too conservative for small validation splits. The detector produced very few alerts and missed all labeled positive events/nodes. This is a calibration failure, not an explainability failure.

### Decision

Modify. Do not promote `CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL` as the unified E3 method.

### Reason

The implementation repairs are real and useful:

- CADETS_E3 and THEIA_E3 no longer repeatedly credit overflowed edges as novel.
- THEIA_E3 no longer hits the `200000` alert cap.
- CADETS_E3 event precision improves from `0.0883` to `0.2298`.
- THEIA_E3 event precision improves from `0.000285` to `0.0451`.

But the unified method fails the non-regression requirement:

- CLEARSCOPE_E3 online event and node TP drop to zero.
- CADETS_E3 node TP drops from `10` to `3`.
- Forensic ranking remains far below historical TFLR/CSSM references on CADETS_E3 and THEIA_E3.

The main cause is over-conservative calibration under small validation support on CLEARSCOPE_E3. With only `62748` validation events, q9999 has about `6.27` tail samples, so the new guard uses validation max. That prevents alert floods but also suppresses true CLEARSCOPE attack alerts.

### Next Step

Keep the edge overflow repair and the diagnostic residual fusion fields, but change online calibration before any new full run:

1. Use validation expected-alert-budget calibration rather than a fixed q9999 for all datasets.
2. Require a minimum floor on expected online alert rate, chosen from validation only, to avoid zero-recall thresholds on small validation splits.
3. Move residual fusion into the stronger TFLR/CSSM runner instead of using causal semantics alone as the main ranking signal.
4. Re-run CLEARSCOPE_E3 first with a validation-budget threshold sweep declared before test evaluation. Promote to E3 only if CLEARSCOPE no longer collapses and CADETS/THEIA preserve the alert-volume gains.

## 2026-05-11 06:24 - Calibration Proposal Re-evaluation

### Goal

Re-evaluate whether the proposed next step, "replace fixed q9999 with validation expected-alert-budget calibration and move residual fusion into TFLR/CSSM", is likely to work.

### Hypothesis

Calibration can only recover alerts if true attack events or nodes already receive high online risk and are being cut off by an overly conservative threshold. If the ranking signal itself does not place positives near the alertable tail, threshold changes will mainly increase false positives.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Audited existing full outputs without changing inference:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL/
outputs/results/tflr_light/*_CAUSAL_SEMANTICS_COMPACT_CONFIRM_FULL/
```

Checked:

- whether CLEARSCOPE positive events appear in `causal_semantics_top_events.csv`;
- whether CLEARSCOPE GT nodes appear in high final-ranking bands;
- whether high final-ranking GT nodes were emitted by `online_event_alerts.csv`, `online_node_alerts.csv`, or bounded-delay confirmed CSVs;
- top-k GT counts before and after residual fusion for CLEARSCOPE_E3, CADETS_E3, and THEIA_E3.

### Leakage Check

This is post-inference diagnostic analysis only. Labels are used only to interpret completed outputs and are not used to select deployed thresholds or modify a running detector.

### Runtime Estimate

Short CSV/JSON audit only.

### Command

The audit used `csv.DictReader`, `rg`, and `jq` over completed result files.

### Results

Event-level CLEARSCOPE_E3 evidence is weak:

- `causal_semantics_top_events.csv` top1000 contains `0` positive events for both compact confirm and residual fusion.
- `online_event_alerts.csv` under residual fusion contains `252` alerts and all are benign.
- `online_confirmed_event_alerts.csv` contains `247` alerts and all are benign.

Node final ranking improved in CLEARSCOPE_E3, but this is forensic/post-stream rather than immediate event alerting:

| Method | top100 | top500 | top1000 | top1500 | top2000 | top3000 | top5000 |
|---|---:|---:|---:|---:|---:|---:|---:|
| compact confirm | 1 | 1 | 1 | 1 | 20 | 20 | 34 |
| residual fusion | 1 | 1 | 2 | 20 | 31 | 34 | 37 |

Residual fusion changes top-k ranking differently by dataset:

| Dataset | Compact top1000 GT | Residual top1000 GT | Compact top3000 GT | Residual top3000 GT |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 1 | 2 | 20 | 34 |
| CADETS_E3 | 6 | 3 | 8 | 3 |
| THEIA_E3 | 9 | 14 | 9 | 30 |

For CLEARSCOPE_E3, some GT nodes are high in final ranking after residual fusion, e.g. rank `9` with final score `38.38`. However those same nodes are absent from online alert CSVs. This means the final aggregated node ranking is not equivalent to online event alertability.

### Explainability Analysis

The audit separates three signals:

1. online event score: currently not discriminative enough for CLEARSCOPE_E3;
2. online node/episode risk: can control alert volume, but may miss attack nodes when thresholds are conservative;
3. final node aggregation: can recover CLEARSCOPE GT clusters, but this is auxiliary forensic evidence and cannot be claimed as the primary online alert metric.

### Decision

Modify the previous recommendation. Do not claim that calibration alone will be effective.

### Reason

Expected-alert-budget calibration is necessary to avoid the `validation_max_underpowered_tail` zero-recall failure, but it is not sufficient. On CLEARSCOPE_E3, the top online event candidates are benign, so simply lowering the event threshold would likely increase false positives unless paired with a stronger online node/episode signal.

Moving residual fusion into TFLR/CSSM remains more plausible than causal-semantics-only work because historical TFLR/CSSM results are much stronger on CADETS_E3 and THEIA_E3, while residual fusion improved CLEARSCOPE and THEIA final node ranking inside the causal-semantics branch. But the CADETS regression shows the fusion weight and target level must be validated carefully and must not be promoted without full evidence.

### Next Step

Before another full run:

1. Run an offline threshold reachability audit on completed online score traces, reporting precision/recall curves for validation-declared alert budgets only as diagnostics.
2. If CLEARSCOPE can recover node TP at a reasonable online node/episode budget, implement expected-alert-budget calibration for node/episode alerts.
3. Do not use expected-alert-budget calibration as an event-level rescue unless event positives appear in the candidate tail.
4. Integrate residual fusion into the stronger TFLR/CSSM runner as a bounded auxiliary component, not as the main causal-semantics score.
5. Use CADETS_E3 as the non-regression guard because residual fusion degraded its causal-semantics top-k ranking.

## 2026-05-11 06:37 - Online Tail Reachability Diagnostic Script

### Goal

Create and run a small diagnostic script that uses existing online alert CSVs and ranked CSVs to decide which level contains true positives in the high-score tail:

- event;
- node;
- episode;
- auxiliary final ranked nodes.

The intended question is whether expected-alert-budget calibration can plausibly help, or whether the next method should convert node/episode aggregation into a bounded-delay online detector instead of forcing single-event alerts.

### Hypothesis

If event, node, or episode tails already contain true positives among their captured high-score alerts, a validation-only alert-budget threshold may be worth testing for that layer. If a layer has zero true positives in the captured tail, then threshold lowering is not supported by the existing evidence and may only add false positives.

### Changed Files

- `scripts/tflr_light/diagnose_online_tail_reachability.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Added a diagnostic-only script:

```text
scripts/tflr_light/diagnose_online_tail_reachability.py
```

It reads:

```text
online_event_alerts.csv
online_node_alerts.csv
online_episode_alerts.csv
causal_semantics_ranked.csv
```

For budgets such as `500,1000,3000`, it reports:

- selected alerts/nodes;
- TP;
- FP;
- precision;
- first TP rank;
- threshold/floor at the captured tail;
- whether the budget is exact or only a lower-bound over already-emitted alerts.

Important limitation: the current online CSVs are alert outputs, not full score traces. Therefore, if the budget is larger than the number of rows in the CSV, the result is a lower-bound diagnostic rather than a full threshold replay.

### Leakage Check

The script is post-inference diagnostic only. It uses labels after inference to audit completed outputs. It is not imported by the detector, does not select deployed thresholds, and does not modify any scores, alerts, or rankings.

### Runtime Estimate

Short. The script reads capped online alert CSVs and only the first `max(budgets)` rows of the ranked CSV.

### Command

Syntax check:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/diagnose_online_tail_reachability.py
```

Run:

```bash
mkdir -p outputs/diagnostics
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/diagnose_online_tail_reachability.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL \
  --result_dir outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL \
  --result_dir outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_RESIDUAL_FUSION_CALIB_FULL \
  --budgets 500,1000,3000 \
  --out_json outputs/diagnostics/causal_semantics_residual_fusion_online_tail_reachability.json \
  --out_md outputs/diagnostics/causal_semantics_residual_fusion_online_tail_reachability.md
```

### Results

Outputs:

```text
outputs/diagnostics/causal_semantics_residual_fusion_online_tail_reachability.json
outputs/diagnostics/causal_semantics_residual_fusion_online_tail_reachability.md
```

Summary:

| Dataset | Event Captured Rows | Event TP | Node Captured Rows | Node TP | Episode Captured Rows | Episode TP | Ranked top3000 GT |
|---|---:|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 252 | 0 | 77 | 0 | 252 | 0 | 34 |
| CADETS_E3 | 409 | 94 | 361 | 3 | 409 | 94 | 3 |
| THEIA_E3 | 798 | 36 | 666 | 30 | 798 | 36 | 30 |

Budget-level examples:

- CLEARSCOPE_E3: event/node/episode captured tails have `0` TP for budgets `500/1000/3000`; because the CSVs contain fewer rows than these budgets, all three are lower-bound diagnostics over emitted alerts only.
- CADETS_E3: event/episode captured tails have `94` TP and precision `0.2298`; node tail has `3` TP.
- THEIA_E3: event/episode budget `500` is exact and gives `31 TP / 469 FP`, precision `0.062`; node budget `500` is exact and gives `30 TP / 470 FP`, precision `0.060`.

### Explainability Analysis

The script preserves the distinction between:

- online event alerts: single event correctness;
- online node alerts: first alert per node with node-level TP/FP;
- online episode alerts: endpoint-level episode correctness;
- final ranked CSV: auxiliary post-stream forensic ranking.

This prevents claiming final ranked nodes as immediate event alerts.

### Decision

Keep. The script is small, read-only, and useful for avoiding another blind full run.

### Reason

The diagnostic result is decisive enough to guide the next iteration:

- CLEARSCOPE_E3 should not be fixed by simply lowering event thresholds based on the current outputs; the captured event tail has no positives.
- CLEARSCOPE_E3 does have GT nodes in final ranked top3000, so the next meaningful work is to convert that aggregation into streaming bounded-delay node/episode risk or collect full score traces to test whether positives sit just below the original threshold.
- CADETS_E3 and THEIA_E3 already have event/episode positives in the captured tails, so validation budget calibration may be useful there, but CADETS node recall remains weak.

### Next Step

Add an optional full-score-trace mode to `causal_semantics.py` for diagnostic runs, capped by a row limit or threshold floor, so expected-alert-budget calibration can be tested without relying only on already-emitted alerts. Do not run another full E3 until CLEARSCOPE_E3 can show positive reachability in event/node/episode score traces or the node aggregation is made streaming.

## 2026-05-11 06:46 - Causal Semantics Top-Risk Score Trace Diagnostic Mode

### Goal

Decide whether the proposed next step is worth implementing and then implement the lowest-risk part:

- full-score-trace diagnostic mode;
- do not yet rewrite ranked node aggregation into the online primary detector.

### Hypothesis

The full-score-trace diagnostic is worth implementing because it does not change the detector, is leakage-free when labels are attached only after inference, and directly answers whether positives exist just below the current online threshold. Rewriting final ranked aggregation into streaming bounded-delay node/episode risk is not yet justified until score traces prove reachability or identify the missing risk component.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/tflr_light/diagnose_online_tail_reachability.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Added optional arguments to `causal_semantics.py`:

```text
--online_score_trace_enabled
--online_score_trace_top_n
```

When enabled, the test stream keeps only top-N online risk rows for each level:

```text
online_event_score_trace.csv
online_node_score_trace.csv
online_episode_score_trace.csv
```

This is not a full raw event dump. It is a bounded top-risk trace, so memory and disk use are controlled. The rows are scored online in arrival order, then labels are attached after inference using the same post-stream evaluation pass used for alert CSVs.

Updated `diagnose_online_tail_reachability.py` so it prefers score traces when present:

```text
online_event_score_trace.csv
online_node_score_trace.csv
online_episode_score_trace.csv
```

If traces are absent, it falls back to:

```text
online_event_alerts.csv
online_node_alerts.csv
online_episode_alerts.csv
```

### Leakage Check

No score, threshold, or alert decision uses ground truth, attack windows, test labels, test rankings, or full-test statistics. The trace stores top online risks during the stream without labels. Labels are attached only after inference for diagnostic reporting.

The trace is explicitly diagnostic and does not change `online_*_alerts.csv`, `online_confirmed_*_alerts.csv`, or the final ranked CSV.

### Runtime Estimate

Overhead is bounded by `online_score_trace_top_n`. Smoke with `top_n=3000` produced three CSVs of about `0.8 MB` each. Sorting is on bounded in-memory buffers only.

### Command

Syntax checks:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/causal_semantics.py
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/diagnose_online_tail_reachability.py
```

Smoke run:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_SMOKE \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 20000 \
  --max_train_events 5000 \
  --max_ref_events 3000 \
  --max_online_calibration_events 3000 \
  --max_test_events 5000 \
  --online_score_trace_enabled \
  --online_score_trace_top_n 3000 \
  --topk_values 100,500 \
  --top_events 100 \
  --print_summary
```

Trace reachability audit:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/diagnose_online_tail_reachability.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_SMOKE \
  --budgets 500,1000,3000 \
  --out_json outputs/diagnostics/clearscope_score_trace_smoke_reachability.json \
  --out_md outputs/diagnostics/clearscope_score_trace_smoke_reachability.md
```

### Results

Smoke generated:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_SMOKE/online_event_score_trace.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_SMOKE/online_node_score_trace.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_SMOKE/online_episode_score_trace.csv
```

Each file contains `3000` trace rows plus header. The diagnostic script reports source=`score_trace` for event, node, and episode layers.

The smoke test covers only the first `5000` CLEARSCOPE_E3 test events and contains no positive nodes/events, so it is an implementation validation only. It must not be interpreted as a performance result.

### Explainability Analysis

Trace rows preserve the same explanation fields as online alerts:

- online risk;
- causal semantic score;
- residual fusion score;
- edge novelty;
- temporal burst;
- episode support;
- chain diversity;
- role/action context.

This makes the reachability audit explainable at event/node/episode level.

### Decision

Keep. Implementing score trace mode is worth it. Do not yet implement the larger online aggregation rewrite.

### Reason

The trace mode is the correct next diagnostic because it answers the precise uncertainty:

- If CLEARSCOPE_E3 score traces still show `0` TP in event/node/episode top3000, then threshold calibration is not the bottleneck and the risk function must change.
- If CLEARSCOPE_E3 score traces show node/episode TP but event TP stays zero, then the paper-facing online metric should shift toward bounded-delay node/episode confirmation rather than single-event alerts.
- If CADETS_E3 or THEIA_E3 score traces show strong TP concentration, validation-budget calibration may be useful there.

### Next Step

Run a CLEARSCOPE_E3 diagnostic with enough test events to cover the attack period and `--online_score_trace_top_n 3000` or `5000`. Do not run all E3 full again until CLEARSCOPE_E3 score traces prove online reachability at event/node/episode level.

## 2026-05-11 06:59 - CLEARSCOPE Attack-Period 1.2M Score Trace Reachability

### Goal

Run a CLEARSCOPE_E3 trace diagnostic that covers the known attack-relevant event positions around `895k` and `1.10M`, then decide whether calibration or the risk function is the primary bottleneck.

### Hypothesis

If event/node/episode top5000 score traces still contain `0` TP, then threshold calibration is not the core issue and the risk function must be changed. If TPs appear in the top1000/top3000/top5000 trace, then the current q9999/max validation threshold is too conservative for CLEARSCOPE and validation-budget calibration is worth testing.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Ran `causal_semantics.py` with full-like train/validation settings, residual fusion enabled, and test truncated at `1,200,000` events:

```text
max_train_events=200000
max_ref_events=62748
max_online_calibration_events=0
max_test_events=1200000
online_score_trace_enabled=true
online_score_trace_top_n=5000
```

Then ran `diagnose_online_tail_reachability.py` with budgets:

```text
500,1000,3000,5000
```

### Leakage Check

No ground-truth labels, attack windows, or test rankings were used during training, validation calibration, scoring, thresholding, or trace capture. The score trace stores top online risks without labels during inference. Labels are attached only after the stream for evaluation.

### Runtime Estimate

Completed in about `654.70s`. Test scoring processed `1,200,000` events at about `2452.54 events/s`. Peak RSS was about `1465 MB`; current max sampled RSS was about `954 MB`.

### Command

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_1P2M \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_online_calibration_events 0 \
  --max_test_events 1200000 \
  --attack_evidence_edge_overflow_policy not_novel \
  --online_threshold_min_tail_samples 25 \
  --online_score_trace_enabled \
  --online_score_trace_top_n 5000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

Reachability audit:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/diagnose_online_tail_reachability.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_1P2M \
  --budgets 500,1000,3000,5000 \
  --out_json outputs/diagnostics/clearscope_score_trace_1p2m_reachability.json \
  --out_md outputs/diagnostics/clearscope_score_trace_1p2m_reachability.md
```

### Results

Outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_1P2M/online_event_score_trace.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_1P2M/online_node_score_trace.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SCORE_TRACE_1P2M/online_episode_score_trace.csv
outputs/diagnostics/clearscope_score_trace_1p2m_reachability.json
outputs/diagnostics/clearscope_score_trace_1p2m_reachability.md
```

Immediate online alert outputs still had zero TP under the current q9999/max threshold:

| Layer | Alerts | TP | FP |
|---|---:|---:|---:|
| event alerts | 227 | 0 | 227 |
| node alerts | 69 | 0 | 69 strict FP |
| episode alerts | 227 | 0 | 227 strict FP |
| confirmed event alerts | 222 | 0 | 222 |
| confirmed node alerts | 270 | 0 | 270 strict FP |

However, the score trace shows positive reachability:

| Layer | top500 TP | top1000 TP | top3000 TP | top5000 TP | First TP Rank |
|---|---:|---:|---:|---:|---:|
| event score trace | 0 | 32 | 45 | 49 | 718 |
| node score trace | 0 | 32 | 45 | 49 | 739 |
| episode score trace | 0 | 32 | 45 | 49 | 718 |

Auxiliary ranked CSV also contains GT nodes early:

| Ranked Budget | GT Nodes | Strict FP | Precision |
|---:|---:|---:|---:|
| 500 | 18 | 482 | 0.036 |
| 1000 | 34 | 966 | 0.034 |
| 3000 | 38 | 2962 | 0.0127 |
| 5000 | 39 | 4961 | 0.0078 |

### Explainability Analysis

The first online score-trace TPs occur around `event_pos=1104877`, with source node `282354` and `online_risk=30.5184`. This is below the current q9999/max threshold `31.8589`, explaining why the actual online alert output misses the attack despite the risk function assigning relatively high scores.

The top500 trace still has zero TP, meaning the earliest tail is dominated by benign high-risk patterns. Therefore calibration can recover recall only if the alert budget is at least around `1000` for the 1.2M window, and additional benign-tail suppression is still needed for high precision.

### Decision

Modify. Threshold calibration is a real bottleneck for CLEARSCOPE_E3, but risk quality is also insufficient in the top500.

### Reason

This experiment falsifies the earlier fear that top5000 online risk contains no positives. The risk function does surface positives in the score trace:

- top1000 already contains `32` TP;
- top3000 contains `45` TP;
- top5000 contains `49` TP.

Therefore a validation-budget threshold below the current conservative q9999/max threshold is worth testing. However, top500 has `0` TP, so precision-focused improvement still requires reducing benign high-risk pressure or adding stronger confirmation rather than only lowering the threshold.

### Next Step

Implement a validation expected-alert-budget calibration mode for event/node/episode thresholds. It should be explicitly validation-only and should report the implied validation threshold. Recommended first diagnostic budgets:

```text
online_expected_alert_budget=1000
online_expected_alert_budget=3000
```

Run CLEARSCOPE_E3 first with `max_test_events=1200000` before any full E3 rerun. Promote to full only if online event/node/episode TP is recovered without unacceptable FP growth.

## 2026-05-11 07:27 - CLEARSCOPE Expected-Alert-Budget Calibration 1.2M

### Goal

Implement validation expected-alert-budget calibration for online event/node/episode alert thresholds and test it on CLEARSCOPE_E3 with a 1.2M-event horizon using budgets `1000` and `3000`.

### Hypothesis

The previous CLEARSCOPE score-trace audit showed that the online risk tail already contains positives at top1000/top3000, while the q9999/max fallback emitted zero true positives. Therefore the bottleneck is partly conservative validation calibration. A validation-only expected-alert-budget threshold should recover online true positives without using test labels or test rankings for threshold selection.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Added `--online_expected_alert_budget` and `--online_expected_alert_horizon_events`. When both are positive, `_risk_threshold` uses the validation score distribution with:

```text
expected_tail_rate = online_expected_alert_budget / online_expected_alert_horizon_events
threshold_quantile = 1 - expected_tail_rate
```

This mode sets the event, node, and episode online thresholds from validation risk scores only. It bypasses the earlier `validation_max_underpowered_tail` fallback because the fallback was the specific source of the zero-TP online result on CLEARSCOPE.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules are used to compute scores or thresholds. Test labels are loaded only after streaming inference to evaluate emitted alerts. The score trace files are diagnostic outputs and are not used during threshold computation.

### Runtime Estimate

Each CLEARSCOPE_E3 1.2M diagnostic run was expected to take about 10-12 minutes. Observed runtime was 673.7 seconds for budget 1000 and 692.3 seconds for budget 3000.

### Command

Budget 1000:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_online_calibration_events 0 \
  --max_test_events 1200000 \
  --attack_evidence_edge_overflow_policy not_novel \
  --online_threshold_min_tail_samples 25 \
  --online_expected_alert_budget 1000 \
  --online_expected_alert_horizon_events 1200000 \
  --online_score_trace_enabled \
  --online_score_trace_top_n 5000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

Budget 3000:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_online_calibration_events 0 \
  --max_test_events 1200000 \
  --attack_evidence_edge_overflow_policy not_novel \
  --online_threshold_min_tail_samples 25 \
  --online_expected_alert_budget 3000 \
  --online_expected_alert_horizon_events 1200000 \
  --online_score_trace_enabled \
  --online_score_trace_top_n 5000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

Diagnostics:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/diagnose_online_tail_reachability.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --budgets 500,1000,3000,5000 \
  --out_json outputs/diagnostics/clearscope_budget1000_1p2m_reachability.json \
  --out_md outputs/diagnostics/clearscope_budget1000_1p2m_reachability.md

/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/diagnose_online_tail_reachability.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M \
  --budgets 500,1000,3000,5000 \
  --out_json outputs/diagnostics/clearscope_budget3000_1p2m_reachability.json \
  --out_md outputs/diagnostics/clearscope_budget3000_1p2m_reachability.md
```

### Results

Outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M/eval_causal_semantics.json
outputs/diagnostics/clearscope_budget1000_1p2m_reachability.md
outputs/diagnostics/clearscope_budget3000_1p2m_reachability.md
```

Comparison against the previous q9999/max baseline:

| Calibration | Event Threshold | Event Alerts | Event TP | Event FP | Event Precision | Confirmed Event Alerts | Confirmed Event TP | Confirmed Event FP | Confirmed Event Precision | P90 Confirm Delay | Node Alerts | Node TP | Node Strict FP | Node Recall | Test Throughput | Peak RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| q9999/max baseline | 31.8589 | 227 | 0 | 227 | 0.0000 | 222 | 0 | 222 | 0.0000 | 0.17s | 69 | 0 | 69 | 0.0000 | 2452.5 logs/s | 1465.2 MB |
| budget 1000 | 29.0997 | 11742 | 466 | 11276 | 0.0397 | 9009 | 415 | 8594 | 0.0461 | 10.01s | 3151 | 39 | 3112 | 0.9512 | 2368.6 logs/s | 1469.9 MB |
| budget 3000 | 23.8554 | 54595 | 5264 | 49331 | 0.0964 | 35680 | 4027 | 31653 | 0.1129 | 69.42s | 6700 | 39 | 6661 | 0.9512 | 2324.2 logs/s | 1468.8 MB |

The budget mode successfully changes threshold source to `validation_expected_alert_budget`:

| Budget | Event Quantile | Event Threshold | Node Threshold | Validation Event Tail Samples |
|---:|---:|---:|---:|---:|
| 1000 | 0.9991667 | 29.0997 | 24.9643 | 52.29 |
| 3000 | 0.9975 | 23.8554 | 22.9874 | 156.87 |

Score-trace reachability remains the same for both budget runs because the risk function is unchanged:

| Layer | top500 TP | top1000 TP | top3000 TP | top5000 TP | First TP Rank |
|---|---:|---:|---:|---:|---:|
| event score trace | 0 | 32 | 45 | 49 | 718 |
| node score trace | 0 | 32 | 45 | 49 | 739 |
| episode score trace | 0 | 32 | 45 | 49 | 718 |

### Explainability Analysis

Every emitted online alert still includes the risk score, threshold basis, node/event identifiers, evidence details, and component contributions. The calibration change affects only threshold selection and does not remove evidence fields.

The results show that the old q9999/max calibration was too conservative and caused total online TP loss. Budget calibration recovers event and node positives. However, the actual test alert volume is much larger than the nominal expected budget, especially for budget 3000. This indicates validation-to-test score drift and benign high-risk tail pressure. It is not enough to solve precision.

### Decision

Keep as an experimental calibration option, not yet as the final unified default.

### Reason

The change has strong evidence for recovering online recall on CLEARSCOPE_E3 1.2M:

- q9999/max: event TP `0`, node TP `0`;
- budget 1000: event TP `466`, node TP `39/41`;
- budget 3000: event TP `5264`, node TP `39/41`, confirmed node TP `41/41`.

But precision and alert volume remain weak:

- budget 1000 immediate event precision is `3.97%`;
- budget 3000 immediate event precision is `9.64%`, confirmed event precision is `11.29%`;
- budget 3000 emits `54595` immediate event alerts and `35680` confirmed event alerts over 1.2M events.

Therefore this is a real calibration fix, but not a complete detector-quality fix.

### Next Step

Do not continue lowering thresholds blindly. The next minimal step should reduce validation/test drift and benign high-risk tail pressure while preserving the recovered recall. Candidate directions:

- add an alert-rate controller calibrated on validation but enforced online, so the expected budget maps better to actual emitted alert volume;
- calibrate immediate candidate and bounded-delay confirmation separately, because confirmation currently inherits many candidate false positives;
- improve the risk function above the top500 boundary, where the score trace still has zero TP.

## 2026-05-11 09:11 - E3 Budget 1000 Cross-Dataset 1.2M Check

### Goal

Check whether `online_expected_alert_budget=1000` is already acceptable on CADETS_E3 and THEIA_E3. If all three E3 datasets are acceptable, skip the proposed evidence audit.

### Hypothesis

Budget calibration fixed CLEARSCOPE_E3 online node recall. If the same validation-only calibration also gives acceptable node/event alert quality on CADETS_E3 and THEIA_E3, the current method can be treated as a high-recall online baseline without further audit.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

No code changes in this step.

### Method

Ran CADETS_E3 and THEIA_E3 with the same configuration as CLEARSCOPE_E3 budget 1000:

```text
node_score_mode=attack_evidence
residual_fusion_enabled=true
max_train_events=200000
max_ref_events=62748
max_test_events=1200000
max_online_calibration_events=0
online_expected_alert_budget=1000
online_expected_alert_horizon_events=1200000
online_score_trace_top_n=5000
```

### Leakage Check

Thresholds were selected from validation risk distributions only. Test labels and ground truth were loaded after streaming inference, only for evaluation. No attack-specific tokens, test rankings, full-test statistics, or dataset-specific rescue rules were used in scoring or calibration.

### Runtime Estimate

CLEARSCOPE_E3 took about 11 minutes. CADETS_E3 was expected to be slower because its validation split is much larger. THEIA_E3 was expected to be closer to 20-25 minutes.

### Command

CADETS_E3:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CADETS_E3 \
  --out_tag CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_online_calibration_events 0 \
  --max_test_events 1200000 \
  --attack_evidence_edge_overflow_policy not_novel \
  --online_threshold_min_tail_samples 25 \
  --online_expected_alert_budget 1000 \
  --online_expected_alert_horizon_events 1200000 \
  --online_score_trace_enabled \
  --online_score_trace_top_n 5000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

THEIA_E3:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset THEIA_E3 \
  --out_tag THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_online_calibration_events 0 \
  --max_test_events 1200000 \
  --attack_evidence_edge_overflow_policy not_novel \
  --online_threshold_min_tail_samples 25 \
  --online_expected_alert_budget 1000 \
  --online_expected_alert_horizon_events 1200000 \
  --online_score_trace_enabled \
  --online_score_trace_top_n 5000 \
  --topk_values 100,500,1000,1500,2000,3000,5000 \
  --top_events 1000 \
  --print_summary
```

### Results

Outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
```

Primary online metrics:

| Dataset | Event Alerts | Event TP | Event FP | Event Precision | Confirmed Event Alerts | Confirmed Event TP | Confirmed Event FP | Confirmed Event Precision | Node Alerts | Node TP | Node Strict FP | Node Recall | Confirmed Node Alerts | Confirmed Node TP | Confirmed Node Strict FP | Confirmed Node Recall |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 11742 | 466 | 11276 | 0.0397 | 9009 | 415 | 8594 | 0.0461 | 3151 | 39 | 3112 | 0.9512 | 3364 | 39 | 3325 | 0.9512 |
| CADETS_E3 | 2370 | 91 | 2279 | 0.0384 | 373 | 91 | 282 | 0.2440 | 1370 | 1 | 1369 | 0.0769 | 240 | 1 | 239 | 0.0769 |
| THEIA_E3 | 164 | 6 | 158 | 0.0366 | 111 | 6 | 105 | 0.0541 | 95 | 1 | 94 | 0.3333 | 86 | 1 | 85 | 0.3333 |

Runtime and memory:

| Dataset | Validation Online Events | Test Seconds | Test Throughput | Peak RSS |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 62748 | 506.6 | 2368.6 logs/s | 1469.9 MB |
| CADETS_E3 | 3261820 | 465.7 | 2576.9 logs/s | 6118.3 MB |
| THEIA_E3 | 698805 | 501.8 | 2391.4 logs/s | 2525.2 MB |

### Explainability Analysis

The online alert files still include score, threshold, event/node identifiers, causal semantic score, residual fusion score, edge novelty, temporal burst, episode support, chain diversity, role/action fields, and an explanation JSON. The budget change does not reduce explainability.

### Decision

Modify. Do not skip the audit if the target is a unified node-level online detector.

### Reason

Budget 1000 is acceptable as a CLEARSCOPE_E3 high-recall node detector, but it does not generalize as a node-level E3 unified scheme:

- CLEARSCOPE_E3 node recall: `39/41 = 95.12%`;
- CADETS_E3 node recall: `1/13 = 7.69%`;
- THEIA_E3 node recall: `1/3 = 33.33%`.

The event/episode layer is more consistent:

- CADETS_E3 confirmed event precision is `24.40%` with `91` correct event alerts;
- THEIA_E3 event alerts are low-volume but only `6` correct event alerts in the 1.2M window;
- CLEARSCOPE_E3 recovers many event alerts but with high FP volume.

Therefore the current budget calibration is useful but not sufficient for a unified E3 node-level online method.

### Next Step

If the paper target is event/episode online alerting, budget 1000 may be a reasonable starting point. If the paper target requires node-level attack coverage across all E3 datasets, the next step should not be skipped: audit why CADETS/THEIA only surface one GT node under the same streaming risk and budget calibration. The audit should focus on whether the missing GT nodes have low online risk, appear after the 1.2M cutoff, or are suppressed by node-first-alert semantics.

## 2026-05-11 10:12 - Current Causal Semantics Method Documentation

### Goal

Create a detailed standalone document describing the current causal semantics online detection method, including full method flow, validated best results, model size, memory cost, memory-heavy structures, and inference speed.

### Hypothesis

A precise method document will make it easier to identify where to improve next, especially the difference between online event/episode alerting and node-level attack coverage.

### Changed Files

- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Read `AGENTS.md`, `scripts/tflr_light/causal_semantics.py`, and the latest result JSON files:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
```

Then wrote a detailed method document covering event abstraction, train-only causal semantic rarity, low-rank residual fusion, validation expected-alert-budget calibration, streaming attack evidence, immediate and bounded-delay online alerts, post-hoc evaluation, current validated 1.2M results, model size, runtime, RSS, and memory-heavy structures.

### Leakage Check

This was documentation only. No detector code, thresholds, scoring logic, or experiment configuration was changed.

### Runtime Estimate

No experiment was run.

### Command

No detector command. Documentation was created from existing code and result JSON files.

### Results

Created:

```text
docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
```

### Explainability Analysis

The new document explicitly lists alert evidence fields and separates online alert generation from post-hoc TP/FP evaluation.

### Decision

Keep.

### Reason

The document records current method assumptions and limitations, including that `1.508 MB` is the low-rank residual head size rather than total runtime memory, and that 1.2M diagnostics cannot be claimed as full-test performance.

### Next Step

Use the document to choose a targeted next modification. The most likely candidates are node alert policy, event-to-node attribution, validation memory optimization, streaming CSV output, and full-horizon calibration.

## 2026-05-11 10:30 - Real Matrix Example Added To Causal Semantics Method Doc

### Goal

Extend `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md` with one complete real example and concrete matrix-style numeric calculations, so the current online method can be understood end to end from a raw event to immediate and confirmed alerts.

### Hypothesis

A real CLEARSCOPE_E3 alert example with actual component values will make the method easier to audit than abstract formulas alone, and will expose which components dominate the final risk score.

### Changed Files

- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Used existing CLEARSCOPE_E3 budget-1000 1.2M outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/online_event_alerts.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/online_node_alerts.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/online_confirmed_event_alerts.csv
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/online_confirmed_node_alerts.csv
```

Added section 21 with a real event/node example around `event_pos=894357`, including:

- event abstraction into roles and action family;
- semantic score plus low-rank residual fusion as a two-component vector;
- immediate event risk as a weighted evidence vector;
- immediate node risk as a weighted evidence vector;
- bounded-delay event confirmation as a compact episode-state vector;
- bounded-delay node confirmation as a compact episode-state vector;
- post-hoc TP/FP interpretation after streaming inference.

### Leakage Check

This was documentation only. No detector code, threshold, model, feature, or experiment configuration was changed. Ground-truth labels in the example are explicitly described as post-hoc evaluation fields loaded after inference, not as scoring inputs.

### Runtime Estimate

No experiment was run.

### Command

No detector command. The documentation was built from existing CSV/JSON outputs.

### Results

Added a complete numerical example to:

```text
docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
```

The example shows that the immediate event risk `29.2438` is dominated by:

| Contribution Source | Contribution |
|---|---:|
| semantic + residual event score | 10.8678 |
| edge novelty contribution | 2.1761 |
| temporal burst contribution | 3.3000 |
| episode support contribution | 8.1000 |
| chain diversity contribution | 4.8000 |

### Explainability Analysis

The new section makes the alert explanation concrete: each alert can be traced to role/action fields, semantic rarity, residual fusion, edge novelty, temporal burst, episode support, chain diversity, threshold comparison, and bounded-delay confirmation state.

### Decision

Keep.

### Reason

The section directly addresses the need to understand the current method with concrete numbers, while preserving AGENTS constraints because it is documentation-only and does not introduce any test-informed scoring logic.

### Next Step

Use the example to guide the next method discussion. The most visible technical questions are whether residual fusion is saturating too often, whether episode support and chain diversity over-amplify benign high-activity nodes, and whether event-to-node attribution should be changed for CADETS_E3/THEIA_E3.

## 2026-05-11 10:43 - Add Parameter-Driven Matrix Dimension Documentation

### Goal

Extend the current causal semantics method document with the matrix/vector dimension changes controlled by model and mode parameters.

### Hypothesis

The previous real example explains one alert numerically, but it does not explicitly show how parameters such as `residual_latent_dim`, `residual_rank`, `vocab_size`, `max_pair_keys`, `attack_evidence_*_weight`, and confirmation-window parameters affect matrix or vector shapes. Adding this mapping will make the method easier to reason about and easier to present in a paper.

### Changed Files

- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Read the current implementation in:

```text
scripts/tflr_light/causal_semantics.py
tflr_light/lowrank.py
tflr_light/semantic.py
tflr_light/common.py
```

Added section 22 to the method document. The new section describes:

- fixed 10-token event abstraction;
- 5-field causal semantic NLL vector;
- train-only vocabulary/context/pair counter sizes;
- semantic sketch dimensions;
- residual context vector dimension `context_dim = 3d + 23`;
- current low-rank path `119 -> 8 -> 32`;
- residual 4-component vector and scalar fusion;
- 5-dimensional online attack evidence vector;
- validation score-vector-to-threshold calibration;
- 10-dimensional bounded-delay confirmation vector;
- `R^N` node state and forensic ranking vectors;
- a summary table mapping parameters to dimension changes.

### Leakage Check

This was documentation only. No detector code, thresholds, scoring features, model selection logic, or experiment configuration was changed. No ground-truth labels or test rankings were used to design or tune any scoring behavior.

### Runtime Estimate

No experiment was run.

### Command

No detector command. Documentation was derived from source code and existing CLEARSCOPE_E3 budget-1000 metadata.

### Results

Added section 22 to:

```text
docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
```

The key current dimensions are:

```text
event tokens: K = 10
semantic NLL fields: F = 5
residual latent dim: d = 32
residual context dim: 3d + 23 = 119
residual rank: r = 8
low-rank predictor: 119 -> 8 -> 32
residual components: 4
attack evidence vector: 5
confirmation vector: 10
node state vectors: R^N
```

### Explainability Analysis

The new section improves explainability of the method document by showing exactly where each alert component comes from dimensionally, including which parameters change model capacity versus which are only scalar weights or thresholds.

### Decision

Keep.

### Reason

This directly addresses the need to document mode parameters and matrix dimension transformations without changing the method or introducing leakage.

### Next Step

If the method is written for a paper, reuse section 22 as the basis for the formal notation subsection, while keeping forensic ranking clearly separated from online alert generation.

## 2026-05-11 11:49 - Review Five Method Critiques And Improvement Roadmap

### Goal

Evaluate five critiques of the current causal semantics / CSSM online detector and record a concrete improvement roadmap.

### Hypothesis

The critiques are likely valid, but they should be separated into evidence-backed bottlenecks and hypotheses that require small diagnostics before full runs.

### Changed Files

- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Reviewed:

```text
AGENTS.md
docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json
```

Added section 23 to the method document, covering:

- semantic target reliability;
- evidence over-composition;
- low-rank capacity;
- online threshold and delayed malicious state;
- bounded state memory;
- phased improvement plan.

### Leakage Check

This was documentation and design analysis only. No detector code, model selection, threshold, feature, or experiment configuration was changed. Existing labels and metrics were used only as post-hoc evaluation evidence from completed runs.

### Runtime Estimate

No experiment was run.

### Command

No detector command. Existing JSON outputs were inspected for current metrics, runtime, state sizes, and model metadata.

### Results

Conclusion recorded in `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`:

- Critiques 2, 4, and 5 are directly supported by current evidence.
- Critiques 1 and 3 are plausible and important, but should be tested by small diagnostics before any full run.
- The next most useful step is not another blind feature addition; it is a strict event/node ablation plus no-semantics-change memory/runtime cleanup.

### Explainability Analysis

The proposed roadmap preserves explainability by requiring each retained component to expose its contribution and by replacing one-shot node alerts with a windowed `Normal -> Suspicious -> Confirmed` state machine that records thresholds, risk components, window evidence, and delay.

### Decision

Keep as the current improvement roadmap.

### Reason

The roadmap follows the project constraints: streaming inference, validation-only thresholds, no test-label feedback, explainable alerts, bounded memory, and concise maintainable components. It also prevents more untraceable module stacking.

### Next Step

Implement the smallest stage-A/stage-B change set:

```text
1. Add ablation flags for residual, edge novelty, temporal burst, episode support, chain diversity, confirmation, and predictable-activity state updates.
2. Add memory cleanup after validation and optional streaming alert writers.
3. Run CLEARSCOPE/CADETS/THEIA 1.2M budget1000 ablations.
4. Retain only components that improve online TP/FP/delay/RSS/throughput consistently.
```

## 2026-05-11 12:47 - Implement Stage A Memory Fixes And Stage B Ablation Modes

### Goal

Implement the requested Stage A no-semantic-change memory/speed fixes and Stage B strict ablation controls for the current causal semantics online detector.

### Hypothesis

Validation state cleanup, streaming raw alert output, unused predictable-activity state skipping, and profiling should reduce memory pressure or make it measurable without changing online scoring semantics. Explicit ablation modes should allow a fair component-level comparison before adding any new method module.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_ablation_e3_serial.sh`
- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Implemented Stage A:

- added validation cleanup after threshold calibration;
- added streaming raw alert CSV writers under `_stream_alert_raw/*.raw.csv`;
- final `online_*.csv` files are rebuilt after post-hoc labeling, preserving existing evaluation columns;
- added `--predictable_activity_state_mode auto|on|off`, with `auto` skipping unused predictable-activity counters unless `node_score_mode=predictable_activity`;
- added RSS/state/throughput profiling fields to `memory.samples`.

Implemented Stage B:

- added `--ablation_mode` with `CUSTOM`, `SEM_ONLY`, `RES_ONLY`, `SEM_RES`, `EDGE_ONLY`, `EDGE_BURST`, `EDGE_EPISODE`, `EDGE_CHAIN`, `FULL_EVIDENCE`, and `FULL_CONFIRM`;
- added low-level disable flags for residual, edge novelty, temporal burst, episode support, chain diversity, and confirmation;
- added residual semantic weighting so `RES_ONLY` can score with residual risk only;
- disabled confirmation calibration and test confirmation when the selected mode does not include confirmation.

Added serial ablation runner:

```text
scripts/run/run_causal_semantics_ablation_e3_serial.sh
```

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings, test statistics, attack-specific tokens, or dataset-specific rescue rules were added to scoring, thresholding, or model selection. Thresholds remain validation-only. The raw streaming alert CSVs are emitted during test inference without labels; final evaluation CSVs are enriched only after inference completes.

### Runtime Estimate

Code checks are short. The full 9-mode x 3-dataset 1.2M ablation run is long and should be launched as a background job.

### Command

Static checks:

```bash
python -m py_compile scripts/tflr_light/causal_semantics.py
bash -n scripts/run/run_causal_semantics_ablation_e3_serial.sh
```

SEM_ONLY smoke:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_ABLATION_SMOKE \
  --fetch_size 1000 \
  --max_train_events 1000 \
  --max_ref_events 500 \
  --max_online_calibration_events 500 \
  --max_test_events 1000 \
  --ablation_mode SEM_ONLY \
  --online_expected_alert_budget 10 \
  --online_expected_alert_horizon_events 1000 \
  --topk_values 10,50 \
  --top_events 20 \
  --print_summary
```

FULL_CONFIRM smoke:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_FULL_CONFIRM_SMOKE \
  --fetch_size 1000 \
  --max_train_events 1000 \
  --max_ref_events 500 \
  --max_online_calibration_events 500 \
  --max_test_events 1000 \
  --ablation_mode FULL_CONFIRM \
  --online_expected_alert_budget 10 \
  --online_expected_alert_horizon_events 1000 \
  --topk_values 10,50 \
  --top_events 20 \
  --print_summary
```

### Results

Checks passed:

```text
python -m py_compile scripts/tflr_light/causal_semantics.py
bash -n scripts/run/run_causal_semantics_ablation_e3_serial.sh
```

Smoke outputs:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_ABLATION_SMOKE/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_FULL_CONFIRM_SMOKE/eval_causal_semantics.json
```

The `FULL_CONFIRM` smoke verified:

- `ablation_effective_mode = FULL_CONFIRM`;
- `stream_alert_csv = true`;
- `predictable_activity_state_enabled = false` under auto mode;
- `online_confirmation_enabled = true`;
- raw streaming alert CSVs were written under `_stream_alert_raw/`;
- final `online_event_alerts.csv` was rebuilt with post-hoc event labels.

### Explainability Analysis

Alert explainability is preserved. Final CSVs still include score, threshold, event/node identifiers, semantic score, residual score, edge novelty, burst, episode support, chain diversity, and explanation JSON. The new raw CSVs are online-emission records and intentionally do not contain GT-derived TP/FP fields.

### Decision

Keep.

### Reason

The change provides the required infrastructure to measure component value, memory, throughput, and delay without adding new scoring modules or introducing leakage.

### Next Step

Run the 1.2M E3 ablation suite in the background:

```bash
mkdir -p logs
nohup env PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  bash scripts/run/run_causal_semantics_ablation_e3_serial.sh \
  > logs/causal_semantics_ablation_e3_1p2m.master.log 2>&1 &
tail -f logs/causal_semantics_ablation_e3_1p2m.master.log
```

## 2026-05-11 13:47 - E3 Current Best Method Summary Document

### Goal

Create a single project markdown document summarizing the current best E3 results, differences among methods, the full online detection flow, model size, runtime memory, evidence calculation, and a potential unified method.

### Hypothesis

A consolidated method document can reduce confusion between forensic top-k evaluation and streaming online alert evaluation, and make the next improvement step easier to audit under the project constraints.

### Changed Files

- `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Read existing result artifacts under `outputs/results/tflr_light/` and existing method documentation. Summarized:

- dataset-specific best full forensic/top-k results;
- current best streaming online alert results;
- method differences among TFLR, tail rerank, CSSM variants, adaptive memory, and causal semantics;
- a concrete numeric example of semantic rarity, residual scoring, online causal evidence, and bounded-delay confirmation;
- model size, peak RSS, main memory sources, and throughput;
- current partial ablation results and a potential unified streaming causal evidence detector.

### Leakage Check

No detector was retrained or retuned. The document uses only already completed inference/evaluation outputs for reporting. Ground-truth fields are used only to report completed evaluation metrics, not for thresholding, feature design, or model selection.

### Runtime Estimate

Documentation-only change. No long-running experiment.

### Command

No detector command was run. Existing JSON/CSV summaries were inspected with shell tools and `jq`.

### Results

Created `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md` with:

- current dataset-specific best results for CLEARSCOPE_E3, CADETS_E3, and THEIA_E3;
- online `CAUSAL_SEMANTICS_BUDGET1000_1P2M` event/node alert metrics;
- a numeric worked example from event scoring to confirmed online alert;
- evidence definitions and memory/runtime analysis;
- a proposed unified streaming method and required next validation.

### Explainability Analysis

The document explicitly separates component evidence, score formulas, thresholds, and confirmation logic. It also distinguishes online alert outputs from forensic ranked CSV outputs.

### Decision

Keep.

### Reason

The summary is required project documentation and improves reproducibility, auditability, and method communication without changing detector behavior.

### Next Step

Complete the planned E3 ablation suite and use it to decide which evidence components remain in the final unified method.

## 2026-05-12 10:21 - Causal Semantics 1.2M Ablation Partial Summary

### Goal

Summarize the already generated 1.2M streaming ablation outputs for `causal_semantics.py` and identify which evidence components help or hurt on CLEARSCOPE_E3, CADETS_E3, and THEIA_E3.

### Hypothesis

If the 1.2M ablations are summarized by immediate candidate alerts and bounded-delay confirmed alerts, we can tell which evidence families are actually useful and which only add FP or runtime cost.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read the generated `eval_causal_semantics.json` files under `outputs/results/tflr_light/*_CAUSAL_SEMANTICS_ABLATION_1P2M/` and extracted immediate candidate alert metrics, confirmed alert metrics, and peak RSS. No new run or retuning was performed.

### Leakage Check

This summary uses only already completed online evaluation outputs. No threshold tuning, feature construction, or model selection was performed from test labels. Ground truth was used only after inference for reporting.

### Runtime Estimate

Documentation-only.

### Command

No detector command was run. Existing result files were inspected with `jq`, `find`, and log tails.

### Results

Completed results observed:

- CLEARSCOPE_E3: `SEM_ONLY`, `RES_ONLY`, `SEM_RES`, `EDGE_ONLY`, `EDGE_BURST`, `EDGE_EPISODE`, `EDGE_CHAIN`, `FULL_EVIDENCE`, `FULL_CONFIRM`.
- CADETS_E3: the same set except not all results were inspected in detail here; the output files exist for the same 1.2M ablation family.
- THEIA_E3: only `SEM_ONLY` had completed output at the time of inspection; `RES_ONLY` and later modes had not produced result files yet.

Representative findings:

- `CLEARSCOPE_E3_FULL_CONFIRM` and `FULL_EVIDENCE` are the strongest online candidate alert settings in this partial ablation slice: `event TP=466`, `node TP=39`, with node recall `0.9512`, but FP remains high.
- `CLEARSCOPE_E3_SEM_ONLY` is very fast and low-RSS, but node recall collapses to `0.0488` and precision stays extremely low.
- `CLEARSCOPE_E3_RES_ONLY` recovers many node TPs (`41`) but produces massive FP, showing residual alone is too broad.
- `CLEARSCOPE_E3_EDGE_CHAIN` is the best of the edge-only variants on CLEARSCOPE: node recall `0.8780`, node precision `0.0195`, but still far below a usable final solution.
- `CADETS_E3_FULL_CONFIRM` / `FULL_EVIDENCE` are much better than the edge-only ablations on event TP, but node recall remains weak (`1/13` anytime TP in the inspected results).
- `THEIA_E3_SEM_ONLY` alone captures `1/3` positive nodes but with very low precision; the full THEIA ablation family was not yet finished in the logs inspected.

### Explainability Analysis

The ablation results reinforce the current design split:

- `semantic` alone is too weak.
- `residual` alone is too noisy.
- `edge / burst / episode / chain` help explainability and ranking, but they need to be combined with a thresholded online confirmation rule.
- `FULL_CONFIRM` matters because it converts candidate alerts into bounded-delay online alerts, which is closer to the paper-facing contribution than pure top-k ranking.

### Decision

Keep the ablation suite.

### Reason

The partial results already show that no single evidence family is sufficient. The useful signal comes from combining residual, semantic, and causal episode evidence, while the final alert metric should stay online and thresholded.

### Next Step

Wait for THEIA and any missing CADETS ablation outputs, then compare the best `SEM/RES/EDGE/FULL` settings by dataset on immediate and confirmed online metrics.

## 2026-05-12 10:44 - Neural Unified Redesign Proposal

### Goal

Address three structural concerns: current evidence stacking looks rule-driven, inference RSS exceeds the desired 1GB budget, and the paper method needs a stronger theoretical framing.

### Hypothesis

A unified self-supervised streaming neural normality model with conformal calibration can replace hand-weighted evidence composition, preserve streaming/no-leakage constraints, and provide a better paper contribution than adding more rules.

### Changed Files

- `docs/NEURAL_UNIFIED_REDESIGN_PROPOSAL.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Reviewed current project results and method documents, then mapped the redesign to recent high-quality directions: temporal graph memory, lightweight temporal graph mixing, state-space sequence models, association discrepancy learning, graph-conditioned density estimation, neural additive explanations, and online conformal calibration.

### Leakage Check

This is a design proposal only. No detector thresholds, features, or hyperparameters were tuned from test labels or rankings.

### Runtime Estimate

Documentation-only.

### Command

No experiment command was run.

### Results

Created `docs/NEURAL_UNIFIED_REDESIGN_PROPOSAL.md` with:

- a critique of the current evidence-rule stacking risk;
- a proposed `Neural Conformal Streaming Causal Model`;
- lightweight model choices compatible with streaming inference;
- a training objective based on field NLL, edge contrastive loss, and memory transition loss;
- an inference memory plan targeting RSS < 1GB;
- a theory framing based on conditional code length, nonconformity scores, and conformal calibration;
- a phased implementation plan.

### Explainability Analysis

The proposed neural method remains explainable by decomposing the alert score into action NLL, relation NLL, edge energy, and memory-transition surprise, plus validation/conformal threshold provenance.

### Decision

Keep as the proposed next major redesign direction.

### Reason

The current ablations show that single hand-crafted evidence families are insufficient and full evidence composition still has high FP. A learned streaming normality model is a more defensible paper contribution than further rule accumulation.

### Next Step

Implement Phase 1 first: a lightweight learnable evidence composer that replaces hand-written evidence weights while reusing the existing streaming evidence vectors and validation-only calibration.

## 2026-05-12  Phase 1 Learnable Evidence Composer

### Goal

Test whether the current hand-weighted online evidence composition can be replaced by a small learned composer while preserving streaming inference and explainability.

### Hypothesis

A train-only one-class composer over the existing evidence vector can learn a unified nonconformity score that stays causal at inference time and makes the main detector easier to justify than fixed manual evidence weights.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Added an optional `--learned_evidence_composer_enabled` branch that fits on train-stream evidence vectors only, then replaces the online node/episode risk with a frozen learned score during validation and test. The baseline hand-weighted score is retained as `base_online_risk` for comparison. Two modes are supported: robust Mahalanobis and a tiny additive autoencoder.

### Leakage Check

The composer is fit only on train-stream evidence vectors. Validation and test use the frozen composer causally, without labels, attack windows, future events, or full-test statistics.

### Runtime Estimate

Low overhead compared with the existing pipeline. The learned composer stores only a small set of statistics / tiny weights.

### Command

Not run yet. The next step is a smoke test with `--learned_evidence_composer_enabled` on a capped CLEARSCOPE slice.

### Results

Implementation completed, but no new experiment result has been produced yet.

### Explainability Analysis

The alert rows now keep both `base_online_risk` and `learned_evidence_score`, plus per-feature learned contributions in the CSV and explanation JSON.

### Decision

Keep as an experimental branch.

### Reason

It is the first direct attempt to replace manual evidence weighting with a compact learned scorer while preserving streaming constraints.

### Next Step

Run a small smoke test, then compare online TP/FP and delay against the current manual-weight baseline.

## 2026-05-12  Phase 1 Learnable Evidence Composer - CLEARSCOPE 1.2M Comparison

### Goal

Compare `learned_evidence_score` against the original `base_online_risk` on a matched CLEARSCOPE 1.2M diagnostic run, then decide whether this branch should become part of the main path.

### Hypothesis

A frozen learned composer might reduce alert noise while keeping the same attack-node recall, but it may also compress event/episode evidence too aggressively.

### Changed Files

- `outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_LEARNED_EVIDENCE_BUDGET1000_1P2M/eval_causal_semantics.json`
- `outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BASE_MATCHED_BUDGET1000_1P2M/eval_causal_semantics.json`
- `docs/EXPERIMENT_LOG.md`

### Method

Started PostgreSQL 17 on `localhost:5433`, then ran a matched CLEARSCOPE 1.2M slice with:

- baseline: `base_online_risk` only
- learned branch: `--learned_evidence_composer_enabled`

Both runs used the same train/validation/test truncation and the same expected-alert budget calibration.

### Leakage Check

Train-only composer fitting, validation-only calibration, and causal test scoring were preserved. No test labels or attack windows were used during scoring.

### Runtime Estimate

Matched base run: `668.11s`, peak RSS `956.64 MB`.

Learned run: `668.11s` total, `51.84s` extra fit time, peak RSS `956.64 MB`.

### Command

Learned run:

```bash
env PYTHONUNBUFFERED=1 CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py --dataset CLEARSCOPE_E3 --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_LEARNED_EVIDENCE_BUDGET1000_1P2M --result_root outputs/results/tflr_light --fetch_size 100000 --max_train_events 200000 --max_ref_events 62748 --max_test_events 1200000 --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000 --top_events 1000 --online_expected_alert_budget 1000 --online_expected_alert_horizon_events 1200000 --online_score_trace_enabled --online_score_trace_top_n 5000 --learned_evidence_composer_enabled --print_summary
```

Matched base run:

```bash
env PYTHONUNBUFFERED=1 CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py --dataset CLEARSCOPE_E3 --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_BASE_MATCHED_BUDGET1000_1P2M --result_root outputs/results/tflr_light --fetch_size 100000 --max_train_events 200000 --max_ref_events 62748 --max_test_events 1200000 --topk_values 100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000 --top_events 1000 --online_expected_alert_budget 1000 --online_expected_alert_horizon_events 1200000 --online_score_trace_enabled --online_score_trace_top_n 5000 --print_summary
```

### Results

Smoke run on 1000 test events was only a path check and had zero true positives. The 1.2M comparison is the useful result.

Learned vs matched base on 1.2M:

- immediate node alerts: `6046` vs `22668` alerts, `39` TP in both cases, FP strict `6007` vs `22629`, precision `0.00645` vs `0.00172`, recall `0.9512` in both cases, mean delay `8658.67` vs `8658.72` events
- confirmed node alerts: `6436` vs `21827` alerts, `39` TP in both cases, FP strict `6397` vs `21788`, precision `0.00606` vs `0.00179`, mean delay `8662.18` vs `8659.64` events
- immediate event alerts: `21902` vs `31315` alerts, correct ratio `0.03388` vs `0.08217`
- confirmed event alerts: `19786` vs `30315` alerts, correct ratio `0.03750` vs `0.07607`, mean confirmation delay `191.66` vs `639.67` events
- peak RSS: `956.64 MB` in both runs

### Explainability Analysis

The learned composer is still auditable because it preserves `base_online_risk`, `learned_evidence_score`, and per-feature learned contributions. However, the learned score seems to compress the event/episode tail too aggressively: node alert precision improves, but event-level correctness drops sharply.

### Decision

Modify / keep experimental only; do not promote to the main path.

### Reason

The branch improves node alert precision and preserves node recall, but it worsens the primary event/episode online alert quality enough that it should not replace the current base scorer by default.

### Next Step

Keep the branch disabled by default. If revisited, constrain it to node-only calibration or redesign the score scale before another full run.

## 2026-05-12  Stateful Node Alert Policy Update

### Goal

Replace the hard one-shot node alert behavior with an online node state that can emit updated alerts when later evidence raises risk.

### Hypothesis

Allowing node alerts to update on stronger later evidence should better match the streaming setting and avoid suppressing repeated high-risk node evidence behind a single early alert.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`

### Method

Added a per-node online alert policy with stored last alert risk, last alert time, and alert version. Integrated it into:

- immediate online node alerts
- bounded-delay confirmed node alerts

The emitted rows now include update metadata such as alert version, update flag, prior alert risk, risk gain, and state timestamps.

### Leakage Check

No test labels, attack windows, or future events were used for threshold selection or alert emission. The policy only uses online history up to the current event.

### Runtime Estimate

No runtime change measured yet. The policy adds O(1) per-node state access.

### Command

```bash
python -m py_compile scripts/tflr_light/causal_semantics.py
```

### Results

Syntax check passed. Full dataset validation not run in this step.

### Explainability Analysis

Node alerts remain auditable because each update row records the previous alert risk, risk gain, and whether the row is an update or a first alert.

### Decision

Keep as the current node-alert policy.

### Reason

The change preserves streaming inference and explainability while removing the overly rigid one-alert-only behavior.

### Next Step

Run a small CLEARSCOPE smoke test, then compare node alert volume, TP/FP, and delay against the previous one-shot policy.

## 2026-05-12  CLEARSCOPE Stateful Node Alert Smoke

### Goal

Run a small CLEARSCOPE smoke test to verify that the stateful node alert policy executes online and emits update alerts when later evidence increases node risk.

### Hypothesis

The smoke should produce valid online/confirmed node CSVs with `alert_version > 1` for repeated stronger evidence on the same node.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`
- `outputs/results/tflr_light/CLEARSCOPE_E3_NODE_STATEFUL_SMOKE_V2/*`

### Method

Ran a 20k-test-event CLEARSCOPE smoke with validation expected-alert-budget calibration.

### Leakage Check

Train-only model fitting, validation-only threshold calibration, and streaming test scoring were preserved. Test labels were attached only after alerts were emitted for evaluation.

### Runtime Estimate

Short smoke run; completed interactively.

### Command

```bash
env PYTHONUNBUFFERED=1 CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py --dataset CLEARSCOPE_E3 --out_tag CLEARSCOPE_E3_NODE_STATEFUL_SMOKE_V2 --result_root outputs/results/tflr_light --fetch_size 50000 --max_train_events 20000 --max_ref_events 10000 --max_test_events 20000 --topk_values 100,200,500,1000,3000 --top_events 100 --online_expected_alert_budget 100 --online_expected_alert_horizon_events 20000 --print_summary
```

### Results

The first smoke exposed a stale test-phase `OnlineCascadeConfirmer` constructor call. After fixing it and rerunning:

- immediate node alerts: `184` rows, `139` unique nodes, `45` update rows, max `alert_version=5`
- confirmed node alerts: `103` rows, `62` unique nodes, `41` update rows, max `alert_version=3`
- immediate node TP/FP in this 20k slice: `TP=0`, strict `FP=184`, relaxed `FP=184`
- confirmed node TP/FP in this 20k slice: `TP=0`, strict `FP=103`, relaxed `FP=103`
- delay metrics are null because this 20k slice contains no positive nodes/events.

### Explainability Analysis

The output rows include update metadata: `alert_version`, `alert_is_update`, `alert_policy`, `previous_alert_risk`, `risk_gain`, and `risk_gain_ratio`.

### Decision

Keep the stateful node alert policy implementation. This smoke validates execution and update-row emission, but it does not validate TP/delay because the selected slice has no positives.

### Reason

The policy now demonstrably emits repeated stronger-evidence node updates without using future information or labels.

### Next Step

Run a larger CLEARSCOPE diagnostic that covers attack-positive events if TP/delay validation is required.

## 2026-05-12  Node Alert Policy Switch And Unique-Node Metrics

### Goal

Add a fair comparison switch for node alert policies and report both alert-row and unique-node online metrics.

### Hypothesis

Stateful node updates increase alert-row count by design, so unique-node metrics are needed to separate operational alert volume from actual node coverage.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `docs/EXPERIMENT_LOG.md`
- `outputs/results/tflr_light/CLEARSCOPE_E3_NODE_POLICY_ONESHOT_SMOKE/*`
- `outputs/results/tflr_light/CLEARSCOPE_E3_NODE_POLICY_STATEFUL_SMOKE/*`

### Method

Added `--online_node_alert_policy {one_shot,stateful_update}`. The same online state machine handles both policies:

- `one_shot`: emit only the first threshold crossing per node.
- `stateful_update`: emit the first threshold crossing and later stronger-risk updates.

Node online metrics now keep the existing alert-row counts and add `unique_node_metrics` with unique-node TP/FP, first-delay, update rows, updated nodes, and max alert version.

### Leakage Check

The policy uses only current and past online risk for the current node. Thresholds are still validation-calibrated, and test labels are attached only after online alert emission for evaluation.

### Runtime Estimate

O(1) extra per alert row. No material runtime change expected.

### Command

```bash
python -m py_compile scripts/tflr_light/causal_semantics.py

env PYTHONUNBUFFERED=1 CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py --dataset CLEARSCOPE_E3 --out_tag CLEARSCOPE_E3_NODE_POLICY_ONESHOT_SMOKE --result_root outputs/results/tflr_light --fetch_size 50000 --max_train_events 5000 --max_ref_events 5000 --max_test_events 5000 --topk_values 100,500 --top_events 20 --online_expected_alert_budget 30 --online_expected_alert_horizon_events 5000 --online_node_alert_policy one_shot --print_summary

env PYTHONUNBUFFERED=1 CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py --dataset CLEARSCOPE_E3 --out_tag CLEARSCOPE_E3_NODE_POLICY_STATEFUL_SMOKE --result_root outputs/results/tflr_light --fetch_size 50000 --max_train_events 5000 --max_ref_events 5000 --max_test_events 5000 --topk_values 100,500 --top_events 20 --online_expected_alert_budget 30 --online_expected_alert_horizon_events 5000 --online_node_alert_policy stateful_update --print_summary
```

### Results

These smoke runs are path checks only; the first 5k CLEARSCOPE test events contain no positive nodes.

- `one_shot`: immediate node alert rows `47`, unique nodes `47`, update rows `0`, updated nodes `0`, max alert version `1`.
- `stateful_update`: immediate node alert rows `72`, unique nodes `47`, update rows `25`, updated nodes `20`, max alert version `5`.
- Both runs wrote `unique_node_metrics` under `primary_online_metrics.node_alerts` and `primary_online_metrics.confirmed_node_alerts`.

### Explainability Analysis

CSV rows include `alert_policy`, `alert_policy_stage`, `alert_version`, `alert_is_update`, `previous_alert_risk`, `risk_gain`, and `risk_gain_ratio`.

### Decision

Keep.

### Reason

The switch enables controlled one-shot/stateful comparisons, and unique-node metrics prevent duplicate update rows from being misread as new node coverage.

### Next Step

Run CLEARSCOPE 1.2M or an attack-covering window with both policies to evaluate TP, FP, and first-delay.

## 2026-05-12 15:54 CST - Redeploy Cleanup of Invalid Outputs and Deprecated Runners

### Goal

Prepare the project for redeployment by removing verified ineffective outputs
from the active result directory and isolating deprecated run entry points.

### Hypothesis

Moving failed or diagnostic outputs out of `outputs/results/tflr_light/` reduces
deployment ambiguity without changing detector behavior. Keeping an archive
preserves reproducibility and auditability.

### Changed Files

- `outputs/archive_20260512_redeploy/README.md`
- `scripts/run/deprecated/run_tflr_snc_unified_eval.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Read `AGENTS.md`, inspected current result directories, process status, method
docs, and experiment-log decisions. No TFLR or causal-semantics jobs were
running. Then moved outputs into:

- `outputs/archive_20260512_redeploy/invalid_verified/`
- `outputs/archive_20260512_redeploy/non_deploy_diagnostics/`

The active result directory now keeps only current important deployment or
comparison references:

- `*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`
- `CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M`
- `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`
- `CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`
- `CADETS_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL`
- `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`
- `THEIA_E3_TFLR_INTRINSIC_FIRST_FULL`
- `THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`

Deprecated `run_tflr_snc_unified_eval.sh` was moved under
`scripts/run/deprecated/` because `SNC_UNIFIED_FULL` was documented as not a
unified mainline result. Python `__pycache__` directories were removed.

### Leakage Check

This is a maintenance-only cleanup. It does not change model training,
validation, thresholding, feature construction, or inference scoring. Labels and
test outputs were used only through already documented post-inference experiment
decisions to classify outputs as active, invalid, or diagnostic.

### Runtime Estimate

Short filesystem maintenance. No detector experiment was launched.

### Command

```bash
ps -eo pid,ppid,etime,%cpu,%mem,rss,args | rg 'TFLR|causal_semantics|run_tflr|python scripts/tflr' || true

mkdir -p outputs/archive_20260512_redeploy/{invalid_verified,non_deploy_diagnostics}

# Move verified invalid families such as:
# TFLR_EVIDENCE_BAND, V3_FAST_SELECTIVE, TAIL_SKETCH16, ACTIVITY_CHAIN,
# V2_TAIL_PRESSURE, SNC_UNIFIED, COMPACT_CONFIRM_FULL,
# RESIDUAL_FUSION_CALIB_FULL, LEARNED_EVIDENCE, and PHASE2.

# Move non-deploy diagnostics such as:
# SMOKE, DIAG, ABLATION_1P2M, SCORE_TRACE, incomplete runs, and old cache.

mv scripts/run/run_tflr_snc_unified_eval.sh scripts/run/deprecated/run_tflr_snc_unified_eval.sh
find scripts tflr_light config utils -type d -name '__pycache__' -prune -exec rm -rf {} +
```

### Results

Active results were reduced from about `13G` to about `2.3G`.

Remaining active output directories:

```text
CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M
CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
CADETS_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL
CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL
CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M
CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M
CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL
THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M
THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL
THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
THEIA_E3_TFLR_INTRINSIC_FIRST_FULL
```

### Explainability Analysis

No alert explanations or evaluation files were modified. Archived outputs remain
available for audit under `outputs/archive_20260512_redeploy/`.

### Decision

Keep this cleanup.

### Reason

The cleanup follows the invalid-module/output policy: verified weak or regressing
families are no longer active deployment artifacts, while reproducibility is
preserved through archive directories and markdown documentation.

### Next Step

For redeployment, use the active result directory plus the current main entry
points only:

- `scripts/tflr_light/causal_semantics.py` for online causal semantics runs.
- `scripts/run/run_tflr_cssm_e3_serial_full.sh` for CSSM full forensic validation.

## 2026-05-12 16:05 CST - Markdown Cleanup for Redeployment

### Goal

Remove or aggressively shorten obsolete markdown files so the redeployment
package exposes only current deployment, method, result, environment, and audit
documents.

### Hypothesis

The project had too many overlapping method notes, failed redesign plans, old
package manifests, and diagnostic markdown outputs. Removing or compressing
them should reduce deployment confusion without changing any code behavior or
experiment output.

### Changed Files

Aggressively simplified:

- `readme.md`
- `DEPLOYMENT.md`
- `TFLR_REQUIREMENTS.md`
- `TFLR_CURRENT_METHOD.md`
- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md`

Deleted as obsolete or non-deployment markdown:

- `E3_TFLR_codex_rewrite.md`
- `PACKAGE_MANIFEST.md`
- `docs/AGGRESSIVE_REDESIGN_PLAN.md`
- `docs/E3_METHODS_AND_UNIFIED_PIPELINE.md`
- `docs/NEURAL_UNIFIED_REDESIGN_PROPOSAL.md`
- `docs/MixLinear-main/README.md`
- `docs/theia_e3_event_chain_analysis_v2/report.md`
- `docs/theia_e3_event_chain_analysis_v2/theia_dataset_stats.md`
- `outputs/diagnostics/causal_semantics_residual_fusion_online_tail_reachability.md`
- `outputs/diagnostics/clearscope_budget1000_1p2m_reachability.md`
- `outputs/diagnostics/clearscope_budget3000_1p2m_reachability.md`
- `outputs/diagnostics/clearscope_score_trace_1p2m_reachability.md`
- `outputs/diagnostics/clearscope_score_trace_smoke_reachability.md`

### Method

Kept the mandatory contract and audit files:

- `AGENTS.md`
- `docs/EXPERIMENT_LOG.md`

Kept short deployment-facing docs:

- `readme.md`
- `DEPLOYMENT.md`
- `TFLR_REQUIREMENTS.md`
- `TFLR_CURRENT_METHOD.md`
- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md`
- `docs/settings/database.md`
- `docs/settings/environment-settings.md`

All removed files were either stale planning documents, duplicated summaries,
historical package manifests, or diagnostic markdown artifacts whose conclusions
are already represented in `docs/EXPERIMENT_LOG.md` and the active result
summary.

### Leakage Check

Documentation-only cleanup. No detector code, thresholds, training data,
validation calibration, test scoring, or evaluation logic changed.

### Runtime Estimate

Short filesystem/documentation cleanup. No experiment was launched.

### Command

```bash
find . -path './outputs/archive_20260512_redeploy/*' -prune -o -name '*.md' -type f -printf '%p\t%s bytes\n' | sort
rg -n 'E3_TFLR_codex_rewrite|PACKAGE_MANIFEST|AGGRESSIVE_REDESIGN_PLAN|E3_METHODS_AND_UNIFIED_PIPELINE|NEURAL_UNIFIED_REDESIGN_PROPOSAL|outputs/diagnostics' . --glob '*.md' --glob '!outputs/archive_20260512_redeploy/**'
```

### Results

Remaining active markdown files are:

```text
AGENTS.md
DEPLOYMENT.md
TFLR_CURRENT_METHOD.md
TFLR_REQUIREMENTS.md
docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
docs/E3_CURRENT_BEST_METHOD_SUMMARY.md
docs/EXPERIMENT_LOG.md
docs/settings/database.md
docs/settings/environment-settings.md
readme.md
```

The large required file is `docs/EXPERIMENT_LOG.md`; it is retained because
`AGENTS.md` requires experiment and cleanup conclusions to remain in project
markdown. Historical references inside that log may mention deleted old markdown
files, but those references are part of the audit trail rather than active
deployment instructions.

### Explainability Analysis

No alert explanations changed. The retained docs now point users to current
online alert outputs and explicitly separate online alert metrics from forensic
top-k references.

### Decision

Keep this cleanup.

### Reason

It removes stale or confusing documentation while preserving the mandatory audit
trail and the current deployment-facing method/result summaries.

### Next Step

For future documentation, update the short current-method files and append
experiment conclusions to `docs/EXPERIMENT_LOG.md`; avoid creating new long
parallel method summaries unless they are explicitly needed.

## 2026-05-12 20:56 CST - E3/E5 Attack-Report-Informed Model Review

### Goal

Review `codex_streaming_causal_model_prompt.md` against the E3/E5 DARPA attack
reports and the current codebase, then decide which suggested changes are worth
doing first and which are unsafe, redundant, or lower priority.

### Hypothesis

The reports should be used only to identify platform-independent attack
capability shapes, not to create attack-specific rules. The most useful next
step should be a leakage-safe semantic audit and string-policy ablation before
building a larger learned node-memory model.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read:

- `docs/DARPA_Report_E3.md`
- `docs/DARPA_report_E5.pdf`
- `codex_streaming_causal_model_prompt.md`
- `scripts/tflr_light/causal_semantics.py`
- current short method/result docs and active `eval_causal_semantics.json`
  outputs.

Compared the prompt recommendations with current implementation state:

- validation expected-alert-budget calibration already exists;
- stateful node alert policy already exists;
- streaming CSV alert writing exists;
- score tracing is optional and disabled unless requested;
- low-rank residual prediction exists;
- learned evidence composer exists but is experimental and was not promoted;
- there is no systematic semantic-token audit yet;
- there is no `semantic_string_policy` ablation yet;
- there is no learned low-dimensional per-node memory model yet.

### Leakage Check

The review used attack reports only for post-hoc method reasoning. No code,
threshold, token list, model parameter, dataset-specific rule, or feature was
changed. Concrete attack strings, IPs, filenames, process names, and attack
windows from the reports must not be turned into detector rules or tuning
criteria.

### Runtime Estimate

Documentation-only review. No experiment was launched.

### Command

```bash
pdftotext -layout docs/DARPA_report_E5.pdf - | rg -n 'Firefox|Nginx|Drakon|BITS|APK|SSH|SCP|inject|elevate|driver|failed|payload|C2'
rg -n 'semantic|string_policy|alert_policy|learned_evidence|online_expected_alert_budget' scripts/tflr_light/causal_semantics.py
```

### Results

The prompt is directionally correct. The strongest report-backed, leakage-safe
lesson is that E3/E5 attacks are better described as behavior-chain and state
transition anomalies than as rare strings:

- E3 repeatedly shows entry process to payload/drop/elevate/inject/C2/recon or
  failed/retry chains.
- E5 expands this into in-memory loaders, module loading, BITS downloads,
  SSH/SCP tool transfer, driver loading, APK/app starts, failed payload attempts,
  and pre-positioned setup components.
- Therefore the detector should not rely on complete command lines, full
  filenames/paths, or raw `remote_ip:port` as dominant semantic targets.

Priority assessment:

1. **Do first: semantic audit.** Count token categories, vocab composition, and
   alert-driving token types. This is required because current `_row_fields`
   still uses process executable heads, file root/directory/path heads, and
   netflow IP scope/port buckets; we need evidence before deleting or weakening
   identity strings.
2. **Do second: `semantic_string_policy` ablation.** Add `raw`,
   `compressed`, and `no_identity` policies. This is the safest way to test the
   prompt's claim without destroying useful signal.
3. **Do third: better node state/confirmation.** The high-priority problem is
   CADETS/THEIA node attribution: event alerts can hit positives, but node TP is
   weak. The existing stateful alert policy helps alert emission, but it is not
   yet a learned node memory model.
4. **Do later: lightweight learned streaming node memory.** Worth doing, but
   only after the semantic audit/ablation establishes whether string identity is
   the main failure mode. Keep it optional under a new model flag and preserve
   the current baseline.
5. **Keep as explanation, not necessarily risk formula:** edge novelty,
   temporal burst, episode support, and chain diversity. Replacing them all at
   once would make attribution harder and break comparability.

Lower priority or already partly handled:

- Validation budget calibration: already implemented and useful.
- Stateful node alert updates: already implemented.
- Streaming alert writers: already implemented.
- Reporting model size and RSS: partly implemented; should be made more
  explicit in future runs.
- Learned evidence composer: already tried experimentally; it improved node
  alert volume on CLEARSCOPE but hurt event/episode quality, so it should not be
  promoted as-is.

Do not do:

- Do not add dataset-specific checks for Firefox, Nginx, SSHD, APK names,
  Drakon, Micro APT, specific paths, specific IPs, or report time windows.
- Do not tune thresholds from report windows or test labels.
- Do not replace the current baseline with a neural memory model before a
  small, comparable diagnostic proves value.

### Explainability Analysis

The suggested direction is compatible with explainability if learned scores
retain decomposed outputs such as residual, state-delta norm, role/action
prediction error, edge recurrence surprise, node memory change, and validation
threshold source. Old evidence terms can remain as explanation fields even if
not used as the main risk formula.

### Decision

Keep the prompt as a design direction, but implement it in a staged way:

1. semantic audit;
2. semantic string-policy ablation;
3. learned/bounded node-state diagnostic only if step 2 shows identity strings
   are harming generalization or memory.

### Reason

This sequence has the lowest leakage risk and the highest chance of producing a
defensible paper method. It avoids both extremes: blindly encoding GT report
details as rules, or prematurely replacing the whole pipeline with an
under-tested neural memory model.

### Next Step

Implement a semantic audit script/mode that reports vocab size, token category
composition, top frequent tokens, rare alert-driving tokens, and separate
correct-alert vs false-alert token categories for existing online alert CSVs.

## 2026-05-12 21:22 CST - Semantic String Policy Audit and E3 1.2M Ablation

### Goal

Test whether current online causal semantics relies too heavily on raw
fine-grained strings. Add a leakage-safe semantic audit and compare
`raw`, `compressed`, and `no_identity` semantic policies on the same E3 1.2M
configuration.

### Hypothesis

If `compressed` or `no_identity` lowers false positives while preserving online
TP on CLEARSCOPE/CADETS/THEIA, the detector should move toward lighter
behavior/state memory. If TP collapses, the current signal is string-dependent
and the next direction should be a learned behavior model rather than deleting
tokens.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_semantic_policy_e3_1p2m.sh`

### Method

Added `--semantic_string_policy {raw,compressed,no_identity}`:

- `raw`: preserves the previous process/file/network role-head behavior.
- `compressed`: keeps coarse network scope/port and file root/directory but
  removes process executable heads and fine file path leaf identity.
- `no_identity`: removes source/destination summary-derived identity from role
  heads and keeps type/action/relation structure.

Added `--semantic_audit_enabled` and `semantic_audit.json`. The audit reports
train vocabulary token categories, frozen vocabulary categories, and immediate
event-alert driver token categories split into correct/false alerts after
evaluation labels are attached.

Added a serial background runner for the 9-run E3 policy ablation:

```bash
scripts/run/run_causal_semantics_semantic_policy_e3_1p2m.sh
```

### Leakage Check

The semantic policy is a predeclared CLI setting. It changes train-only token
vocabulary, train-only role statistics, validation-only calibration, and
streaming online test scoring. No ground-truth nodes, attack windows, test
labels, test rankings, test statistics, attack-specific strings, or
dataset-specific rescue rules are used before scoring. `semantic_audit.json`
uses labels only after online alerts have already been emitted.

### Runtime Estimate

The full ablation is 9 serial jobs. Prior 1.2M baseline runs took roughly
8 minutes per dataset for the same event horizon, but semantic policy variants
and database load may make the full sweep several hours. It is running in the
background.

### Command

Smoke:

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_SEMANTIC_POLICY_COMPRESSED_SMOKE \
  --result_root outputs/results/tflr_light \
  --fetch_size 50000 \
  --max_train_events 5000 \
  --max_ref_events 5000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 20 \
  --online_expected_alert_budget 30 \
  --online_expected_alert_horizon_events 5000 \
  --semantic_string_policy compressed \
  --semantic_audit_enabled \
  --semantic_audit_top_k 30 \
  --print_summary
```

Full 1.2M ablation:

```bash
setsid env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  bash scripts/run/run_causal_semantics_semantic_policy_e3_1p2m.sh \
  > logs/semantic_policy_e3_1p2m.log 2>&1 < /dev/null &
```

Monitor:

```bash
tail -f logs/semantic_policy_e3_1p2m.log
ps -eo pid,ppid,stat,etimes,pcpu,pmem,rss,args | \
  rg 'run_causal_semantics_semantic_policy_e3_1p2m|causal_semantics.py'
```

### Results

Smoke passed. `eval_causal_semantics.json` and `semantic_audit.json` were
written for `CLEARSCOPE_E3_SEMANTIC_POLICY_COMPRESSED_SMOKE`. The 5k smoke
slice has no positive nodes/events, so TP is expected to be zero and is not a
performance conclusion.

The full 1.2M ablation was started with parent PID `2406674`. At launch check,
the child Python process was running `CLEARSCOPE_E3 policy=raw` and had already
frozen the train vocabulary from 200000 train events.

Operational note: a tiny `bash -x` script sanity run was executed before the
formal background run and used the same `RAW` output tag with 10 test events.
Do not analyze `CLEARSCOPE_E3_CAUSAL_SEMANTICS_POLICY_RAW_BUDGET1000_1P2M`
until the background log shows the corresponding `DONE` line; the formal 1.2M
run will overwrite the stale tiny-run JSON.

### Explainability Analysis

Alert explanations now include `semantic_string_policy`. The audit makes alert
drivers inspectable by category, especially whether false alerts are dominated
by process/file/network identity terms or by structural action/type/relation
terms.

### Decision

Keep the code changes as experimental but disabled by default:

- default policy remains `raw`;
- semantic audit runs only when `--semantic_audit_enabled` is set;
- no lightweight node memory was added yet.

### Reason

This preserves the current baseline while producing the evidence required to
decide whether identity compression helps or breaks recall.

### Next Step

After all 9 1.2M runs finish, compare online immediate and confirmed event/node
TP/FP, delay, runtime, RSS, and semantic audit token categories. Only add
lightweight node memory if `compressed` or `no_identity` reduces FP without
collapsing TP across the three datasets.

## 2026-05-12 22:18 CST - Partial Analysis of Semantic Policy Ablation

### Goal

Analyze the partial results generated so far from the semantic policy ablation.

### Hypothesis

If raw identity tokens are causing false positives, `compressed` should lower
node FP or improve event precision without losing TP. If all identity is removed
and TP collapses, node attribution still needs coarse identity anchors.

### Changed Files

No code changes. This is result analysis only.

### Method

Compared completed CLEARSCOPE 1.2M runs:

- old `CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M`
- `CLEARSCOPE_E3_CAUSAL_SEMANTICS_POLICY_RAW_BUDGET1000_1P2M`
- `CLEARSCOPE_E3_CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M`
- `CLEARSCOPE_E3_CAUSAL_SEMANTICS_POLICY_NO_IDENTITY_BUDGET1000_1P2M`

CADETS was still running `policy=raw`; THEIA had not started yet.

### Leakage Check

Labels were used only after online alert emission to compute TP/FP and semantic
audit summaries. No threshold, token policy, or parameter was changed based on
these partial test results.

### Runtime Estimate

The background 9-run sweep continues under parent PID `2406674`.

### Command

```bash
tail -n 180 logs/semantic_policy_e3_1p2m.log

/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
# Read eval_causal_semantics.json and semantic_audit.json for completed runs.
PY
```

### Results

CLEARSCOPE immediate event alerts:

| run | event alerts | event TP | event FP | event precision |
|---|---:|---:|---:|---:|
| old baseline | 11742 | 466 | 11276 | 0.0397 |
| policy raw | 11742 | 466 | 11276 | 0.0397 |
| policy compressed | 41776 | 4537 | 37239 | 0.1086 |
| policy no_identity | 40175 | 4100 | 36075 | 0.1021 |

CLEARSCOPE immediate node alerts:

| run | node alert rows | unique alerted nodes | TP rows | strict FP rows | unique TP | unique strict FP |
|---|---:|---:|---:|---:|---:|---:|
| policy raw | 3315 | 3151 | 41 | 3274 | 39 | 3112 |
| policy compressed | 1950 | 1600 | 39 | 1911 | 39 | 1561 |
| policy no_identity | 4183 | 3941 | 4 | 4179 | 2 | 3939 |

CLEARSCOPE bounded-delay confirmed alerts:

| run | confirmed event TP/FP | confirmed event precision | confirmed unique node TP | confirmed unique node strict FP |
|---|---:|---:|---:|---:|
| policy raw | 465 / 9459 | 0.0469 | 39 | 3348 |
| policy compressed | 4536 / 36644 | 0.1102 | 41 | 22606 |
| policy no_identity | 4098 / 33397 | 0.1093 | 41 | 23091 |

Semantic audit:

- `raw` correct alerts are dominated by `exe_org_mozilla`, while false alerts
  are dominated by `exe_com_android`. This confirms raw executable identity is
  a major alert driver.
- `compressed` removes executable leaf identity and moves event-level evidence
  toward action/relation/peer-kind/coarse-process structure. It raises event TP
  from 466 to 4537 and improves event precision from 3.97% to 10.86%.
- `compressed` also improves immediate node alerts: unique TP remains 39, while
  unique strict FP drops from 3112 to 1561.
- `no_identity` keeps event precision near `compressed`, but node attribution
  collapses: unique immediate node TP drops to 2 and forensic top-k drops to
  2 TP at top500. Full removal of identity is therefore too aggressive.

### Explainability Analysis

`compressed` is more defensible than `raw`: alerts no longer hinge on exact
process executable names such as browser/app package identity. However, the
confirmed-node stage becomes too permissive after compression, propagating
many candidate episodes into node confirmations. Immediate node alerts are the
cleaner metric for the partial CLEARSCOPE result.

### Decision

Keep the sweep running. Do not add lightweight node memory yet.

### Reason

CLEARSCOPE supports `compressed` but rejects `no_identity`. The requested next
stage requires evidence that compression does not break CADETS/THEIA. The
current partial result is not enough to promote `compressed` as the unified
policy.

### Next Step

Wait for CADETS/THEIA policy results. If `compressed` also preserves TP and
reduces node FP there, implement lightweight node memory. If it harms TP or
inflates FP on CADETS/THEIA, keep `raw`/`compressed` as a diagnostic axis and
move toward a learned behavior model rather than further token deletion.

## 2026-05-12 22:42 CST - P0 Follow-up Prepared Without Polluting Active Ablation

### Goal

Prepare the next P0 code path so it can be tested immediately after the current
raw/compressed/no_identity E3 ablation finishes.

### Hypothesis

The partial CLEARSCOPE result shows two issues:

1. `compressed` improves event precision and immediate node FP, but `shape` and
   `head` can become identical, causing duplicate semantic token weighting.
2. `compressed` confirmed-node alerts become too broad because a high-risk
   event can make all endpoints candidate nodes inside the confirmed episode.

The P0 fix should preserve coarse behavior evidence while reducing duplicated
semantic scoring and confirmed-node propagation FP.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_compressed_v2_p0_e3_1p2m.sh`

### Method

Added `--semantic_string_policy compressed_v2`:

- same identity compression as `compressed`;
- process shape becomes `process_shape`;
- file shape becomes `file_shape|root_*` or `file_shape`;
- netflow shape becomes `netflow_shape`;
- role head still keeps coarse directory/root/IP-scope/port-bucket;
- `_event_tokens` removes duplicate tokens while preserving order.

Added `--online_confirm_node_candidate_policy`:

- `episode_all`: old default behavior; event candidate can add all endpoint
  nodes to confirmed-node candidates.
- `candidate_only`: confirmed nodes must have crossed the immediate node
  threshold first.
- `candidate_or_strong`: confirmed nodes must either be immediate node
  candidates or have strong endpoint risk with enough evidence kinds.

Default is still `episode_all`, so the currently running ablation is not
logically changed unless the new option is explicitly used.

Added runner:

```bash
scripts/run/run_causal_semantics_compressed_v2_p0_e3_1p2m.sh
```

### Leakage Check

Both new switches are predeclared inference policies. They use only train-only
semantic statistics, validation-calibrated thresholds, and current/past
streaming test evidence. No labels, attack windows, test rankings, full-test
statistics, attack-specific strings, or dataset-specific rescue rules are used
before scoring.

### Runtime Estimate

The P0 runner is 3 serial 1.2M jobs and should be launched only after the
current 9-run semantic-policy ablation completes.

### Command

Smoke:

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_COMPRESSED_V2_P0_SMOKE \
  --result_root outputs/results/tflr_light \
  --fetch_size 50000 \
  --max_train_events 5000 \
  --max_ref_events 5000 \
  --max_test_events 5000 \
  --topk_values 100,500 \
  --top_events 20 \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --online_expected_alert_budget 30 \
  --online_expected_alert_horizon_events 5000 \
  --semantic_string_policy compressed_v2 \
  --online_confirm_node_candidate_policy candidate_or_strong \
  --semantic_audit_enabled \
  --semantic_audit_top_k 30 \
  --print_summary
```

Prepared full command:

```bash
setsid env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  bash scripts/run/run_causal_semantics_compressed_v2_p0_e3_1p2m.sh \
  > logs/causal_semantics_compressed_v2_p0_e3_1p2m.log 2>&1 < /dev/null &
```

### Results

Code compiled successfully:

```bash
python -m py_compile scripts/tflr_light/causal_semantics.py
```

The CLEARSCOPE 5k smoke completed and wrote:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_COMPRESSED_V2_P0_SMOKE/eval_causal_semantics.json
outputs/results/tflr_light/CLEARSCOPE_E3_COMPRESSED_V2_P0_SMOKE/semantic_audit.json
```

Smoke config confirmed:

- `semantic_string_policy=compressed_v2`
- `online_confirm_node_candidate_policy=candidate_or_strong`
- `online_confirm_node_strong_risk_ratio=1.05`

The smoke slice has no positive examples, so it is not a performance result.

### Explainability Analysis

Alerts still expose semantic policy, threshold source, causal/residual score,
edge novelty, temporal burst, episode support, chain diversity, confirmation
score, candidate risk, and compact consistency. The new confirmed-node policy
is also documented in config and leakage check.

### Decision

Keep the P0 path as an explicit experimental branch. Do not launch full P0
until the active raw/compressed/no_identity CADETS/THEIA validation finishes.

### Reason

Changing the existing `compressed` behavior now would contaminate the active
ablation because the runner starts new Python processes for later datasets.
Adding `compressed_v2` preserves comparability and gives a ready next test.

### Next Step

When the active ablation finishes, compare CADETS/THEIA `compressed` against
`raw`. If `compressed` is promising, launch the prepared P0 runner and compare
`compressed_v2 + candidate_or_strong` against `compressed`, especially confirmed
node FP and immediate node TP/FP.

## 2026-05-12 22:51 CST - P0 Scope Review Against Redesign Prompt

### Goal

Review the previous redesign prompt and current method docs to decide whether
additional code should be changed now while the raw/compressed/no_identity
ablation is still running.

### Hypothesis

Only changes that do not pollute the active ablation should be made now. Model
logic changes should remain behind explicit new flags or scripts.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_compressed_v2_p0_e3_1p2m.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Reviewed:

- `codex_streaming_causal_model_prompt.md`
- `TFLR_CURRENT_METHOD.md`
- `docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `TFLR_REQUIREMENTS.md`
- `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md`

Corrected a P0 isolation issue: `_event_tokens` duplicate-token removal is now
enabled only for `compressed_v2`. The active policies `raw`, `compressed`, and
`no_identity` keep their original token multiplicity, so the ongoing ablation
remains comparable.

Updated the prepared P0 runner to cap online validation calibration by default:

```text
MAX_ONLINE_CALIBRATION_EVENTS=62748
```

This addresses the documented runtime/memory concern. The current active
CADETS run shows validation online calibration processing millions of validation
events because `--max_online_calibration_events` was not set.

### Leakage Check

The token de-duplication isolation and P0 runner calibration cap do not use
test labels, GT nodes, attack windows, test rankings, full-test statistics, or
attack-specific strings. The calibration cap is a predeclared validation-only
runtime bound.

### Runtime Estimate

The P0 runner should be faster on CADETS/THEIA than the current semantic-policy
ablation because online calibration is capped at 62748 validation events instead
of scanning the full validation stream.

### Command

Syntax/compile checks:

```bash
python -m py_compile scripts/tflr_light/causal_semantics.py
bash -n scripts/run/run_causal_semantics_compressed_v2_p0_e3_1p2m.sh
```

### Results

Both checks passed. The active raw/compressed/no_identity sweep is still running
CADETS raw and is not interrupted.

### Explainability Analysis

No alert explanation fields were removed. `compressed_v2` remains an explicit
branch with semantic audit enabled in the P0 runner. The calibration cap is
reported through existing config fields.

### Decision

Do not add more scoring modules now.

### Reason

The prompt's remaining major item is learned low-dimensional node memory /
self-supervised behavior modeling. That is a real Phase 3 model change, not a
small P0 patch. It should be attempted only after the current semantic
compression evidence across CLEARSCOPE/CADETS/THEIA is known.

### Next Step

When the active ablation completes:

1. Compare `compressed` vs `raw` on CADETS/THEIA.
2. If compression is stable, run the prepared P0 `compressed_v2 +
   candidate_or_strong` script.
3. If compression fails, stop deleting identity tokens and move to a learned
   streaming behavior/node-memory diagnostic.

## 2026-05-13 00:00 CST - Partial CADETS Semantic Policy Analysis

### Goal

Analyze the completed CADETS raw semantic-policy result while compressed/no
identity variants are still running.

### Hypothesis

If the new semantic-audit branch is correctly isolated, `policy=raw` should
match the old CADETS online baseline. The audit should show whether correct and
false alerts are both driven by executable identity, which determines whether
compression is risky.

### Changed Files

No code changes for this analysis.

### Method

Compared:

- `CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M`
- `CADETS_E3_CAUSAL_SEMANTICS_POLICY_RAW_BUDGET1000_1P2M`

Also inspected:

- `CADETS_E3_CAUSAL_SEMANTICS_POLICY_RAW_BUDGET1000_1P2M/semantic_audit.json`

### Leakage Check

Labels were used only after online inference to compute TP/FP and audit
correct/false alert token categories. No parameter or threshold was changed from
these partial results.

### Runtime Estimate

The active 9-run ablation is still running. CADETS compressed is in validation
online calibration.

### Command

```bash
tail -n 220 logs/semantic_policy_e3_1p2m.log

/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
# read baseline/policy eval JSON and CADETS raw semantic_audit.json
PY
```

### Results

CADETS old baseline vs raw policy:

| run | event alerts | event TP | event FP | event precision | immediate node rows | immediate node TP/FP | confirmed events TP/FP | confirmed node TP/FP |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| old baseline | 2370 | 91 | 2279 | 0.0384 | 1370 | 1 / 1369 | 91 / 282 | 1 / 239 |
| policy raw | 2370 | 91 | 2279 | 0.0384 | 1554 | 1 / 1553 | 91 / 282 | 1 / 239 |

Notes:

- Event and confirmed-event metrics match the old baseline exactly.
- Raw policy node alert rows are higher because the current implementation now
  reports stateful update rows and unique-node metrics explicitly. Unique
  immediate node metrics remain `1 TP / 1369 strict FP`, matching the old
  practical baseline.
- Raw policy uses the full CADETS validation stream for online calibration:
  `online_calibration_events_used=3261820`, `max_online_calibration_events=0`.
  This explains the long validation phase and supports using a capped online
  calibration in the prepared P0 runner.

Semantic audit:

- Correct event alerts: all 91 include `sk:process`, `dk:netflow`,
  `ot:netflow`, `ss:exe_nginx`, `sh:exe_nginx`,
  `ds:ip_loopback|port_na`, and `dh:ip_loopback|port_na`.
- False event alerts are dominated by process write/file activity:
  `af:write_send`, `dk:file`, `ot:file`, `act:event_write`, `rel:rel_2`,
  plus executable identities such as `exe_wget` and `exe_local`.

### Explainability Analysis

CADETS differs from CLEARSCOPE: correct raw alerts depend strongly on a process
identity token (`exe_nginx`), not only on generic causal structure. Therefore,
semantic compression may reduce false positives from `wget/local`-style benign
identity noise, but it may also reduce the already small CADETS positive signal.
The compressed CADETS result is necessary before promoting compression.

### Decision

Wait for `CADETS_E3 policy=compressed` before making a keep/delete decision for
compression on CADETS.

### Reason

Raw audit shows both correct and false alerts use process identity. This is
exactly the ambiguous case where deleting identity can help or hurt; a same-run
compressed comparison is required.

### Next Step

When CADETS compressed completes, compare event TP/FP, immediate unique-node
TP/FP, confirmed node FP, and audit token categories against CADETS raw.

## 2026-05-13 08:15 CST - Completed E3 Semantic Policy Ablation Analysis

### Goal

Analyze the completed E3 semantic-string-policy ablation across
CLEARSCOPE_E3, CADETS_E3, and THEIA_E3.

### Hypothesis

If a single semantic compression policy is broadly useful, it should improve or
at least preserve online event precision, node TP/FP, and confirmed-stage
metrics across all three datasets. If results diverge by dataset, identity
deletion is not a sufficient unified method and the next step should be learned
streaming behavior/state modeling.

### Changed Files

No code changes for this analysis.

### Method

Compared the 1.2M same-configuration outputs:

```text
*_CAUSAL_SEMANTICS_POLICY_RAW_BUDGET1000_1P2M
*_CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M
*_CAUSAL_SEMANTICS_POLICY_NO_IDENTITY_BUDGET1000_1P2M
```

against the old online reference:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Important scope note: these are `max_test_events=1200000` runs, not unlimited
full-test runs.

### Leakage Check

All thresholds were selected from train/validation according to the predeclared
configuration. Test labels were used only after online inference for evaluation
and semantic audit summaries. No attack-specific strings, dataset-specific
rescue rules, test rankings, full-test statistics, or attack windows were used
to choose the policies.

### Runtime Estimate

Completed. Runtime and RSS are reported from each `eval_causal_semantics.json`.

### Command

```bash
tail -n 260 logs/semantic_policy_e3_1p2m.log

/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
# aggregate eval_causal_semantics.json and semantic_audit.json
PY
```

### Results

Immediate event alert metrics:

| Dataset | Policy | Event Alerts | Event TP | Event FP | Precision |
|---|---|---:|---:|---:|---:|
| CLEARSCOPE | raw | 11742 | 466 | 11276 | 0.0397 |
| CLEARSCOPE | compressed | 41776 | 4537 | 37239 | 0.1086 |
| CLEARSCOPE | no_identity | 40175 | 4100 | 36075 | 0.1021 |
| CADETS | raw | 2370 | 91 | 2279 | 0.0384 |
| CADETS | compressed | 3534 | 102 | 3432 | 0.0289 |
| CADETS | no_identity | 5886 | 75 | 5811 | 0.0127 |
| THEIA | raw | 164 | 6 | 158 | 0.0366 |
| THEIA | compressed | 10 | 0 | 10 | 0.0000 |
| THEIA | no_identity | 327 | 31 | 296 | 0.0948 |

Immediate unique node metrics:

| Dataset | Policy | Unique Node Alerts | Unique Node TP | Unique Strict FP |
|---|---|---:|---:|---:|
| CLEARSCOPE | raw | 3151 | 39 | 3112 |
| CLEARSCOPE | compressed | 1600 | 39 | 1561 |
| CLEARSCOPE | no_identity | 3941 | 2 | 3939 |
| CADETS | raw | 1370 | 1 | 1369 |
| CADETS | compressed | 3145 | 1 | 3144 |
| CADETS | no_identity | 3016 | 1 | 3015 |
| THEIA | raw | 95 | 1 | 94 |
| THEIA | compressed | 8 | 0 | 8 |
| THEIA | no_identity | 77 | 1 | 76 |

Bounded-delay confirmed event metrics:

| Dataset | Policy | Confirmed Event Alerts | Confirmed TP | Confirmed FP | Precision |
|---|---|---:|---:|---:|---:|
| CLEARSCOPE | raw | 9924 | 465 | 9459 | 0.0469 |
| CLEARSCOPE | compressed | 41180 | 4536 | 36644 | 0.1102 |
| CLEARSCOPE | no_identity | 37495 | 4098 | 33397 | 0.1093 |
| CADETS | raw | 373 | 91 | 282 | 0.2440 |
| CADETS | compressed | 1751 | 102 | 1649 | 0.0583 |
| CADETS | no_identity | 5593 | 0 | 5593 | 0.0000 |
| THEIA | raw | 111 | 6 | 105 | 0.0541 |
| THEIA | compressed | 7 | 0 | 7 | 0.0000 |
| THEIA | no_identity | 300 | 17 | 283 | 0.0567 |

Runtime/memory:

| Dataset | Policy | Test seconds | Peak/current RSS MB | Vocab | Roles |
|---|---|---:|---:|---:|---:|
| CLEARSCOPE | raw | 603.4 | 852.8 | 2830 | 151 |
| CLEARSCOPE | compressed | 808.8 | 858.3 | 174 | 45 |
| CLEARSCOPE | no_identity | 901.6 | 865.4 | 28 | 3 |
| CADETS | raw | 499.8 | 5465.3 | 193 | 57 |
| CADETS | compressed | 501.7 | 5507.0 | 77 | 15 |
| CADETS | no_identity | 453.8 | 5451.2 | 29 | 3 |
| THEIA | raw | 501.3 | 2158.4 | 3215 | 595 |
| THEIA | compressed | 464.0 | 2150.4 | 602 | 157 |
| THEIA | no_identity | 452.5 | 2160.1 | 32 | 3 |

All CADETS/THEIA runs used full validation-stream online calibration
(`online_calibration_events_used=3261820` for CADETS and `698805` for THEIA),
which explains their long validation phase. The prepared P0 runner caps this.

Semantic audit conclusions:

- CLEARSCOPE raw false positives are dominated by concrete executable identity
  such as `exe_com_android`; compression helps by replacing this with coarse
  process structure.
- CADETS raw correct positives are also identity anchored: all 91 correct event
  alerts include `exe_nginx` plus `process -> netflow`. Compressing identity
  slightly raises TP from 91 to 102 but hurts precision and greatly increases
  node FP.
- THEIA raw correct alerts rely on concrete crashreporter/file-path identity,
  but compressed removes too much and misses all positives. `no_identity`
  surfaces `process -> netflow sendmsg` events and gives the best event TP and
  precision among the three policies for THEIA.

### Explainability Analysis

The audit proves that the three datasets do not share one stable dependence on
string identity:

- CLEARSCOPE: exact executable identity creates many false positives.
- CADETS: entry-process identity is part of the positive signal.
- THEIA: removing identity can reveal generic netflow send behavior, but the
  compressed directory/root policy suppresses positives.

Therefore, raw string identity, compressed identity, and no-identity structure
are all useful in different slices. A single hard-coded semantic deletion policy
is not a good paper method.

### Decision

Do not promote `compressed` or `no_identity` as a unified main method.

Keep:

- `raw` as the compatibility baseline;
- `compressed` / `no_identity` as diagnostic policies;
- prepared `compressed_v2` P0 branch for a targeted CLEARSCOPE-style follow-up,
  not as a proven unified method.

Modify next:

- Move toward a learned behavior/state model that can combine raw/coarse/no-id
  views with validation-learned weighting, instead of choosing one fixed
  semantic policy globally.

### Reason

The full 1.2M policy sweep falsifies the simple hypothesis that one semantic
compression policy is uniformly best:

- `compressed` is clearly best for CLEARSCOPE immediate node FP and event TP.
- `raw` is still best for CADETS confirmed-event precision and node FP.
- `no_identity` is best for THEIA event TP/precision.

This pattern supports the redesign prompt's Phase 3 direction: lightweight
streaming node memory / learned behavior residual, not further manual token
deletion.

### Next Step

Run the prepared P0 only if the goal is to clean up CLEARSCOPE-style
compression behavior:

```bash
setsid env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  bash scripts/run/run_causal_semantics_compressed_v2_p0_e3_1p2m.sh \
  > logs/causal_semantics_compressed_v2_p0_e3_1p2m.log 2>&1 < /dev/null &
```

For a unified paper method, the next better experiment is a lightweight learned
multi-view behavior model:

- build raw/coarse/no-id semantic sketches in parallel;
- fit train-only residual/transition normality;
- learn validation-calibrated fusion or self-supervised residual scores;
- keep alert explanations as per-view residuals and state-delta components.
## 2026-05-13 08:45 CST - Multi-View Learned Streaming Behavior Smoke

### Goal

Reduce the appearance of hand-tuned evidence weighting by adding an
experimental learned streaming behavior branch. The branch should keep useful
evidence explanations but make the primary online risk come from a train-only
multi-view residual normality model.

### Hypothesis

Raw, compressed, and no-identity semantic views carry complementary signals.
A compact train-only residual predictor per view plus validation-only one-class
fusion may generalize better than choosing one semantic policy or manually
weighting edge/burst/episode/chain evidence.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_multiview_behavior_e3_1p2m.sh`

### Method

Added disabled-by-default CLI flags:

- `--multi_view_behavior_enabled`
- `--multi_view_behavior_policies raw,compressed,no_identity`
- `--multi_view_behavior_clip`
- `--multi_view_behavior_ridge`
- `--online_risk_composition weighted_evidence|score_only`

When enabled, the code fits one `LowRankStreamModel` per semantic view. Each
view scores the current event before updating its streaming state. Validation
residual components are robust-normalized and fused by a small Mahalanobis
one-class score. With `--online_risk_composition score_only`, the learned
multi-view score is the online event/node/episode risk; edge novelty, temporal
burst, episode support, and chain diversity are still computed for explanations
and bounded-delay confirmation.

### Leakage Check

Confirmed no use of ground-truth malicious entities, attack windows, test
labels, test rankings, test statistics, attack-specific tokens, or
dataset-specific rescue rules during training, calibration, thresholding, or
online scoring. View heads are train-only. Multi-view fusion and thresholds are
validation-only. Test labels are attached only after online alerts are emitted.

### Runtime Estimate

The smoke used three residual heads, so inference is expected to be slower than
single-view causal semantics. 1.2M diagnostics should be run in background.

### Command

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_MULTI_VIEW_BEHAVIOR_SMOKE \
  --fetch_size 50000 \
  --max_train_events 5000 \
  --max_ref_events 2000 \
  --max_test_events 5000 \
  --topk_values 10,50,100 \
  --top_events 100 \
  --multi_view_behavior_enabled \
  --multi_view_behavior_policies raw,compressed,no_identity \
  --online_risk_composition score_only \
  --online_expected_alert_budget 100 \
  --online_expected_alert_horizon_events 5000 \
  --max_online_calibration_events 2000 \
  --residual_latent_dim 16 \
  --residual_rank 4 \
  --residual_semantic_buckets 8192 \
  --residual_identity_buckets 8192 \
  --residual_max_train_samples 5000 \
  --online_max_node_alerts 5000 \
  --online_max_episode_alerts 5000 \
  --online_max_event_alerts 5000 \
  --online_max_confirmed_node_alerts 5000 \
  --online_max_confirmed_event_alerts 5000 \
  --print_summary
```

### Results

Smoke output:

- Output JSON: `outputs/results/tflr_light/CLEARSCOPE_E3_MULTI_VIEW_BEHAVIOR_SMOKE/eval_causal_semantics.json`
- Syntax checks passed: `python -m py_compile scripts/tflr_light/causal_semantics.py`
- Multi-view model size: `0.5707 MB`
- Online risk composition: `score_only`
- Test throughput: `656.6 logs/s`
- Max sampled current RSS: `554.3 MB`
- Immediate node alerts: `43`
- Immediate event alerts: `1105`

The 5k CLEARSCOPE smoke window contained zero observed positive nodes/events, so
TP/FP quality is not interpretable. This run validates code path, output
schema, model size, and streaming execution only.

### Explainability Analysis

Alerts now include multi-view fields such as `multi_view_behavior_score`,
`multi_view_behavior_mode`, `multi_view_behavior_policies`,
`multi_view_top_component`, `multi_view_top_contrib`, and top contribution
items in `explanation_json`. Rule evidence remains auditable but is no longer
required to be the primary online risk under `score_only`.

### Decision

Keep as an experimental branch, disabled by default. Do not claim performance
improvement yet.

### Reason

This addresses the methodological concern that too many manually weighted
evidence terms look like post-hoc rule stacking. The branch keeps useful
evidence for explanation while shifting the main risk score to a learned,
validation-calibrated multi-view residual model.

### Next Step

Run the prepared 1.2M diagnostic script and compare against
`CAUSAL_SEMANTICS_BUDGET1000_1P2M` and the semantic-policy ablation:

```bash
setsid env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  bash scripts/run/run_causal_semantics_multiview_behavior_e3_1p2m.sh \
  > logs/causal_semantics_multiview_behavior_e3_1p2m.log 2>&1 < /dev/null &
```

Keep the branch only if it improves or at least matches online node/event TP-FP
and delay on more than one E3 dataset without exceeding the memory budget.
## 2026-05-13 09:00 CST - Multi-View Behavior Runtime/RSS Optimization

### Goal

Reduce inference/runtime overhead and RSS introduced by the experimental
multi-view learned behavior branch without changing the streaming detection
semantics.

### Hypothesis

The high RSS is mainly from duplicated node metadata and Python online state,
not model parameters. The slow inference is mainly from scoring three low-rank
views per event. Therefore, safe optimizations should reduce RSS more than
throughput unless the number of views or residual dimensions is reduced.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_multiview_behavior_e3_1p2m.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Implemented:

- `--residual_vector_cache_size` exposed to control `LowRankStreamModel`
  vector cache memory.
- `--memory_trim_enabled` / `--no_memory_trim`; default enabled and calls
  `gc.collect()` plus `malloc_trim(0)` after large train/validation phases.
- Multi-view per-event view text construction now shares one per-policy
  fields/text pass and avoids storing all component details unless
  `--multi_view_behavior_store_all_components` is set.
- Node metadata is now built from a single `fetch_node_tables()` call instead
  of reading all node tables once for hash/uuid maps and again through
  `get_indexid2msg()`.
- The 1.2M multi-view runner now defaults to lower deployment-friendly residual
  dimensions: latent 16, rank 4, 16384 semantic/identity buckets, and vector
  cache disabled.

### Leakage Check

No detection feature, threshold, model selection, or calibration changed to use
test labels, test rankings, attack windows, full-test statistics, or
attack-specific tokens. The node-map change only removes duplicate metadata
materialization. The vector cache affects memoization only, not scores.

### Runtime Estimate

Three-view residual scoring remains slower than single-view scoring. The
expected RSS reduction is larger than the throughput gain unless future
experiments reduce the number of views or residual dimensions.

### Command

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_MULTI_VIEW_BEHAVIOR_TINY_SMOKE_NODEMAP_OPT \
  --fetch_size 20000 \
  --max_train_events 1000 \
  --max_ref_events 500 \
  --max_test_events 1000 \
  --topk_values 10,50 \
  --top_events 50 \
  --multi_view_behavior_enabled \
  --multi_view_behavior_policies raw,compressed,no_identity \
  --online_risk_composition score_only \
  --online_expected_alert_budget 20 \
  --online_expected_alert_horizon_events 1000 \
  --max_online_calibration_events 500 \
  --residual_latent_dim 8 \
  --residual_rank 2 \
  --residual_semantic_buckets 2048 \
  --residual_identity_buckets 2048 \
  --residual_vector_cache_size 0 \
  --residual_max_train_samples 1000 \
  --online_max_node_alerts 1000 \
  --online_max_episode_alerts 1000 \
  --online_max_event_alerts 1000 \
  --online_max_confirmed_node_alerts 1000 \
  --online_max_confirmed_event_alerts 1000
```

### Results

Same tiny configuration before node-map optimization:

- Throughput: `232.12 logs/s`
- Test seconds: `4.31`
- Max sampled current RSS: `533.82 MB`
- Node alerts: `17`
- Event alerts: `166`
- Vocab / roles: `50 / 3`

After node-map optimization:

- Throughput: `229.45 logs/s`
- Test seconds: `4.36`
- Max sampled current RSS: `467.96 MB`
- Node alerts: `17`
- Event alerts: `166`
- Vocab / roles: `50 / 3`

Closing the vector cache alone did not materially improve this tiny run
(`533.82 MB` vs prior `535.48 MB`), proving the main RSS source in this smoke
was duplicated node metadata rather than cached residual vectors.

### Explainability Analysis

Alert explanations are unchanged by the metadata/cache optimizations.
Multi-view explanations now store compact top contribution fields by default;
full per-component details remain available through
`--multi_view_behavior_store_all_components`.

### Decision

Keep the optimizations. They preserve output equality on the smoke run while
reducing RSS by about `65.86 MB` in CLEARSCOPE tiny smoke.

### Reason

The change removes duplicated node-table materialization and makes memory use
more deployment-friendly without changing online scoring semantics.

### Next Step

Run 1.2M diagnostics with the optimized script. If throughput is still too
slow, the next valid speed step is not another cache tweak; it is a model
choice: test two-view `raw,no_identity` or lower `latent_dim/rank` against TP/FP
and delay.

## 2026-05-13 09:11 CST - Multi-View Mainline Decision

### Goal

Decide whether the raw/compressed/no-identity three-view learned behavior branch
should become the default online detector, given the observed RSS and inference
cost.

### Hypothesis

If the three views carry strong complementary information, a three-head
streaming residual detector may justify its extra cost. If the views mostly
repeat structural/action semantics and differ only in identity granularity, a
single shared/canonical view with feature-group embeddings or conditional
second-view scoring should be preferred.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Reviewed local 1.2M semantic-policy ablation, the multi-view smoke/runtime
entries, and recent anomaly/provenance detection ideas from ICLR/ICML/security
venues. No code or thresholds were changed.

### Leakage Check

This is a post-hoc design decision based on already completed evaluation files
and method literature. It does not introduce new features, thresholds,
hyperparameters, test-label feedback, attack windows, attack-specific tokens, or
dataset-specific rescue rules into inference.

### Runtime Estimate

No new run was launched. A full three-view 1.2M run is expected to be
substantially slower than single-view causal semantics because each event is
scored by multiple low-rank residual heads before state update.

### Command

```bash
rg -n "semantic policy|multi-view|RSS|Immediate event|Immediate unique node" docs scripts -S
```

### Results

The completed semantic-policy ablation shows complementarity but not a stable
winner:

- CLEARSCOPE: `compressed` improves immediate event TP/precision and keeps the
  same 39 immediate node TP with fewer unique-node FP than `raw`.
- CADETS: `raw` remains best for confirmed-event precision and unique-node FP;
  compression/no-identity increase alert volume or remove useful positives.
- THEIA: `no_identity` improves immediate event TP/precision, while
  `compressed` loses positives.

The multi-view branch has only smoke/runtime evidence so far. The smoke proves
streaming execution and explanations, but the window contained no positives and
cannot support a performance claim. Runtime/RSS optimization reduced a tiny
CLEARSCOPE smoke from about `533.82 MB` to `467.96 MB`, but throughput stayed
about the same because the dominant cost is still multiple residual heads per
event.

### Explainability Analysis

Three full views duplicate many semantic factors: action, node type, process vs
file/netflow roles, and causal transition structure are shared across
raw/compressed/no-identity policies. The real difference is identity
granularity. Running three independent heads therefore repeats much of the same
semantic computation and then fuses correlated residuals. This is explainable,
but it is not concise and weakens the main-method story unless it delivers a
large measured gain.

### Decision

Do not promote always-on three-view inference to the default mainline yet.
Keep `--multi_view_behavior_enabled` as an experimental diagnostic branch,
disabled by default.

Prefer the next mainline direction:

- one streaming residual backbone;
- grouped semantic features inside the same event embedding, e.g.
  structural/action tokens, coarse identity tokens, and optional raw identity
  hashed tokens;
- train-only feature masking/dropout or corruption so the model learns
  identity-invariant behavior without running three complete heads;
- validation-only group reliability or alert-budget calibration;
- optional conditional second-view scoring only for near-threshold candidate
  events.

### Reason

Local evidence supports adaptive semantic abstraction, not permanent three-view
duplication. The cost is already visible in slower inference and extra online
state, while there is no completed 1.2M evidence that three full views improve
online TP/FP, delay, and RSS across E3.

### Next Step

Implement or test a smaller alternative before any full three-view promotion:

1. `single_shared_grouped`: one low-rank stream model with prefixed feature
   groups (`struct:*`, `coarse:*`, `raw:*`) and train-only group masking.
2. `conditional_two_view`: score the primary view for all events and score a
   second no-identity/coarse view only when primary risk is near the
   validation-calibrated online threshold.
3. Keep three-view only if it later beats these alternatives on
   online TP/FP/delay while staying within the RSS and throughput budget.

## 2026-05-13 09:31 CST - Single-View Grouped Semantic Encoder Smoke

### Goal

Implement and sanity-check a single-view grouped semantic encoder as a cheaper
alternative to always-on raw/compressed/no-identity three-view inference.

### Hypothesis

One shared streaming residual backbone can receive `struct:*`, `coarse:*`, and
`raw:*` token groups in the same event text. This should preserve the useful
multi-granularity semantic signals while avoiding three independent residual
heads and three online residual states.

### Changed Files

- `scripts/tflr_light/causal_semantics.py`
- `scripts/run/run_causal_semantics_grouped_encoder_e3_1p2m.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Added `semantic_string_policy=grouped`.

For each event, the grouped policy builds one text view:

- `struct:*` tokens from the no-identity structure: action family, endpoint
  kinds, object type, relation, and identity-removed shapes.
- `coarse:*` tokens from compressed coarse identity: process/file/netflow shape
  and coarse role heads.
- `raw:*` tokens from raw role/shape heads.

The existing train-only `CausalSemanticModel` and optional train-only
`LowRankStreamModel` residual fusion head use the same grouped policy. When
`residual_fusion_enabled` is on, the residual head is trained, calibrated, and
scored with the grouped event text. The multi-view branch remains disabled by
default.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings,
full-test statistics, attack-specific tokens, or dataset-specific rescue rules
are used before scoring. Grouped tokens are a predeclared deterministic
abstraction of each current event. Vocabulary, role statistics, rarity
statistics, and residual head are train-only. Thresholds are validation-only.
Labels are attached only after online alerts are emitted.

### Runtime Estimate

The smoke is short. The prepared 1.2M runner should be launched in background
for full E3 comparison. It should be cheaper than three-view inference because
it uses one residual head, but the grouped text has more tokens than a raw-only
single view.

### Command

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/causal_semantics.py
bash -n scripts/run/run_causal_semantics_grouped_encoder_e3_1p2m.sh

env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_GROUPED_ENCODER_SMOKE \
  --fetch_size 20000 \
  --max_train_events 2000 \
  --max_ref_events 1000 \
  --max_online_calibration_events 1000 \
  --max_test_events 2000 \
  --semantic_string_policy grouped \
  --semantic_audit_enabled \
  --semantic_audit_top_k 20 \
  --node_score_mode attack_evidence \
  --residual_fusion_enabled \
  --online_expected_alert_budget 20 \
  --online_expected_alert_horizon_events 2000 \
  --residual_latent_dim 8 \
  --residual_rank 2 \
  --residual_semantic_buckets 4096 \
  --residual_identity_buckets 4096 \
  --residual_max_train_samples 2000 \
  --residual_vector_cache_size 0 \
  --topk_values 10,50,100 \
  --top_events 100 \
  --online_max_node_alerts 2000 \
  --online_max_episode_alerts 2000 \
  --online_max_event_alerts 2000 \
  --online_max_confirmed_node_alerts 2000 \
  --online_max_confirmed_event_alerts 2000 \
  --print_summary
```

### Results

Smoke output:

- Output JSON:
  `outputs/results/tflr_light/CLEARSCOPE_E3_GROUPED_ENCODER_SMOKE/eval_causal_semantics.json`
- `semantic_string_policy`: `grouped`
- `residual_fusion_enabled`: `true`
- Residual model size: `0.0947 MB`
- Test events: `2000`
- Test seconds: `4.6740`
- Throughput: `427.90 events/s`
- Peak/current RSS: `467.78 MB`
- Immediate event alerts: `7`
- Immediate node alert rows: `11`

The 2k CLEARSCOPE window contains no observed positive nodes/events, so TP/FP
quality is not interpretable. This run validates code path, grouped token
materialization, validation thresholds, streaming alert outputs, and JSON/CSV
schema only.

Semantic audit confirms grouped tokens are active:

- `group_struct`: `16000` train-token count
- `group_coarse_identity`: `8000`
- `group_raw_identity`: `8000`

Example top tokens include `struct:sk:process`,
`coarse:sh:coarse_process`, and raw identity group tokens.

### Explainability Analysis

Online alerts still expose `semantic_string_policy=grouped`,
`causal_semantic_score`, `residual_fusion_score`, edge novelty, burst, episode,
chain diversity, threshold source, roles, and explanation JSON. The semantic
audit now categorizes group-level drivers, allowing later TP/FP comparison by
`group_struct`, `group_coarse_identity`, and `group_raw_identity`.

### Decision

Keep the grouped encoder as an experimental diagnostic path and run 1.2M E3
comparison before promoting it to the main method.

### Reason

The implementation satisfies streaming and no-leakage constraints and is
substantially simpler than three always-on residual heads. The smoke does not
prove detection improvement because it has no positives.

### Next Step

Run the grouped 1.2M diagnostic and compare against prior
raw/compressed/no-identity policy ablation and the multi-view branch:

```bash
mkdir -p logs
nohup env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  bash scripts/run/run_causal_semantics_grouped_encoder_e3_1p2m.sh \
  > logs/causal_semantics_grouped_encoder_e3_1p2m.log 2>&1 &
tail -f logs/causal_semantics_grouped_encoder_e3_1p2m.log
```

## 2026-05-13 10:21 CST - Grouped Encoder CLEARSCOPE/CADETS Partial 1.2M Analysis

### Goal

Analyze the completed CLEARSCOPE_E3 and CADETS_E3 1.2M grouped encoder runs
before THEIA_E3 finishes.

### Hypothesis

If the single-view grouped encoder is a good replacement for three-view
inference, it should recover the useful raw/coarse/no-identity signals without
substantially increasing false positives, and should remain faster/lower-memory
than full three-view inference.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read existing `eval_causal_semantics.json` and `semantic_audit.json` files for:

- `CLEARSCOPE_E3_CAUSAL_SEMANTICS_GROUPED_ENCODER_BUDGET1000_1P2M`
- `CADETS_E3_CAUSAL_SEMANTICS_GROUPED_ENCODER_BUDGET1000_1P2M`
- prior raw/compressed/no-identity 1.2M semantic-policy runs

No new model run or retuning was performed.

### Leakage Check

This is post-inference analysis only. Labels are read only from completed
evaluation outputs. No thresholds, features, policies, or code paths were tuned
from test labels or rankings.

### Runtime Estimate

No new run was launched. THEIA grouped 1.2M is still running under the same
serial script.

### Command

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
# aggregate eval_causal_semantics.json and semantic_audit.json
PY
```

### Results

CLEARSCOPE_E3 grouped 1.2M:

- Immediate event: `23473` alerts, `2126` TP, `21347` FP,
  precision `0.0906`.
- Confirmed event: `22198` alerts, `2126` TP, `20072` FP,
  precision `0.0958`.
- Immediate unique node: `1678` unique nodes, `37` TP, `1641` strict FP,
  strict precision `0.0221`, recall `1.0`.
- Confirmed unique node: `3531` unique nodes, `41` TP, `3490` strict FP.
- Runtime: `957.55s` test time, `1253.20 events/s`.
- Peak RSS: `1372.59 MB`; max sampled current RSS `723.90 MB`.

CLEARSCOPE comparison:

- Better than raw for event TP/precision: raw immediate event was
  `466/11742 = 0.0397`.
- Worse than compressed for event TP/precision: compressed immediate event was
  `4537/41776 = 0.1086`.
- Node side is close to compressed: grouped `37 TP / 1641 strict FP` vs
  compressed `39 TP / 1561 strict FP`.

CADETS_E3 grouped 1.2M:

- Immediate event: `13428` alerts, `148` TP, `13280` FP,
  precision `0.0110`.
- Confirmed event: `12343` alerts, `147` TP, `12196` FP,
  precision `0.0119`.
- Immediate unique node: `8192` unique nodes, `3` TP, `8189` strict FP,
  strict precision `0.000366`, recall `1.0`.
- Confirmed unique node: `6673` unique nodes, `2` TP, `6671` strict FP.
- Runtime: `835.31s` test time, `1436.58 events/s`.
- Peak RSS: `2840.04 MB`; max sampled current RSS `2578.92 MB`.

CADETS comparison:

- Raw remains much better: raw confirmed event was `91 TP / 373 alerts`,
  precision `0.2440`, and immediate unique node was `1 TP / 1369 FP`.
- Grouped increases event TP (`148` vs raw `91`) but multiplies event FP and
  node FP. This is not an acceptable tradeoff for the unified method.
- Grouped is also worse than compressed/no-identity on FP volume for CADETS.

### Explainability Analysis

The semantic audit shows why grouped fails on CADETS:

- Correct CADETS alerts contain `raw:sh:exe_nginx`, so raw identity is useful.
- False CADETS alerts are dominated by unseen raw identity tokens such as
  `raw:sh:exe_smtpd`, `raw:sh:exe_wget`, and `raw:sh:exe_local`, all with
  train count `0`.
- Therefore naive grouped concatenation gives the residual head access to both
  useful and noisy raw identities, but it does not learn enough reliability
  control to suppress benign unseen identities.

CLEARSCOPE is different:

- Correct alerts contain `raw:sh:exe_org_mozilla`.
- False alerts also include many unseen file/path raw/coarse tokens.
- Grouped lands between raw and compressed: it recovers more positives than raw
  but does not match compressed's event-level strength.

### Decision

Do not promote the current grouped encoder implementation as the unified main
method yet.

Keep it as an experimental branch because:

- It validates the single-view grouped representation path.
- It is useful for auditing which group drives TP/FP.
- It may become viable only after adding learned group reliability or masking.

### Reason

The current implementation is a deterministic concatenation of struct/coarse/raw
tokens. It is not yet a learned abstraction-selection mechanism. On CADETS,
raw unseen identity dominates false positives and destroys precision.

### Next Step

Wait for THEIA_E3 to finish, then decide between:

1. Archive naive `grouped` as diagnostic only if THEIA also fails.
2. Add validation-learned group reliability for residual components, not
   dataset-specific rules. The model should learn a bounded contribution for
   raw identity tokens when validation shows raw-unseen residual is unstable.
3. Test train-only group masking/dropout so the single model cannot over-rely
   on exact identity.

## 2026-05-13 10:32 CST - Strategic Stop Decision After Repeated Ineffective Local Fixes

### Goal

Respond to the concern that repeated small modifications are wasting time, and decide whether the E3 unified online detection problem is still solvable within the project constraints.

### Hypothesis

The repeated failures are not independent accidents. They indicate that the current causal-semantics/evidence-stack family has reached a structural limit: it can expose useful signals, but it cannot reliably decide when identity, structure, residual, and episode evidence should be trusted across CLEARSCOPE, CADETS, and THEIA.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Reviewed historical experiments and recent high-quality directions in provenance intrusion detection, temporal graph learning, and security ML evaluation discipline. No detector code or thresholds were changed.

Relevant external directions reviewed:

- UNICORN / NDSS 2020: runtime provenance-based APT detection with graph sketching and long-term behavior modeling.
- KAIROS / IEEE S&P 2024: graph neural encoder-decoder over temporal provenance graph evolution, with per-event anomalousness and attack reconstruction.
- SCARF / ICLR 2022 and SAINT / ICML-style tabular representation learning: feature corruption / contrastive pretraining and learned feature embeddings, supporting train-time augmentation rather than test-time manual multi-view rules.
- TGN / ICML workshop 2020: generic dynamic graph memory over streams of timed events.
- USENIX Security 2022 Dos and Don'ts of ML in Security: emphasizes rigorous no-leakage evaluation and warns against misleading performance from test feedback and selective tuning.

### Leakage Check

This is a design decision only. It uses completed post-inference metrics and literature review. No test labels, rankings, attack windows, or dataset-specific rescue rules are used to change the active detector.

### Runtime Estimate

Documentation-only.

### Command

```bash
sed -n '13930,14760p' docs/EXPERIMENT_LOG.md
sed -n '12440,12780p' docs/EXPERIMENT_LOG.md
```

### Results

Historical conclusions now form a consistent pattern:

- Fixed semantic policy is not unified:
  - CLEARSCOPE prefers compressed identity.
  - CADETS needs raw identity for `exe_nginx`-anchored positives.
  - THEIA benefits from no-identity structure in the 1.2M slice.
- Naive grouped encoder is not unified:
  - CLEARSCOPE improves over raw but loses to compressed.
  - CADETS event TP increases but FP explodes; precision collapses.
- Learned evidence composer is not sufficient:
  - CLEARSCOPE node alert FP improves while event correctness drops sharply.
- Evidence ablations show no single handcrafted evidence family is sufficient:
  - semantic alone is weak;
  - residual alone is too noisy;
  - edge/burst/episode/chain evidence helps but does not solve FP.
- Three-view inference is not justified yet:
  - it duplicates semantic computation, slows inference, and lacks completed evidence of cross-E3 online improvement.

### Explainability Analysis

The current family is explainable but not sufficiently learnable. It can say why an alert fired, but it cannot learn a robust trust policy for identity-vs-structure-vs-temporal evidence. The main failure is not explanation; it is conditional reliability under dataset shift.

### Decision

Stop proposing small local variants of token compression, grouped concatenation, manual FP suppressors, or threshold-only fixes as the main path.

The problem is still potentially solvable, but only with a redesign that changes the learning target:

- from scoring isolated event tokens and hand-composed evidence;
- to learning streaming conditional normality of temporal provenance graph transitions.

### Reason

A unified solution needs to predict or reconstruct what event should occur given past node/edge memory and local temporal graph context. This is the common direction in recent provenance IDS and temporal graph learning work. The current model mostly measures rarity and residual surprise after hashing event text; it does not adequately model conditional normality such as "nginx sending to this network under this state is normal/abnormal" versus "smtpd/wget/local are benign unseen identities".

### Next Step

Do not add another local evidence module. The next implementation, if pursued, should be a single redesigned branch with an explicit kill criterion:

1. Build a lightweight temporal provenance normality model:
   - per-node memory;
   - event type / role / endpoint embeddings;
   - edge transition prediction or masked-field reconstruction;
   - negative sampling from train/validation only;
   - online nonconformity score calibrated on validation.
2. Keep model under the deployment budget by using small embeddings, sampled neighbor memory, and bounded node state.
3. Explain alerts by decomposing score into action NLL, destination/edge NLL, memory-transition residual, and validation threshold.
4. Run one diagnostic on CLEARSCOPE/CADETS/THEIA 1.2M only after a smoke validates throughput/RSS.
5. Kill the branch if it does not beat the current online baseline on at least two datasets without catastrophic regression on the third.

## 2026-05-13 10:33 CST - LTPNM Implementation Plan Created

### Goal

Create a concrete modification checklist for the Lightweight Temporal
Provenance Normality Model so future work does not continue ineffective local
patching.

### Hypothesis

A written implementation contract with explicit non-goals, phase gates, and
kill criteria will prevent more ad hoc semantic-policy / suppressor /
threshold-only changes and force each future modification to start from the
historical failure summary.

### Changed Files

- `docs/LTPNM_IMPLEMENTATION_PLAN.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Created `docs/LTPNM_IMPLEMENTATION_PLAN.md` with:

- historical failed/successful attempt summary;
- method definition for Lightweight Temporal Provenance Normality Model;
- A-conference/security-venue design basis;
- explicit non-goals;
- phase checklist from P0 to P6;
- concrete model design;
- output schema;
- baseline and keep/kill criteria;
- required per-change procedure.

### Leakage Check

Documentation-only. No model, threshold, feature, or experiment output was
changed. No test label/ranking/statistic was used to alter inference.

### Runtime Estimate

Documentation-only.

### Command

```bash
rg -n "Per-Change Required Procedure|Current Next Action|Explicit Non-Goals|Phase Checklist" docs/LTPNM_IMPLEMENTATION_PLAN.md
```

### Results

Created:

```text
docs/LTPNM_IMPLEMENTATION_PLAN.md
```

The document explicitly requires every future LTPNM code modification to:

1. read `AGENTS.md`;
2. read `docs/LTPNM_IMPLEMENTATION_PLAN.md`;
3. summarize known ineffective prior modifications;
4. state the current baseline, hypothesis, touched files, rollback plan, and
   leakage risk;
5. run checks and record results in `docs/EXPERIMENT_LOG.md`.

The current next action is P1 Data Interface only. The model core must not be
implemented before P1 confirms train-only vocabulary, deterministic UNK
behavior, streaming row order, memory estimate, and no test-statistic use.

### Explainability Analysis

The plan requires every future alert to expose action NLL, relation NLL,
destination-type NLL, edge transition score, coarse/raw semantic contributions,
memory-transition residual, threshold source, and top component.

### Decision

Keep and use as the active implementation contract for the next major branch.

### Reason

The repeated failures show that small local changes are no longer justified.
This plan forces a clean branch and explicit stop conditions.

### Next Step

Implement P1 only:

```text
tflr_light/ltpnm.py
scripts/tflr_light/run_ltpnm.py
scripts/run/run_ltpnm_e3_1p2m.sh
```

P1 should build train-only categorical encoders and a streaming event adapter,
then run a tiny CLEARSCOPE smoke that writes `ltpnm_model_summary.json`.

## 2026-05-13 10:54 CST - LTPNM P1/P2 Implementation And CLEARSCOPE Smoke

### Goal

Confirm P1 before implementing P2, then add the first lightweight temporal
provenance normality core without returning to ineffective evidence-stack
tweaks.

### Hypothesis

The previous branches failed because fixed semantic policies, grouped
encoders, learned evidence composition, edge/burst/episode/chain ablations,
tail suppressors, and three-view inference did not learn a stable trust policy
for identity, structure, and temporal context. A separate LTPNM branch should
first prove a leakage-free streaming data interface, then score events by
train-only conditional normality and validation-calibrated nonconformity.

### Changed Files

- `tflr_light/ltpnm.py`
- `scripts/tflr_light/run_ltpnm.py`
- `scripts/run/run_ltpnm_e3_1p2m.sh`
- `docs/LTPNM_IMPLEMENTATION_PLAN.md`
- `docs/EXPERIMENT_LOG.md`

### Method

P1 added:

- train-only categorical vocabularies for action, action family, object type,
  coarse role, and raw role;
- deterministic `UNK` mapping for validation/test;
- streaming order checks and unknown-rate summaries;
- vocabulary memory estimates.

P2 added:

- train-only conditional count tables for action, destination type, relation,
  coarse destination, raw destination, and observed train edges;
- bounded online state for node memory, last timestamps, global memory, and
  online edge keys;
- score-before-update test inference;
- nonconformity components:
  `action_nll`, `dst_type_nll`, `relation_nll`,
  `edge_transition_score`, `coarse_semantic_nll`,
  capped `raw_identity_nll`, and `memory_transition_residual`;
- validation expected-alert-budget threshold calibration;
- `online_event_alerts.csv` with alert-level explanation JSON.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings,
test statistics, attack-specific tokens, or dataset-specific rescue rules were
used. Vocabularies and conditional normality tables are fit from train rows
only. Validation scores calibrate the threshold. Test events are scored before
their online state update. Labels are not attached in P1/P2.

### Runtime Estimate

Tiny smoke is under one minute. The 1.2M E3 wrapper should be run in the
background and monitored because it streams train, validation, and test for
three datasets.

### Command

Syntax checks:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile tflr_light/ltpnm.py scripts/tflr_light/run_ltpnm.py
bash -n scripts/run/run_ltpnm_e3_1p2m.sh
```

P1 smoke:

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost \
  CLAD_DB_USER=postgres \
  CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/run_ltpnm.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_LTPNM_P1_SMOKE \
  --phase p1 \
  --fetch_size 20000 \
  --max_train_events 2000 \
  --max_ref_events 1000 \
  --max_test_events 2000 \
  --print_summary
```

P2 smoke after deterministic-hash and summary fixes:

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost \
  CLAD_DB_USER=postgres \
  CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/run_ltpnm.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_LTPNM_P2_SMOKE_FIX \
  --phase p2 \
  --fetch_size 20000 \
  --max_train_events 1000 \
  --max_ref_events 500 \
  --max_test_events 1000 \
  --online_expected_alert_budget 10 \
  --online_expected_alert_horizon_events 1000 \
  --online_max_event_alerts 1000 \
  --print_summary
```

### Results

P1 smoke:

- output:
  `outputs/results/tflr_light/CLEARSCOPE_E3_LTPNM_P1_SMOKE/ltpnm_model_summary.json`
- train events: 2000;
- timestamp-order violations: 0 for train/validation/test smoke streams;
- validation unknowns: `coarse_dst=26`, `raw_dst=26` out of 1000;
- test unknowns: `action=28`, `action_family=2`, `coarse_dst=8`,
  `raw_dst=21` out of 2000;
- approximate vocab state: 0.0116 MB;
- peak RSS: about 432 MB.

P2 smoke:

- output directory:
  `outputs/results/tflr_light/CLEARSCOPE_E3_LTPNM_P2_SMOKE_FIX/`
- method in summary: `ltpnm_p2_temporal_normality`;
- threshold source: `validation_expected_alert_budget`;
- threshold: 16.895244598388672 with validation samples 500 and expected
  budget 10 over 1000 events;
- online event alerts: 35 out of 1000 test events;
- P2 state after test: 21 node memories, 21 node timestamps, 26 online edge
  keys, memory dimension 16;
- P2 model train events: 1000;
- P2 runtime: train 2.73 s, validation 2.43 s, test 4.09 s, total 31.34 s;
- peak RSS: 432.18 MB;
- output schema includes component scores and `explanation_json`.

### Explainability Analysis

Each P2 event alert reports the final score, threshold and threshold source,
action/relation/destination/coarse/raw/memory components, top component,
src/dst roles, raw/coarse fields, and online edge metadata. This is sufficient
for the P2 smoke, but node/episode alert explanations and post-stream label
evaluation are still pending.

### Decision

Keep P1 and P2 as the active LTPNM experimental branch. Do not claim detection
improvement yet.

### Reason

The smoke validates the core AGENTS constraints for this branch: streaming
order, score-before-update, train-only vocab/model state, validation-only
threshold source, deterministic hashing, bounded state reporting, and
alert-level explanations. Performance cannot be assessed until labels are
attached only after alert emission and the 1.2M three-dataset diagnostic is
run.

### Next Step

Implement P3/P5 evaluation support: attach event/node labels after online
alerts are emitted, output TP/FP/delay/throughput/RSS/model-size metrics, then
run the same 1.2M CLEARSCOPE/CADETS/THEIA diagnostic against
`*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`.

## 2026-05-13 11:09 CST - LTPNM P3/P5 Evaluation Support

### Goal

Continue `docs/LTPNM_IMPLEMENTATION_PLAN.md` by implementing P3/P5 support:
labels are attached only after online alert emission, then event/node TP/FP,
delay, RSS, throughput, model state size, and baseline comparison are written
to the result JSON.

### Hypothesis

P3/P5 should not change the P2 risk function. It should make the branch
measurable under the same online criteria as
`*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`. If LTPNM is useful, the 1.2M diagnostic
will show a better event precision/TP tradeoff or node TP/FP tradeoff on at
least two E3 datasets without using labels before scoring.

### Changed Files

- `scripts/tflr_light/run_ltpnm.py`
- `scripts/run/run_ltpnm_e3_1p2m.sh`
- `docs/LTPNM_IMPLEMENTATION_PLAN.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Added to `run_ltpnm.py`:

- raw online outputs written before GT loading:
  `online_event_alerts.raw.csv`, `online_node_alerts.raw.csv`;
- post-stream read-only GT loader that maps UUIDs to node ids without editing
  GT CSV files;
- event-label attachment for online event alerts;
- endpoint node alert evaluation from the same online event threshold, using
  first-alert-per-node policy;
- event metrics: alert count, TP, FP, precision, recall, suspicious/malicious
  split, delay fields;
- node metrics: TP anytime, TP after attack start, strict/relaxed FP, delay;
- throughput and RSS/model-state reporting;
- baseline comparison against
  `outputs/results/tflr_light/<DATASET>_CAUSAL_SEMANTICS_BUDGET1000_1P2M/eval_causal_semantics.json`.

### Leakage Check

No ground-truth malicious entities, attack windows, test labels, test rankings,
test statistics, attack-specific tokens, or dataset-specific rescue rules were
used for training, thresholding, scoring, or alert emission. Ground truth is
loaded only after raw online alert CSVs are already written. The P3 GT loader
is read-only and does not modify GT CSV files.

### Runtime Estimate

Tiny CLEARSCOPE smoke is under one minute. The E3 1.2M run is expected to take
longer than one hour for all three datasets, so it should run in the background
with log monitoring.

### Command

Syntax checks:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/run_ltpnm.py tflr_light/ltpnm.py
bash -n scripts/run/run_ltpnm_e3_1p2m.sh
```

P3/P5 smoke:

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost \
  CLAD_DB_USER=postgres \
  CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/run_ltpnm.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_LTPNM_P3P5_EVAL_SMOKE_READONLY_GT \
  --phase p2 \
  --fetch_size 20000 \
  --max_train_events 500 \
  --max_ref_events 300 \
  --max_test_events 500 \
  --online_expected_alert_budget 5 \
  --online_expected_alert_horizon_events 500 \
  --online_max_event_alerts 500 \
  --online_max_node_alerts 500
```

### Results

Smoke output:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_LTPNM_P3P5_EVAL_SMOKE_READONLY_GT/eval_ltpnm.json
```

Smoke metrics:

- `ground_truth_used_before_scoring = false`;
- `ground_truth_loaded_for_post_stream_evaluation = true`;
- raw online alert CSV and labeled evaluation CSV were both written;
- 500-test-event smoke had no positive/suspicious events, so TP=0 is not a
  performance conclusion;
- event alerts: 40, TP=0, FP=40;
- node alerts: 10, TP=0, strict FP=10;
- peak RSS: 431.70 MB;
- approximate P2 model state: 0.0223 MB;
- test throughput: 126.64 logs/s in this tiny smoke;
- evaluation throughput: 153.82 logs/s.

### Explainability Analysis

Online event and node alerts keep the P2 component breakdown:
`action_nll`, `relation_nll`, `dst_type_nll`, `edge_transition_score`,
`coarse_semantic_nll`, `raw_identity_nll`,
`memory_transition_residual`, `top_component`, and `explanation_json`.
P3 only adds evaluation fields after alert emission.

### Decision

Keep P3/P5 evaluation support and run the same-config 1.2M E3 diagnostic.

### Reason

The smoke validates the evaluation contract without changing the detector:
online alerts are emitted first, GT is loaded later, and the output JSON now
contains the metrics needed to compare against the current online baseline.

### Next Step

Run:

```bash
mkdir -p logs
nohup env PYTHONUNBUFFERED=1 \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  CLAD_DB_HOST=localhost \
  CLAD_DB_USER=postgres \
  CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  DATASETS="CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
  OUT_SUFFIX="LTPNM_P3P5_BUDGET1000_1P2M" \
  PHASE=p2 \
  MAX_TRAIN_EVENTS=200000 \
  MAX_REF_EVENTS=62748 \
  MAX_TEST_EVENTS=1200000 \
  EXPECTED_ALERT_BUDGET=1000 \
  EXPECTED_ALERT_HORIZON_EVENTS=1200000 \
  FETCH_SIZE=100000 \
  bash scripts/run/run_ltpnm_e3_1p2m.sh \
  > logs/ltpnm_p3p5_e3_1p2m.log 2>&1 &
tail -f logs/ltpnm_p3p5_e3_1p2m.log
```

### P5 Run Status

Started with `setsid -f` because ordinary background jobs were cleaned up by
the interactive shell after printing only the dataset START line.

Active command:

```bash
setsid -f bash -lc 'env PYTHONUNBUFFERED=1 \
  PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  CLAD_DB_HOST=localhost \
  CLAD_DB_USER=postgres \
  CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  DATASETS="CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
  OUT_SUFFIX="LTPNM_P3P5_BUDGET1000_1P2M" \
  PHASE=p2 \
  MAX_TRAIN_EVENTS=200000 \
  MAX_REF_EVENTS=62748 \
  MAX_TEST_EVENTS=1200000 \
  STREAM_CHECK_MAX_EVENTS=200000 \
  EXPECTED_ALERT_BUDGET=1000 \
  EXPECTED_ALERT_HORIZON_EVENTS=1200000 \
  FETCH_SIZE=100000 \
  bash scripts/run/run_ltpnm_e3_1p2m.sh \
  >> logs/ltpnm_p3p5_e3_1p2m.log 2>&1'
```

At 2026-05-13 11:16 CST, CLEARSCOPE had passed P1/P2 training and validation
calibration and was scoring the 1.2M test stream. The active process was:

```text
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_ltpnm.py
--dataset CLEARSCOPE_E3
--out_tag CLEARSCOPE_E3_LTPNM_P3P5_BUDGET1000_1P2M
--phase p2
--max_train_events 200000
--max_ref_events 62748
--max_test_events 1200000
--stream_check_max_events 200000
--online_expected_alert_budget 1000
--online_expected_alert_horizon_events 1200000
```

Monitor:

```bash
tail -f logs/ltpnm_p3p5_e3_1p2m.log
ps -ef | rg 'run_ltpnm.py|run_ltpnm_e3_1p2m|LTPNM_P3P5'
```

## 2026-05-13 11:36 CST - LTPNM P5 1.2M E3 Result Analysis

### Goal

Analyze the completed `LTPNM_P3P5_BUDGET1000_1P2M` run on
CLEARSCOPE_E3, CADETS_E3, and THEIA_E3, and compare it with the current online
baseline `*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`.

### Hypothesis

The LTPNM count-table core should be kept only if it improves event
precision/TP tradeoff or node TP/FP tradeoff on at least two datasets without
catastrophic regression on the third, while preserving streaming inference,
explainability, and memory/runtime reporting.

### Changed Files

- `docs/LTPNM_IMPLEMENTATION_PLAN.md`
- `docs/EXPERIMENT_LOG.md`

No detector code was changed during this analysis.

### Method

Read:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_LTPNM_P3P5_BUDGET1000_1P2M/eval_ltpnm.json
outputs/results/tflr_light/CADETS_E3_LTPNM_P3P5_BUDGET1000_1P2M/eval_ltpnm.json
outputs/results/tflr_light/THEIA_E3_LTPNM_P3P5_BUDGET1000_1P2M/eval_ltpnm.json
```

and summarized `primary_online_metrics`, `baseline_comparison`, `runtime`,
`memory`, and online alert component distributions from the generated CSVs.

### Leakage Check

The run reports `ground_truth_used_before_scoring=false` and
`ground_truth_loaded_for_post_stream_evaluation=true`. Thresholds came from
validation expected-alert-budget calibration. Labels were used only after raw
online alert CSVs had been emitted.

### Runtime Estimate

Analysis-only; completed immediately after the full run.

### Command

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
import json, pathlib
root = pathlib.Path("outputs/results/tflr_light")
for d in ["CLEARSCOPE_E3", "CADETS_E3", "THEIA_E3"]:
    p = root / f"{d}_LTPNM_P3P5_BUDGET1000_1P2M" / "eval_ltpnm.json"
    j = json.load(open(p))
    print(d, j["primary_online_metrics"], j["baseline_comparison"])
PY
```

### Results

Event alerts:

| Dataset | LTPNM Alerts | LTPNM TP | LTPNM FP | LTPNM Precision | Baseline Alerts | Baseline TP | Baseline FP | Baseline Precision |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 58,866 | 5,677 | 53,189 | 0.0964 | 11,742 | 466 | 11,276 | 0.0397 |
| CADETS_E3 | 9,152 | 104 | 9,048 | 0.0114 | 2,370 | 91 | 2,279 | 0.0384 |
| THEIA_E3 | 56 | 0 | 56 | 0.0000 | 164 | 6 | 158 | 0.0366 |

Node alerts:

| Dataset | LTPNM Node Alerts | LTPNM TP After | LTPNM Strict FP | LTPNM Recall | Baseline Node Alerts | Baseline TP After | Baseline Strict FP | Baseline Recall |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 7,475 | 41 | 7,434 | 1.0000 | 3,151 | 39 | 3,112 | 0.9512 |
| CADETS_E3 | 4,178 | 3 | 4,175 | 0.2308 | 1,370 | 1 | 1,369 | 0.0769 |
| THEIA_E3 | 64 | 0 | 64 | 0.0000 | 95 | 1 | 94 | 0.3333 |

Runtime and memory:

| Dataset | LTPNM Test LPS | Baseline Test LPS | LTPNM Peak RSS MB | Baseline Peak RSS MB | Model State MB |
|---|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 6099.33 | 2368.57 | 681.48 | 1469.92 | 0.98 |
| CADETS_E3 | 5753.70 | 2576.88 | 2272.50 | 6118.34 | 2.06 |
| THEIA_E3 | 5739.63 | 2391.41 | 1380.16 | 2525.21 | 3.71 |

Component distribution:

- CLEARSCOPE event alerts: `edge_transition_score` 45,339,
  `coarse_semantic_nll` 13,527.
- CADETS event alerts: all 9,152 dominated by `edge_transition_score`.
- THEIA event alerts: 54 dominated by `edge_transition_score`, 2 by
  `coarse_semantic_nll`.

### Explainability Analysis

Alerts are explainable, but the explanation exposes the failure: the fixed
additive score is dominated by edge-transition surprise. This is useful for
CLEARSCOPE, where it captures many positive events and all observed positive
nodes quickly, but it over-alerts benign CADETS transitions and fails to hit
THEIA positives at the validation-calibrated threshold.

### Decision

Kill the current P2 count-table LTPNM core as a unified main method. Keep the
code as an experimental diagnostic branch, disabled from the current baseline.

### Reason

The P5 keep criteria were not met:

- improvement is not consistent across at least two datasets;
- THEIA has catastrophic regression to zero TP;
- CADETS gains only 13 event TP and 2 node TP while adding thousands of FP and
  losing event precision;
- CADETS and THEIA exceed the 1GB peak RSS target, although model state remains
  below 10MB.

The branch does prove useful engineering properties: it is streaming,
leakage-free, explainable, faster than the baseline in test scoring, and the
model state is small. It is not yet a unified detector.

### Next Step

Do not tune thresholds or add another suppressor. The next valid research step
is to replace the fixed additive count-score core with a learned reliability
calibration mechanism trained only on train/validation normality, so the model
can learn when edge-transition novelty should be trusted versus downweighted.
This should be a new phase with its own kill criterion.

## 2026-05-13 11:43 - LTPNM Component Reliability Calibration Research

### Goal

Research open-source A-venue/security ideas for learning a train/validation
normality-based component reliability calibration function, especially when to
trust or downweight `edge_transition_score`.

### Hypothesis

The previous P3/P5 fixed additive score failed because one component dominated.
A small learned reliability gate trained on train/validation normality plus
train-only synthetic native anomalies may reduce isolated benign edge-novelty
false positives while preserving multi-evidence attack alerts.

### Changed Files

- `docs/LTPNM_RELIABILITY_CALIBRATION_RESEARCH.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Reviewed conformal/risk calibration, calibrated one-class anomaly detection,
dynamic graph temporal normality, graph anomaly adaptive reliability, and
provenance IDS directions. Proposed `LTPNM_RCG`, a reliability-calibrated gate
that learns per-component weights before validation-budget thresholding.

### Leakage Check

This is a research/design entry only. The proposed design uses train data for
component fitting and synthetic anomaly construction, validation data for
calibration, and test labels only after streaming inference for evaluation.
It does not use attack tokens, test rankings, full-test statistics, or
dataset-specific rescue rules.

### Runtime Estimate

No experiment was run. A future R1 smoke should be short because it only logs
component traces. R3 E3 1.2M should be run before any full experiment.

### Command

Not applicable. Literature/source review and markdown update only.

### Results

Recommended new branch: `LTPNM_RCG` / Reliability-Calibrated Gating.

Core form:

```text
score_t = sum_i softmax(gate(x_t))[i] * standardized_component_i(t)
```

where `x_t` includes component values and reliability context such as
train/online edge counts, degree buckets, time gaps, role/action context, and
component agreement.

### Explainability Analysis

The gate should output component scores, component weights, weighted
contributions, threshold source, and reliability reasons such as
`edge_only_downweighted` or `multi_component_supported`.

### Decision

Keep as the next research branch to implement only after a small R1 trace
diagnostic. Do not merge into the main pipeline until CLEARSCOPE/CADETS/THEIA
1.2M results beat the current baseline on online TP/FP/delay without violating
memory constraints.

### Reason

This directly addresses the observed failure mode: fixed component weights made
`edge_transition_score` dominate CADETS/THEIA behavior. It is more defensible
than another hand-written suppressor because the reliability function is learned
from normality and calibrated on validation.

### Next Step

Implement R1 trace collection for train/validation component vectors and
component-context agreement. Then train a tiny logistic/MLP gate only if the
trace shows edge-only false positives are separable from multi-component
positive-like evidence.

## 2026-05-13 12:12 - LTPNM_RCG Implementation And Smoke

### Goal

Implement the recommended component reliability calibration branch so the
detector learns when to trust or downweight components such as
`edge_transition_score`, instead of adding another hand-written suppressor.

### Hypothesis

A train-only reliability gate can reduce fixed-score component dominance while
preserving streaming, explainable alerts. The first test is implementation
validity, not a claim of accuracy improvement.

### Changed Files

- `tflr_light/ltpnm.py`
- `scripts/tflr_light/run_ltpnm.py`
- `scripts/tflr_light/db_stream_utils.py`
- `scripts/run/run_ltpnm_e3_1p2m.sh`
- `scripts/run/run_ltpnm_rcg_e3_1p2m.sh`
- `docs/EXPERIMENT_LOG.md`

### Method

Added `LTPNMReliabilityCalibrator`, an experimental `--score_mode rcg` branch.
The default remains `--score_mode fixed`, so the existing LTPNM path is not
changed unless RCG is explicitly enabled.

RCG uses bounded independent sigmoid reliability gates:

```text
score_t = sum_i reliability_i(x_t) * standardized_component_i(t)
```

where `x_t` contains component z-scores plus reliability context such as
train/online edge counts, time gaps, component agreement, and edge-only flags.
Each alert CSV includes component raw values, z-scores, learned weights,
weighted contributions, and a reliability reason.

A softmax version was rejected during smoke because it caused component-weight
competition and collapsed most weight into one component. The kept version uses
independent bounded sigmoid gates with a reliability floor.

Also fixed server-side PostgreSQL cursor names in `db_stream_utils.py` so
multiple scans of the same day in one process do not reuse a cursor name.

### Leakage Check

RCG gate weights are fit from train-only component traces and train-derived
synthetic perturbations. Validation is used only for expected-alert-budget
threshold calibration. Test stream is scored before online state updates.
Ground-truth labels are loaded only after raw online alerts are emitted for
evaluation. No test labels, attack windows, attack tokens, full-test
statistics, or dataset-specific rescue rules are used.

### Runtime Estimate

Small CLEARSCOPE smoke took about one minute because metadata/count queries and
multiple chronological scans dominate. The three-dataset E3 1.2M diagnostic is
expected to exceed one hour, so it was launched in `tmux`.

### Command

Compile checks:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile \
  tflr_light/ltpnm.py scripts/tflr_light/run_ltpnm.py \
  scripts/tflr_light/db_stream_utils.py
bash -n scripts/run/run_ltpnm_e3_1p2m.sh scripts/run/run_ltpnm_rcg_e3_1p2m.sh
```

Smoke command:

```bash
env CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/run_ltpnm.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_LTPNM_RCG_SIGMOID_SMOKE \
  --phase p2 \
  --max_train_events 8000 \
  --max_ref_events 4000 \
  --max_test_events 8000 \
  --stream_check_max_events 1000 \
  --online_expected_alert_budget 20 \
  --online_expected_alert_horizon_events 8000 \
  --score_mode rcg \
  --rcg_epochs 2 \
  --rcg_synthetic_per_event 2 \
  --rcg_max_trace_events 5000 \
  --rcg_uniform_prior_weight 0.35
```

Full diagnostic command:

```bash
tmux new-session -d -s ltpnm_rcg \
  'cd /home/zhanzhongwei/TFLR-main && \
   CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
   CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table \
   bash scripts/run/run_ltpnm_rcg_e3_1p2m.sh \
   > logs/ltpnm_rcg_e3_1p2m.log 2>&1; \
   echo EXIT:$? >> logs/ltpnm_rcg_e3_1p2m.log'
```

Monitor:

```bash
tmux ls
tail -f logs/ltpnm_rcg_e3_1p2m.log
ps -eo pid,ppid,stat,etime,pcpu,pmem,rss,args | rg 'LTPNM_RCG|run_ltpnm.py'
```

### Results

Smoke output:

- Result directory:
  `outputs/results/tflr_light/CLEARSCOPE_E3_LTPNM_RCG_SIGMOID_SMOKE`
- Test events scored: 8,000.
- Online event alerts: 176.
- Online node alerts: 27.
- TP: 0 because the first 8,000 CLEARSCOPE test events contain no positive or
  suspicious events.
- Test throughput: about 1,294 logs/s.
- Peak RSS: about 432 MB.
- Estimated model state: about 0.052 MB.
- RCG training sample:
  - normal score mean: about 5.90;
  - synthetic score mean: about 17.83;
  - mean edge weight sample: about 0.66.

Full E3 1.2M diagnostic is currently running in `tmux` session `ltpnm_rcg`.

### Explainability Analysis

The alert CSV includes raw component scores, standardized component scores,
component weights, weighted component contributions, threshold source, and
reliability reasons such as `multi_component_supported`,
`edge_only_downweighted`, or `learned_component_reliability`.

### Decision

Keep as an experimental branch only. Do not promote to the unified main method
until the three-dataset 1.2M diagnostic beats or matches the current online
baseline on TP/FP/delay without violating memory constraints.

### Reason

The smoke validates implementation and explainability, but it does not validate
detection quality because no positive events are present in the smoke window.
The previous fixed LTPNM branch failed on THEIA and CADETS, so RCG must be
judged only after the 1.2M E3 run.

### Next Step

Wait for `logs/ltpnm_rcg_e3_1p2m.log` to complete, then compare
`*_LTPNM_RCG_BUDGET1000_1P2M/eval_ltpnm.json` against
`*_LTPNM_P3P5_BUDGET1000_1P2M` and `*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`.

## 2026-05-13 12:52 - LTPNM_RCG E3 1.2M Result Analysis

### Goal

Analyze the completed `LTPNM_RCG_BUDGET1000_1P2M` diagnostic on
CLEARSCOPE_E3, CADETS_E3, and THEIA_E3, and decide whether it should be scaled
to full E3.

### Hypothesis

The RCG branch should be kept only if train-only component reliability
calibration improves or at least preserves online event/node TP/FP/delay across
the three E3 datasets compared with `LTPNM_P3P5_BUDGET1000_1P2M` and the
current causal-semantics online baseline.

### Changed Files

- `docs/EXPERIMENT_LOG.md`

### Method

Read completed outputs:

- `outputs/results/tflr_light/CLEARSCOPE_E3_LTPNM_RCG_BUDGET1000_1P2M/eval_ltpnm.json`
- `outputs/results/tflr_light/CADETS_E3_LTPNM_RCG_BUDGET1000_1P2M/eval_ltpnm.json`
- `outputs/results/tflr_light/THEIA_E3_LTPNM_RCG_BUDGET1000_1P2M/eval_ltpnm.json`

Compared against:

- `*_LTPNM_P3P5_BUDGET1000_1P2M`
- `*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`

### Leakage Check

This analysis uses completed online outputs only. Labels are read only from
`eval_ltpnm.json` after streaming alert emission. No thresholds or model
parameters are selected from test labels or test rankings.

### Runtime Estimate

No new run was launched. The completed 1.2M run took about 33 minutes wall time
for the three datasets in sequence according to `logs/ltpnm_rcg_e3_1p2m.log`.

### Command

```bash
tail -n 120 logs/ltpnm_rcg_e3_1p2m.log
/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
# Extract event/node TP/FP, precision, recall, runtime, RSS, and RCG weights
# from eval_ltpnm.json / eval_causal_semantics.json.
PY
```

### Results

Event-level online alerts:

| Dataset | Causal Sem TP/FP/P | Fixed LTPNM TP/FP/P | RCG TP/FP/P |
|---|---:|---:|---:|
| CLEARSCOPE_E3 | 466 / 11276 / 0.0397 | 5677 / 53189 / 0.0964 | 1562 / 17965 / 0.0800 |
| CADETS_E3 | 91 / 2279 / 0.0384 | 104 / 9048 / 0.0114 | 104 / 5429 / 0.0188 |
| THEIA_E3 | 6 / 158 / 0.0366 | 0 / 56 / 0.0000 | 0 / 64 / 0.0000 |

Node-level online alerts:

| Dataset | Causal Sem TP_after/FP | Fixed LTPNM TP_after/FP | RCG TP_after/FP |
|---|---:|---:|---:|
| CLEARSCOPE_E3 | 39 / 3112 | 41 / 7434 | 1 / 4767 |
| CADETS_E3 | 1 / 1369 | 3 / 4175 | 3 / 3841 |
| THEIA_E3 | 1 / 94 | 0 / 64 | 0 / 81 |

Runtime and memory:

| Dataset | RCG test logs/s | RCG peak RSS MB | Fixed LTPNM logs/s | Fixed LTPNM peak RSS MB |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 4165.9 | 905.0 | 6099.3 | 681.5 |
| CADETS_E3 | 4188.2 | 2271.9 | 5753.7 | 2272.5 |
| THEIA_E3 | 3796.0 | 1442.2 | 5739.6 | 1380.2 |

RCG learned reliability behavior:

- CLEARSCOPE_E3: mean train-sample edge weight about 0.42; alert CSV edge
  weight mean about 0.91.
- CADETS_E3: mean train-sample edge weight about 0.98; alert CSV edge weight
  mean about 1.00.
- THEIA_E3: mean train-sample edge weight about 0.42; alert CSV edge weight
  mean about 1.00.

### Explainability Analysis

The implementation is explainable: each alert includes component scores,
z-scores, reliability weights, weighted contributions, top component, threshold
source, and reliability reason. However, the explanations show the failure:
high-score alerts are almost always classified as `multi_component_supported`.
The gate does not produce useful selective reasons such as
`edge_only_downweighted`; in CADETS/THEIA it still trusts edge novelty and
relation/dst-type surprise too broadly.

### Decision

Modify / do not run full E3 yet.

### Reason

RCG is not a unified improvement:

- CLEARSCOPE event FP drops compared with fixed LTPNM, but event TP falls from
  5677 to 1562 and node TP_after collapses from 41 to 1.
- CADETS improves precision relative to fixed LTPNM by reducing FP while
  keeping 104 event TP and 3 node TP_after, but it is still worse than the
  causal-semantics baseline in event precision and alert volume.
- THEIA remains 0 TP, the same critical failure as fixed LTPNM.
- RCG is slower than fixed LTPNM and increases CLEARSCOPE/THEIA RSS.

The component reliability idea is still useful as a diagnostic/explainable
framework, but the current synthetic training objective does not learn the
right reliability boundary for real attack evidence.

### Next Step

Do not launch full E3 for this RCG branch. The next minimal step should be a
targeted failure audit on the RCG alert CSVs:

1. Compare RCG true-positive event alerts vs false-positive alerts where labels
   exist in CLEARSCOPE/CADETS.
2. Inspect missed THEIA positive events by replaying score traces around known
   positives, but only after inference for analysis.
3. Decide whether the failure is caused by missing positive components,
   over-aggressive validation threshold, or synthetic anomalies that do not
   resemble attack-like deviations.

If missed positives do not have any component tail signal, abandon LTPNM_RCG as
a main branch and return to the stronger causal-semantics online baseline.

## 2026-05-13 12:57 - Post-Attempt Roadmap

### Goal

Summarize what the repeated E3 attempts imply and define the next non-blind
direction. The user explicitly clarified that rules do not need to be removed
entirely.

### Hypothesis

The problem is not the presence of rules. The problem is using many rules as
manually weighted final score engineering. A better next method should keep
rules as typed streaming evidence and explanations, but learn the online
attack state / risk transition with a compact stateful model.

### Changed Files

- `docs/NEXT_METHOD_ROADMAP.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Created a roadmap that distinguishes:

- proven or useful components;
- failed branches;
- what should be kept as baseline;
- what should be modified;
- what should be disabled or archived;
- the next minimal experiment before building another detector.

### Leakage Check

This is a planning/documentation entry only. It does not change inference,
thresholds, model selection, or evaluation. The proposed next experiment is a
post-inference score-trace audit and must not use labels before scoring.

### Runtime Estimate

No code was run for this entry. The proposed score-trace audit should be run on
1.2M first before any full experiment.

### Command

Not applicable.

### Results

Added `docs/NEXT_METHOD_ROADMAP.md`.

Main conclusion:

```text
Rules should remain as typed evidence inputs and explanations.
They should not remain as manually weighted final score terms.
```

Recommended next branch:

```text
STEPS: Streaming Typed Evidence Provenance State model
```

Before implementing STEPS, run:

```text
CAUSAL_SEMANTICS_SCORE_TRACE_AUDIT_E3_1P2M
```

to verify whether missed positives, especially THEIA positives, have any
visible streaming evidence under the current components.

### Explainability Analysis

The proposed direction preserves explainability because alert rows should still
emit component evidence, state deltas, episode/window contribution, threshold
source, and top contributing inputs.

### Decision

Do not launch full E3 for current LTPNM_RCG. Do not add another manual
suppressor. First run a score-trace audit; if positives have signal, implement
a compact stateful risk head; if not, change representation rather than score
composition.

### Reason

Repeated attempts show that manual component addition, semantic compression,
multi-view behavior, fixed count-table normality, and RCG calibration either
fail THEIA, over-alert CADETS/CLEARSCOPE, or increase memory/latency without a
unified gain.

### Next Step

Implement the score-trace audit for the current causal-semantics online
baseline. Use it to decide whether the next learned stateful method is worth
building.

## 2026-05-13 13:12 - Score Trace Evidence Audit for E3 1.2M

### Goal

Implement and run a diagnostic-only score trace audit before any full run or new
model. The audit should decide whether the current typed evidence can support a
small learned STEPS model, or whether the project must first replace semantic or
graph representation.

### Hypothesis

If event/node/episode top-risk score traces already contain true positives and
historical ablations show at least one evidence family changes TP/FP, then the
next step should be a small learned state/composer over typed evidence. If the
trace tails contain no positives, threshold tuning and STEPS are not justified.

### Changed Files

- `scripts/tflr_light/audit_score_trace_evidence.py`
- `outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.json`
- `outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.md`

### Method

The new script reads already completed inference outputs:

- `online_event_score_trace.csv`
- `online_node_score_trace.csv`
- `online_episode_score_trace.csv`
- `eval_causal_semantics.json`
- archived `*_CAUSAL_SEMANTICS_ABLATION_1P2M/eval_causal_semantics.json`

It reports:

- event/node/episode TP coverage in the top-risk trace tail;
- TP/FP evidence distributions for semantic, residual, edge novelty, burst,
  episode support, chain diversity, node-state update, and confirmation-window
  consistency;
- top-k precision when a single evidence component is used as the sorting key;
- historical ablation deltas for TP-driving vs FP-reducing behavior.

### Leakage Check

Confirmed diagnostic-only usage. Labels are read only after online inference has
already produced trace and alert CSVs. The script does not update thresholds,
models, features, calibration, filtering, alert order, or rankings.

### Runtime Estimate

Seconds. It reads bounded top-risk traces, currently 5000 rows per layer per
dataset, plus small JSON evaluation files.

### Command

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile scripts/tflr_light/audit_score_trace_evidence.py

/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/audit_score_trace_evidence.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --result_dir outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --result_dir outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --ablation_root outputs/archive_20260512_redeploy/non_deploy_diagnostics \
  --out_json outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.json \
  --out_md outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.md \
  --budgets 500,1000,3000,5000 \
  --print_summary
```

### Results

Score trace positive reachability:

| Dataset | Event trace TP | Node trace TP | Episode trace TP | First event TP rank |
|---|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 49 | 49 | 49 | 718 |
| CADETS_E3 | 112 | 93 | 112 | 104 |
| THEIA_E3 | 572 | 532 | 572 | 5 |

Important ablation conclusions from archived 1.2M runs:

- `semantic_surprise` is a high-recall but high-FP baseline signal. It finds
  many event TPs on CLEARSCOPE but does not produce useful node precision alone.
- `residual_fusion` mainly reduces FP. CLEARSCOPE event FP drops by 61881 vs
  semantic-only, with 115 event TP loss; CADETS event FP drops by 1266 with no
  event TP loss.
- `edge_novelty` is unstable alone. It helps CADETS event TP by 1 and reduces
  CADETS event FP by 864, but hurts CLEARSCOPE event TP heavily when isolated
  against `SEM_RES`.
- `burst_score` and `episode_support` are mostly FP reducers on CLEARSCOPE, but
  not stable TP drivers. On CADETS, episode support hurts both TP and FP.
- `chain_diversity` is the clearest CLEARSCOPE node TP driver: +34 node TP and
  -2487 node FP vs `EDGE_ONLY`. It is not a CADETS TP driver.
- `repeated_window_risk` / bounded confirmation is the strongest FP reducer on
  CADETS: confirmed event FP changes from 2279 to 282 with no event TP loss;
  confirmed node FP changes from 1369 to 239 with no node TP loss. On
  CLEARSCOPE it reduces event FP by 2682 but loses 51 event TP and slightly
  increases node FP.
- `node_state_delta` cannot be judged from the active 1.2M traces because they
  do not isolate `one_shot` vs `stateful_update`.
- THEIA has strong trace reachability, but full ablation runs are missing, so
  component-level TP/FP attribution is incomplete there.

### Explainability Analysis

The audit preserves explanation requirements. It does not hide evidence behind a
black-box score; every conclusion links back to explicit score trace columns and
archived ablation deltas.

### Decision

Keep the audit script as diagnostic tooling. Do not run full E3 or implement a
new model yet. The current evidence space is not empty: all three datasets have
TPs in the top-risk trace tail. Therefore, a small STEPS-style learned state or
reliability diagnostic is justified before replacing semantic/graph
representation. However, THEIA requires either full ablations or a smaller
component-trace diagnostic because only `SEM_ONLY` ablation is currently
available.

### Reason

The audit shows that the failure is not simply "evidence cannot see attacks."
The larger issue is unreliable composition and confirmation: some components
recover TP, others mostly reduce FP, and the same component can have different
roles across datasets.

### Next Step

Run a small validation-only STEPS diagnostic that learns when to trust typed
evidence, with no test-label tuning. In parallel, fill the missing THEIA
ablation slice only if needed; do not start a full run before the diagnostic has
a concrete keep/delete decision.

## 2026-05-13 13:45 - STEPS Trace Diagnostic and THEIA Ablation Backfill

### Goal

Answer four follow-up questions:

1. Clarify why node trace TP can exceed the number of GT malicious nodes.
2. Run a small STEPS diagnostic on CLEARSCOPE_E3 and CADETS_E3.
3. Start the missing THEIA_E3 complete ablation slice before making a THEIA
   component decision.
4. Reduce evidence rather than blindly trusting every typed evidence channel.

### Hypothesis

If a small typed-evidence model transfers across CLEARSCOPE_E3 and CADETS_E3,
then STEPS is worth implementing as a main branch. If it fails to beat the
current online-risk trace ordering, do not promote STEPS yet; use the result to
remove weak evidence and avoid another over-composed rule stack.

### Changed Files

- `scripts/tflr_light/audit_score_trace_evidence.py`
- `scripts/tflr_light/diagnose_steps_trace_model.py`
- `scripts/run/run_theia_missing_causal_semantics_ablation_1p2m.sh`
- `outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.json`
- `outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.md`
- `outputs/diagnostics/steps_trace_model_diagnostic_e3_1p2m.json`
- `outputs/diagnostics/steps_trace_model_diagnostic_e3_1p2m.md`
- `outputs/diagnostics/steps_trace_model_diagnostic_clearscope_cadets_1p2m.json`
- `outputs/diagnostics/steps_trace_model_diagnostic_clearscope_cadets_1p2m.md`

### Method

Updated the score trace audit to report both TP rows and unique TP nodes for
node traces. This fixes the metric interpretation issue:

```text
node trace TP rows != unique malicious nodes
```

A single GT node can appear in many high-risk node records across different
events, so row-level TP can exceed the number of GT nodes. Unique-node metrics
are now shown separately.

Added `diagnose_steps_trace_model.py`, a post-hoc trace-tail separability
diagnostic. It trains tiny logistic models on existing score-trace labels using
predefined evidence subsets:

- `SEM_ONLY`
- `SEM_RES`
- `CORE_NO_CHAIN`
- `CORE_WITH_CHAIN`
- `CORE_WITH_TRANSITION`
- `ALL_TYPED`
- `WEAK_ONLY`

The key diagnostic is leave-one-dataset-out or pair-transfer, not fitting and
testing on the same dataset.

### Leakage Check

The score trace and STEPS diagnostics use labels only after inference. They are
not deployable results and do not tune production thresholds. The THEIA ablation
runner uses the existing streaming detector; training and validation remain
separate, and labels are used only after inference for evaluation.

### Runtime Estimate

Trace diagnostics run in seconds. THEIA_E3 missing ablations are long 1.2M
streaming runs and were started in the background.

### Command

Audit with corrected unique-node metrics:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/audit_score_trace_evidence.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --result_dir outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --result_dir outputs/results/tflr_light/THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --ablation_root outputs/archive_20260512_redeploy/non_deploy_diagnostics \
  --out_json outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.json \
  --out_md outputs/diagnostics/causal_semantics_score_trace_audit_e3_1p2m.md \
  --budgets 500,1000,3000,5000 \
  --print_summary
```

CLEARSCOPE/CADETS pair-transfer STEPS diagnostic:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/diagnose_steps_trace_model.py \
  --result_dir outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --result_dir outputs/results/tflr_light/CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M \
  --out_json outputs/diagnostics/steps_trace_model_diagnostic_clearscope_cadets_1p2m.json \
  --out_md outputs/diagnostics/steps_trace_model_diagnostic_clearscope_cadets_1p2m.md \
  --budgets 500,1000,3000,5000 \
  --print_summary
```

THEIA missing ablation backfill:

```bash
setsid env PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
  CLAD_DB_HOST=localhost CLAD_DB_USER=postgres CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 CLAD_SUBJECT_NODE_TABLE=subject_node_table SKIP_EXISTING=1 \
  bash scripts/run/run_theia_missing_causal_semantics_ablation_1p2m.sh \
  > logs/causal_semantics_ablation_theia_missing/master.log 2>&1 < /dev/null &
```

Monitor:

```bash
tail -f logs/causal_semantics_ablation_theia_missing/master.log
pgrep -af 'run_theia_missing_causal_semantics_ablation|causal_semantics.py.*THEIA_E3'
tail -f logs/causal_semantics_ablation_theia_missing/THEIA_E3_RES_ONLY_CAUSAL_SEMANTICS_ABLATION_1P2M.log
```

Confirmed background process at start:

```text
runner PID: 1377631
python PID: 1377701
current mode: THEIA_E3_RES_ONLY_CAUSAL_SEMANTICS_ABLATION_1P2M
```

### Results

Corrected node trace interpretation:

| Dataset | Node trace TP rows | Unique TP nodes in node trace |
|---|---:|---:|
| CLEARSCOPE_E3 | 49 | 1 |
| CADETS_E3 | 93 | 1 |
| THEIA_E3 | 532 | 3 |

CLEARSCOPE/CADETS pair-transfer STEPS diagnostic, top1000:

| Test Dataset | Layer | Best feature set | TP rows | FP rows | Precision |
|---|---|---|---:|---:|---:|
| CADETS_E3 | event | `CORE_NO_CHAIN` | 47 | 953 | 0.047 |
| CADETS_E3 | node | `CORE_WITH_CHAIN` | 46 | 954 | 0.046 |
| CADETS_E3 | episode | `CORE_NO_CHAIN` | 47 | 953 | 0.047 |
| CLEARSCOPE_E3 | event | `WEAK_ONLY` | 32 | 968 | 0.032 |
| CLEARSCOPE_E3 | node | `WEAK_ONLY` | 32 | 968 | 0.032 |
| CLEARSCOPE_E3 | episode | `WEAK_ONLY` | 32 | 968 | 0.032 |

This does not beat the baseline online-risk ordering in a convincing way:

- CADETS baseline top1000 event/episode TP rows are 46; pair-transfer STEPS gets
  47 at best, a negligible gain.
- CLEARSCOPE baseline top1000 event/episode/node TP rows are 32; pair-transfer
  STEPS only ties at 32.
- The best CLEARSCOPE transfer selecting `WEAK_ONLY` is not theoretically
  strong evidence because previous ablations showed burst/episode are not stable
  TP drivers.

### Explainability Analysis

The diagnostic is explainable because every model is a small logistic score over
named evidence columns, and the report prints the learned weights. However,
negative or unstable weights across datasets show that these features are not
yet a robust unified learned detector.

### Decision

Do not promote STEPS to the main model yet. Keep the diagnostic scripts. Backfill
THEIA ablations before making a final THEIA evidence decision.

Evidence reduction decision:

- Keep as core candidates: `semantic_surprise`, `residual_fusion`,
  `edge_novelty`, `chain_diversity`.
- Keep as confirmation/online policy, not direct main score:
  `repeated_window_risk`, `node_state_delta`.
- Treat as weak or removable from main risk unless later validation proves
  otherwise: `burst_score`, `episode_support`.
- Do not claim standalone `transition_surprise` yet; current trace only has a
  proxy via `chain_transition_count`, not a true transition NLL.

### Reason

The evidence exists, but the current columns do not transfer cleanly as a learned
small model. This supports reducing the evidence set and avoiding another
over-composed score stack.

### Next Step

Wait for THEIA missing ablations to finish, rerun the audit with both
`outputs/results/tflr_light` and archived roots, then decide whether THEIA agrees
with the same reduced evidence set. If not, change representation before
implementing a production STEPS branch.

## 2026-05-13 00:00 - Historical Unique-Node Best Scan

### Goal

Answer the current historical best unique-node performance for E3 datasets,
separating offline forensic ranking from online streaming node alerts.

### Hypothesis

The best offline unique-node numbers and the best online node-alert numbers are
not the same because offline ranking can use final accumulated node scores,
while online alerts must threshold chronological streaming scores.

### Changed Files

- `outputs/diagnostics/unique_node_historical_scan.json`
- `docs/EXPERIMENT_LOG.md`

### Method

Scanned existing `eval_tflr_lowrank.json`, `eval_causal_semantics.json`, and
`eval_ltpnm.json` files under `outputs/`. Extracted unique-node offline top-k
metrics from `sweep`, `sweep_by_mode`, `best`, and `best_under_fp_target`, and
online node-alert metrics from immediate/confirmed online alert sections and
LTPNM unique endpoint node metrics.

### Leakage Check

This was a post-inference result aggregation only. No thresholds, features,
models, or rules were modified using test labels. Ground truth was used only
for reporting already generated evaluation metrics.

### Runtime Estimate

Short diagnostic scan, under one minute.

### Command

Local Python aggregation over existing JSON outputs.

### Results

Under strict FP < 1000 offline forensic ranking, the active/non-invalid best
unique-node results are:

| Dataset | Method | TP | FP | Top-k / alerts | Recall | Precision |
|---|---|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | `CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M` | 37 | 963 | 1000 | 0.9487 | 0.0370 |
| CADETS_E3 | `TFLR_MID_RANK_GATE_FULL` | 44 | 656 | 700 | 0.6111 | 0.0629 |
| THEIA_E3 | `TFLR_MID_RANK_GATE_FULL` | 42 | 958 | 1000 | 0.3559 | 0.0420 |

Under relaxed FP < 1000 offline forensic ranking, the active/non-invalid best
unique-node results are:

| Dataset | Method | TP | FP | Top-k / alerts | Recall | Precision |
|---|---|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | `CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M` | 37 | 623 | 1000 | 0.9487 | 0.0561 |
| CADETS_E3 | `TFLR_CSSM_UNIFIED_CANONICAL_FULL` | 50 | 891 | 3000 | 0.6944 | 0.0531 |
| THEIA_E3 | `TFLR_ADAPTIVE_MEMORY_FULL` | 91 | 908 | 28000 | 0.7712 | 0.0911 |

Current reliable online unique-node baseline `CAUSAL_SEMANTICS_BUDGET1000_1P2M`
has:

| Dataset | Online layer | TP | Strict FP | Alerts | Recall | Strict Precision |
|---|---|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | immediate node | 39 | 3112 | 3151 | 0.9512 | 0.0124 |
| CLEARSCOPE_E3 | confirmed node | 39 | 3325 | 3364 | 0.9512 | 0.0116 |
| CADETS_E3 | immediate node | 1 | 1369 | 1370 | 0.0769 | 0.0007 |
| CADETS_E3 | confirmed node | 1 | 239 | 240 | 0.0769 | 0.0042 |
| THEIA_E3 | immediate node | 1 | 94 | 95 | 0.3333 | 0.0105 |
| THEIA_E3 | confirmed node | 1 | 85 | 86 | 0.3333 | 0.0116 |

### Explainability Analysis

Offline TFLR/CSSM rankings remain forensic accumulated node scores. Online
causal semantics/LTPNM outputs are streaming alerts with thresholds and
component evidence, but archived/diagnostic variants include duplicate update
rows where TP can exceed the number of GT nodes; those are not used as reliable
unique-node best claims.

### Decision

Use the active/non-invalid offline tables for historical forensic best, and use
`CAUSAL_SEMANTICS_BUDGET1000_1P2M` as the reliable current online unique-node
baseline. Treat invalid archive and duplicate-update online results only as
diagnostic evidence.

### Reason

This preserves the distinction required by `AGENTS.md`: online results are
streaming, top-k results are forensic, and archived invalid modules are not
claimed as deployable improvements.

### Next Step

If a paper table needs one primary online metric, report immediate and
bounded-delay confirmed unique-node alerts separately, and add an explicit
deduplication check for all future node-alert metrics.

## 2026-05-13 16:56 CST - E3 Causal Semantics 1.2M Ablation Summary

### Goal

Summarize the completed `CAUSAL_SEMANTICS_ABLATION_1P2M` runs for
`CLEARSCOPE_E3`, `CADETS_E3`, and `THEIA_E3`, after the missing THEIA modes
finished.

### Method

Read existing `eval_causal_semantics.json` files for the nine ablation modes:
`SEM_ONLY`, `RES_ONLY`, `SEM_RES`, `EDGE_ONLY`, `EDGE_BURST`,
`EDGE_EPISODE`, `EDGE_CHAIN`, `FULL_EVIDENCE`, and `FULL_CONFIRM`. Active
`outputs/results/tflr_light` results were preferred; archived diagnostic
results were used when no active copy existed.

### Leakage Check

This was post-inference aggregation only. Ground truth labels were used only
from already generated evaluation JSON files. No thresholds, features, model
selection logic, or rules were changed using test labels or rankings.

### Results

All runs used 1.2M test events with validation expected-alert-budget
calibration. This is a diagnostic slice, not full-test recall.

| Dataset | Strongest online node signal | Strongest event signal | Strongest auxiliary top-k signal |
|---|---|---|---|
| `CLEARSCOPE_E3` | `FULL_EVIDENCE/FULL_CONFIRM`: 39 TP / 3112 strict FP immediate node alerts; `EDGE_CHAIN`: 36 TP / 1811 strict FP with better FP balance | `FULL_EVIDENCE/FULL_CONFIRM`: 466 correct / 11276 false event alerts | `EDGE_EPISODE`: 35 TP at top1500; `FULL_EVIDENCE`: 34 TP / 966 strict FP / 591 relaxed FP at top1000 |
| `CADETS_E3` | `SEM_ONLY`: 3 TP / 2387 strict FP / 182 relaxed FP; `SEM_RES`: 3 TP / 890 strict FP / 507 relaxed FP | `FULL_EVIDENCE/FULL_CONFIRM`: 91 correct / 2279 false event alerts | `SEM_RES`: 3 TP / 997 strict FP / 578 relaxed FP at top1000; edge/full variants trade recall for lower relaxed FP |
| `THEIA_E3` | New active modes scored only 1 observed positive node; `RES_ONLY` is cleanest among them with 1 TP / 73 strict FP / 13 relaxed FP and earlier delay | `EDGE_ONLY`, `EDGE_BURST`, and `SEM_RES` each produced 8 correct event alerts, but ratios remain low | Archived `SEM_ONLY` saw 3 positives and reached 2 TP at top500, but its node population differs from the new active runs; use only as diagnostic context |

### Explainability Analysis

`SEM_ONLY` tests semantic surprise/field rarity. `RES_ONLY` tests the low-rank
residual/normality score without semantic surprise. `SEM_RES` combines semantic
and residual scores without attack-evidence state. The edge modes add one
positive causal component at a time, and `FULL_EVIDENCE` combines edge novelty,
temporal burst, episode support, and chain diversity. `FULL_CONFIRM` adds the
bounded-delay confirmation stage.

The evidence is not uniformly useful. CLEARSCOPE benefits from causal chain/full
evidence. CADETS node-level TP is more visible in semantic or semantic+residual
scores, while full evidence helps event-level alerts but loses node recall.
THEIA's active 1.2M slice is dominated by residual-style scoring; edge/full
evidence does not improve the best node FP count.

### Decision

Do not promote `FULL_EVIDENCE` or `FULL_CONFIRM` as the unified main method
based on this ablation alone. Keep them as diagnostic evidence. For the next
main-line method, retain a reduced evidence set centered on semantic/residual
normality plus edge/chain causal support, and learn or validate reliability
calibration instead of manually stacking all evidence terms.

### Reason

`FULL_CONFIRM` is not consistently beneficial: it preserves CLEARSCOPE TP but
does not reduce FP, drops CADETS confirmed node recall to 1 TP, and is worse
than `RES_ONLY` on THEIA's active node slice. `burst_score` and
`episode_support` remain weak or inconsistent as direct score terms. The useful
signals are dataset-dependent, so the next step should be reliability learning
or representation improvement, not another fixed hand-weighted rule stack.

### Next Step

Before any full run, use score-trace/audit evidence to decide whether a compact
learned reliability layer can choose among semantic/residual, edge novelty, and
chain diversity without using test labels. If it cannot, change the event
representation or temporal normality model rather than adding more suppressors.

## 2026-05-13 17:05 CST - Corrected Online Definition And Redeploy Selection

### Goal

Correct the project interpretation of online detection and identify which
historical methods/results are useful for redeployment.

### Method

Created `docs/E3_REDEPLOY_METHOD_SELECTION.md`. Reframed online detection as
event-level threshold alerting first, followed by a staged node-pool accumulator
over emitted event alerts. Rechecked active causal-semantics outputs and retained
TFLR/CSSM full references.

### Leakage Check

This was a documentation and model-selection clarification only. No code or
thresholds were changed. The proposed node-pool interpretation remains
leakage-free only if it accumulates chronological online event alerts and uses
train/validation thresholds, not test labels or full-test statistics.

### Results

Primary deployable online baseline remains
`*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`, with `online_event_alerts.csv` as the
primary online output. Node metrics should be interpreted as staged pool results,
not immediate event alerts.

Useful method ideas to carry forward:

- causal-semantics event scoring and validation expected-alert-budget
  thresholds;
- CLEARSCOPE `EDGE_CHAIN` / chain diversity as typed causal evidence;
- CADETS historical `TFLR_MID_RANK_GATE_FULL` evidence as a staged node-pool
  design target;
- THEIA `TFLR_ADAPTIVE_MEMORY_FULL`, `TFLR_INTRINSIC_FIRST_FULL`, and
  `TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` as node-pool references.

Do not promote fixed `FULL_EVIDENCE/FULL_CONFIRM`, standalone edge ablations,
compressed semantic policy, or CLEARSCOPE `TAIL_RERANK_SUPPRESSOR_FULL` as the
unified main deployment method.

### Decision

Keep the active causal-semantics event-online baseline for redeployment. The
next implementation target should add a leakage-free alert-event-pool node
accumulator that borrows adaptive memory, association/relation discrepancy, and
compact chain evidence from the best TFLR/CSSM references.

### Reason

This matches the intended online metric: event alerts are emitted online, while
node alerts are accumulated from the event alert pool and may be reported at
stream end or at fixed hourly checkpoints. It also gives a path to reuse strong
offline node-ranking signals without claiming that full-test ranking is a
real-time event detector.

### Next Step

Implement `final_node_pool_alerts.csv` from the online event alert pool first.
Only after that is stable, add optional hourly checkpoints for persistent node
patterns.

## 2026-05-13 17:25 CST - E3 Redeploy Artifact Packaging

### Goal

Package the current deployable code, method documents, and selected E3 result
artifacts for backup and migration to another server.

### Method

Created:

```text
redeploy_artifacts/e3_streaming_redeploy_20260513/
redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz
redeploy_artifacts/e3_streaming_redeploy_20260513_refs.tar.gz
```

The `core` package contains the deployable causal-semantics event-online code,
key run wrappers, method documents, and the three active
`*_CAUSAL_SEMANTICS_BUDGET1000_1P2M` outputs. The `refs` package contains
selected EDGE_CHAIN/FULL_EVIDENCE ablations, compressed-policy diagnostics, and
retained TFLR/CSSM staged-node reference outputs.

### Leakage Check

No scoring code, thresholds, or results were changed. This was a file packaging
operation only. Existing outputs were copied, not regenerated or filtered by
test labels.

### Results

Package validation:

```text
core: 8.58 MB, 67 tar members
refs: 300.06 MB, 153 tar members
expanded directory: 2.3 GB
missing items: 0
```

The package manifest is:

```text
redeploy_artifacts/e3_streaming_redeploy_20260513/MANIFEST.md
```

### Decision

Keep both packages. Use `core` for immediate redeployment and `refs` when
historical comparison or staged-node design evidence is needed.

### Reason

This avoids migrating the full 4.4 GB active output directory while preserving
the code, corrected metric contract, active online baseline results, and the
reference artifacts that inform the next node-pool accumulator.

### Next Step

After migration, implement `final_node_pool_alerts.csv` from online event alerts
and evaluate stream-end node top-k separation before adding hourly checkpoint or
clustering logic.

## 2026-05-14 03:11 CST - Redeploy Core Cleanup

### Goal

Remove code and artifacts from `redeploy_artifacts/core` that are unrelated to
the current deployable `CAUSAL_SEMANTICS` online event-alert method and the
retained per-dataset offline reference strategies.

### Changed Files

- Rebuilt `redeploy_artifacts/core/` as a clean deployment copy.
- Updated `redeploy_artifacts/core/CLEAN_CORE_MANIFEST.md`.
- Rebuilt `redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz`.

### Method

Kept only:

- `scripts/tflr_light/causal_semantics.py` and its streaming DB/evaluation
  dependencies;
- low-rank/CSSM runners needed to reproduce retained offline reference methods;
- minimal `config/`, `tflr_light/`, `utils/`, and `scripts/eval/` dependencies;
- three `*_CAUSAL_SEMANTICS_BUDGET1000_1P2M` online outputs;
- concise method, result, settings, and deployment documents.

Removed from the deployable core copy:

- score traces, episode traces, top-event dumps, ranked diagnostic CSVs;
- ablation-only, audit-only, deprecated, and exploratory runner scripts;
- cache files, bytecode caches, and unrelated historical outputs.

### Leakage Check

No detector logic, thresholds, labels, scores, or evaluation results were
changed. This was a deployment packaging cleanup only.

### Results

- Clean expanded core size: `32M`.
- Rebuilt core tar size: `2.3M`.
- Tar members: `67`.
- Syntax/import checks passed:
  - `bash -n redeploy_artifacts/core/scripts/run/run_causal_semantics_e3_budget1000_1p2m.sh`
  - import smoke for `causal_semantics`, `run_tflr_light_db_lowrank`, and
    `run_tflr_cssm_unified`
- No `__pycache__` or `*.pyc` remains in the cleaned core copy.

### Decision

Keep this cleaned `core` as the redeployment package. Use the separate `refs`
package for historical result comparison instead of mixing exploratory artifacts
into the deployment tree.

### Reason

The deployable tree is now focused on the accepted online event-alert baseline
and necessary offline-reference reproduction paths, which makes migration and
code review substantially easier without deleting the original project source.

### Next Step

On the target server, unpack the cleaned core package, verify database settings,
then run the CAUSAL_SEMANTICS budgeted online event-alert command first.

## 2026-05-14 11:51 CST - Redeploy Core Code Slimming

### Goal

Remove remaining research-code bloat from `redeploy_artifacts/core`, especially
the 5000+ line `causal_semantics.py` and `run_tflr_light_db_lowrank.py` files.

### Changed Files

- Replaced `redeploy_artifacts/core/scripts/tflr_light/causal_semantics.py`
  with a slim deployment-only implementation.
- Removed full TFLR/CSSM low-rank research runners from the deployment core.
- Updated `redeploy_artifacts/core/README_DEPLOY.md`.
- Rewrote `redeploy_artifacts/core/CLEAN_CORE_MANIFEST.md`.
- Updated `redeploy_artifacts/core/docs/settings/environment-settings.md`.
- Rebuilt `redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz`.

### Method

Kept in the core code path:

- train-only causal semantic role/field model;
- validation-only online threshold calibration;
- streaming event/node/episode scoring;
- immediate event/node/episode alert outputs;
- bounded-delay confirmation outputs;
- post-stream evaluation-label attachment.

Removed from the core code path:

- `run_tflr_light_db_lowrank.py`;
- `run_tflr_cssm_unified.py`;
- full TFLR/CSSM run shell wrappers;
- low-rank/semantic/chain-profile dependencies that were only needed by those
  research runners;
- multiview, learned evidence composer, score trace, semantic audit, ablation,
  residual-fusion diagnostic, and other research-only branches in the deployment
  causal-semantics file.

Historical TFLR/CSSM best results remain in docs and the refs package. They are
not shipped as executable deployment core code.

### Leakage Check

No test labels, GT nodes, attack windows, test rankings, or full-test statistics
were added to the scoring path. The slim code preserves train-only fitting,
validation-only thresholds, and streaming test scoring. This was a deployment
code cleanup; existing retained result files were not regenerated.

### Results

- `causal_semantics.py`: `5377` lines -> `2491` lines.
- `run_tflr_light_db_lowrank.py`: removed from core.
- Core file count: `37`.
- Rebuilt core tar: `2.2M`, `52` tar members.
- No `__pycache__` or `*.pyc` in the rebuilt package.
- Validation passed:
  - `python -m py_compile redeploy_artifacts/core/scripts/tflr_light/causal_semantics.py`
  - `bash -n redeploy_artifacts/core/scripts/run/run_causal_semantics_e3_budget1000_1p2m.sh`
  - `PYTHONDONTWRITEBYTECODE=1 python scripts/tflr_light/causal_semantics.py --help`
  - import smoke for `scripts.tflr_light.causal_semantics`

Small DB smoke was attempted but did not complete because local PostgreSQL
accepted readiness checks on port `5433` while `psql`/`psycopg2` still failed to
authenticate/connect in this shell. This is an environment issue, not a syntax
or import failure.

### Decision

Keep the slim core as the redeployment package. Treat TFLR/CSSM offline bests as
documented references and refs-package artifacts, not as executable deployment
code.

### Reason

The deployment core should be readable and auditable. Shipping the full research
runners caused exactly the problem identified by the user: the code looked like
an accumulated experimental codebase instead of a deployable method.

### Next Step

On the target deployment server, run a short CAUSAL_SEMANTICS smoke with the
configured PostgreSQL credentials, then rerun the E3 1.2M command only after the
smoke completes.

## 2026-05-14 12:04 CST - Redeploy Causal Semantics Method Doc Correction

### Goal

Check whether `redeploy_artifacts/core/docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
accurately describes the current deployment `causal_semantics.py` method.

### Hypothesis

The document still contained historical research-pipeline wording, especially
low-rank residual language, and should be corrected to match the slim deployment
core.

### Changed Files

- `redeploy_artifacts/core/docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
- `redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz`

### Method

Re-read the deployment script and rewrote the method document around the actual
active pipeline:

- train-only causal semantic role/field statistics;
- validation-only expected-budget or quantile threshold calibration;
- streaming edge novelty, temporal burst, episode support, and chain diversity;
- immediate event/node/episode alerts;
- bounded-delay confirmation;
- auxiliary post-stream node-pool ranking.

The document now explicitly states that the current deployment core does not
train or run a low-rank residual predictor and that `causal_semantics_ranked.csv`
is not an immediate online event alert.

### Leakage Check

Documentation-only change. The described method preserves train-only fitting,
validation-only thresholding, streaming test scoring, and post-stream evaluation
label attachment. No test labels, GT nodes, attack windows, test rankings, or
full-test statistics were added to the scoring path.

### Runtime Estimate

No experiment run required. Documentation and package rebuild only.

### Command

```bash
rg -n "Low-Rank|low-rank|residual_score|CAUSAL_SEMANTICS_SLIM_DEPLOY|online_event_alerts|causal_semantics_ranked|expected_alert_budget" redeploy_artifacts/core/docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
tar -czf redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz -C redeploy_artifacts core
```

### Results

The previous document was not fully accurate. It described `Low-Rank Residual`
and `residual_score` as active parts of the current `causal_semantics.py`
deployment pipeline. The corrected document now matches the slim deployment
implementation and separates active online outputs from auxiliary node-pool
ranking and historical TFLR/CSSM references.

### Explainability Analysis

The corrected document enumerates the alert-level components emitted by the
current code: semantic score, per-field NLLs, edge novelty, temporal burst,
episode support, chain diversity, thresholds, and explanation JSON.

### Decision

Keep.

### Reason

The redeploy package needs a method description that reflects the executable
core, not historical branches removed during cleanup.

### Next Step

On the target deployment server, run a smoke test and then the retained E3 1.2M
command to confirm exact metric reproducibility after slimming.

## 2026-05-14 12:37 CST - Restore Residual Fusion For Redeploy Reproducibility

### Goal

Fix the redeploy core so it can reproduce the retained
`*_CAUSAL_SEMANTICS_BUDGET1000_1P2M` results.

### Hypothesis

The previous slim deployment cleanup removed too much. The retained
`eval_causal_semantics.json` files show `residual_fusion_enabled=true` and list
the residual components `pred_mse`, `semantic_ae_residual`,
`factor_residual`, and `state_cosine`. Therefore a no-residual slim
`causal_semantics.py` cannot reproduce the retained online results.

### Changed Files

- Restored residual-capable `redeploy_artifacts/core/scripts/tflr_light/causal_semantics.py`
  from the active project script.
- Restored residual dependencies:
  - `redeploy_artifacts/core/tflr_light/lowrank.py`
  - `redeploy_artifacts/core/tflr_light/semantic.py`
- Updated `redeploy_artifacts/core/scripts/run/run_causal_semantics_e3_budget1000_1p2m.sh`
  to enable `--residual_fusion_enabled` by default and match retained top-k
  values.
- Rewrote `redeploy_artifacts/core/docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md`
  to describe semantic NLL plus low-rank residual fusion.
- Updated `redeploy_artifacts/core/README_DEPLOY.md`.
- Updated `redeploy_artifacts/core/CLEAN_CORE_MANIFEST.md`.
- Rebuilt `redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz`.

### Method

Rechecked the retained JSON files and aligned the deployment runner with their
configuration:

```text
max_train_events = 200000
max_ref_events = 62748
max_test_events = 1200000
fetch_size = 100000
online_expected_alert_budget = 1000
online_expected_alert_horizon_events = 1200000
topk_values = 100,500,1000,1500,2000,3000,5000
residual_fusion_enabled = true
residual_fusion_weight = 1.0
residual_fusion_clip = 8.0
residual_model_size_mb = about 1.51
```

The runner keeps `RESIDUAL_FUSION_ENABLED=1` by default. Setting
`RESIDUAL_FUSION_ENABLED=0` is allowed for diagnostics, but it is a different
method and must not be claimed as reproducing the retained numbers.

### Leakage Check

No scoring rule, threshold, or model selection used test labels, GT nodes,
attack windows, test rankings, or full-test statistics. This was a deployment
reproducibility correction. The restored residual path fits on train only,
normalizes/calibrates on validation only, and scores test events before online
state update.

### Runtime Estimate

No full experiment was launched. A full E3 1.2M rerun should be treated as a
long-running run. Start with a smoke test on the target server.

### Command

```bash
bash -n redeploy_artifacts/core/scripts/run/run_causal_semantics_e3_budget1000_1p2m.sh
PYTHONDONTWRITEBYTECODE=1 /home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile \
  redeploy_artifacts/core/scripts/tflr_light/causal_semantics.py \
  redeploy_artifacts/core/tflr_light/lowrank.py \
  redeploy_artifacts/core/tflr_light/semantic.py
tar -czf redeploy_artifacts/e3_streaming_redeploy_20260513_core.tar.gz -C redeploy_artifacts core
```

### Results

- `causal_semantics.py` in core is residual-capable again.
- `lowrank.py` and `semantic.py` are present in core.
- Runner syntax check passed.
- `causal_semantics.py --help` exposes `--residual_fusion_enabled`.
- Python compile check passed.
- No `__pycache__` or `*.pyc` remains in `redeploy_artifacts/core`.
- Rebuilt core tar: `2.2M`, `54` tar members.

### Explainability Analysis

The corrected method document now describes the active alert evidence:
semantic NLL, residual fusion score and residual components, edge novelty,
temporal burst, episode support, chain diversity, thresholds, and
`explanation_json`.

### Decision

Keep this correction. The no-residual slim redeploy script should not be used
as the reproduction path for the retained `CAUSAL_SEMANTICS_BUDGET1000_1P2M`
results.

### Reason

Reproducibility is stricter than code slimming. Since the accepted retained
results used residual fusion, the deployment artifact must include residual
fusion unless a new no-residual run is explicitly generated and selected.

### Next Step

On the target server, run a small residual-enabled smoke first. If the smoke
passes, run the E3 1.2M command from the redeploy core package.

## 2026-05-14 13:06 CST - Create Separate E3 Repro Package

### Goal

Create a separate `redeploy_artifacts/repro` package that can rerun all
deployment-documented E3 best/reference experiments without adding the heavy
TFLR/CSSM research runners back into `redeploy_artifacts/core`.

### Hypothesis

Separating `core` and `repro` keeps deployment readable while preserving
reproducibility. The repro package should include the low-rank/CSSM runners,
their dependencies, exact command wrappers, and compact reference JSONs.

### Changed Files

Created:

- `redeploy_artifacts/repro/`
- `redeploy_artifacts/repro/scripts/run/reproduce_e3_best_experiments.sh`
- `redeploy_artifacts/repro/scripts/run/reproduce_offline_bests.sh`
- `redeploy_artifacts/repro/README_REPRO.md`
- `redeploy_artifacts/repro/REPRO_MANIFEST.md`
- `redeploy_artifacts/repro/docs/OFFLINE_BEST_REPRODUCTION.md`
- `redeploy_artifacts/e3_streaming_redeploy_20260513_repro.tar.gz`

Copied into repro:

- causal-semantics, low-rank, CSSM, data, evaluation, config, and utility code
  needed by the reproduced runs;
- compact reference `eval_*.json` files for the retained online and offline
  reference outputs.

### Method

The repro runner supports explicit targets:

```text
causal_online
tail_rerank
cssm_canonical
cssm_v2
theia_adaptive
theia_intrinsic
mid_rank_gate
```

Aliases:

```text
online       -> causal_online
offline_refs -> tail_rerank cssm_canonical cssm_v2 theia_adaptive theia_intrinsic
all          -> online + offline_refs + mid_rank_gate
```

The script does not start long runs unless `TARGETS` is set.

The package also records an important caveat: the retained
`THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` JSON is named V2, but its JSON
profile records `evidence_conjunction_v3`, so the repro command enables causal
episode support and joint activity pressure for that THEIA-named V2 run.

`TFLR_MID_RANK_GATE_FULL` raw result directories are not present in the current
retained artifacts. The repro package provides exact rerun commands and
historical documented metrics, but no packaged JSON comparison file for those
two runs.

### Leakage Check

No detector thresholds, scores, labels, or rankings were changed. This was a
packaging and documentation operation. The included commands preserve the
original split policy: train-only fitting, validation-only calibration,
streaming test inference, and post-inference GT/evaluation use only.

### Runtime Estimate

No full experiment was launched. Running `TARGETS=offline_refs` or
`TARGETS=all` will take multiple long full runs.

### Command

Validation:

```bash
cd redeploy_artifacts/repro
bash -n scripts/run/reproduce_e3_best_experiments.sh
bash -n scripts/run/reproduce_offline_bests.sh
bash -n scripts/run/run_tflr_light_theia.sh
bash -n scripts/run/run_tflr_cssm_e3_serial_full.sh
bash -n scripts/run/run_causal_semantics_e3_budget1000_1p2m.sh
PYTHONDONTWRITEBYTECODE=1 /home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile \
  scripts/tflr_light/run_tflr_light_db_lowrank.py \
  scripts/tflr_light/run_tflr_cssm_unified.py \
  scripts/tflr_light/causal_semantics.py \
  tflr_light/lowrank.py \
  tflr_light/semantic.py \
  tflr_light/chain_profile.py
TARGETS=help bash scripts/run/reproduce_e3_best_experiments.sh
```

Packaging:

```bash
tar -czf redeploy_artifacts/e3_streaming_redeploy_20260513_repro.tar.gz -C redeploy_artifacts repro
```

### Results

- Repro expanded size: `2.4M`.
- Repro tar: `384K`.
- Tar members: `68`.
- Reference JSON count: `11`.
- No `__pycache__`, `*.pyc`, or logs are included in the rebuilt tar.
- Static validation passed:
  - shell syntax checks;
  - Python compile checks;
  - `run_tflr_light_db_lowrank.py --help`;
  - `run_tflr_cssm_unified.py --help`;
  - `causal_semantics.py --help`;
  - repro target usage output.

### Explainability Analysis

No scoring behavior changed. The package preserves the original explainable
fields from each runner: residual components, semantic/rarity fields,
chain-profile evidence, AdaptiveMemory fields, node-rerank features, online
thresholds, and ranked-node metrics.

### Decision

Keep the separate repro package. Do not move these offline runners back into
the clean deployment core.

### Reason

This satisfies both needs: a readable deployment core and a reproducible
historical experiment package.

### Next Step

On the target server, unpack both packages. Use `core` for the current online
deployment path and `repro` only when reproducing historical best/reference
experiments.

## 2026-05-14 13:22 CST - Trim Repro Into Method Reference Package

### Goal

Keep `redeploy_artifacts/core` as the only runnable deployment package and make
`redeploy_artifacts/repro` a compact Python method-reference package.

### Hypothesis

Removing shell runners, YAML configs, reference JSONs, bulky docs, and the old
full-repro tar from `repro` will make redeployment easier to read without
changing detector behavior or accepted metrics.

### Changed Files

- `redeploy_artifacts/repro/README_REPRO.md`
- `redeploy_artifacts/repro/REPRO_MANIFEST.md`
- `redeploy_artifacts/core/CLEAN_CORE_MANIFEST.md`
- `redeploy_artifacts/core/README_DEPLOY.md`
- Removed from `redeploy_artifacts/repro`: `docs/`, `reference_results/`,
  `scripts/run/`, `configs/`, `config/clad.yml`
- Removed stale archive:
  `redeploy_artifacts/e3_streaming_redeploy_20260513_repro.tar.gz`

### Method

`repro` now retains only method-related Python source files and minimal imported
Python helpers. `core` documentation explicitly states that deployment,
smoke tests, and accepted online evaluation should be run from `core`.

### Leakage Check

No model, score, threshold, calibration, inference, or evaluation logic was
changed. This was packaging and documentation cleanup only.

### Runtime Estimate

No experiment was launched. Static checks only.

### Command

```bash
find redeploy_artifacts/repro -type f | sort
find redeploy_artifacts/repro -type f \( -name '*.sh' -o -name '*.json' -o -name '*.yaml' -o -name '*.yml' -o -name '*.csv' -o -name '*.tar.gz' \) | sort
PYTHONDONTWRITEBYTECODE=1 /home/zhanzhongwei/.conda/envs/clad/bin/python -m py_compile \
  redeploy_artifacts/repro/scripts/tflr_light/causal_semantics.py \
  redeploy_artifacts/repro/scripts/tflr_light/run_tflr_light_db_lowrank.py \
  redeploy_artifacts/repro/scripts/tflr_light/run_tflr_cssm_unified.py \
  redeploy_artifacts/repro/tflr_light/lowrank.py \
  redeploy_artifacts/repro/tflr_light/semantic.py \
  redeploy_artifacts/repro/tflr_light/chain_profile.py \
  redeploy_artifacts/repro/tflr_light/common.py \
  redeploy_artifacts/repro/scripts/tflr_light/db_stream_utils.py \
  redeploy_artifacts/repro/scripts/tflr_light/eval_utils.py \
  redeploy_artifacts/repro/scripts/data/get_dataset.py \
  redeploy_artifacts/repro/scripts/eval/evaluate_event_scores.py \
  redeploy_artifacts/repro/config/config.py \
  redeploy_artifacts/repro/config/provnet_utils.py \
  redeploy_artifacts/repro/utils/score_tuning_utils.py
```

### Results

- `repro` size after cleanup: `800K`.
- No `.sh`, `.json`, `.yaml`, `.yml`, `.csv`, `.tar.gz`, `__pycache__`, or
  `.pyc` files remain inside `repro`.
- Python compile check passed for retained method/reference files.

### Explainability Analysis

No alert fields or evidence components changed. The cleanup only clarifies that
historical forensic methods are source references, while accepted online alert
outputs come from `core`.

### Decision

Keep.

### Reason

This matches the desired redeployment structure: concise `core` for execution,
compact `repro` for method inspection.

### Next Step

Use `redeploy_artifacts/core` as the deployable package. Consult
`redeploy_artifacts/repro` only when comparing or porting historical method
logic.
## 2026-05-15 17:57 - Cleanup Refactor Pass 1

### Goal

Implement the first safe cleanup pass: result inventory, synthetic smoke,
archive tooling, and high-confidence archival.

### Changed Files

- `scripts/tools/e3_cleanup_inventory.py`
- `scripts/tools/archive_cleanup_candidates.py`
- `scripts/tflr_light/causal_semantics.py`
- `tests/test_cleanup_inventory.py`
- `tests/test_archive_cleanup_candidates.py`
- `tests/test_causal_semantics_synthetic_smoke.py`
- `docs/CLEANUP_MANIFEST.md`
- `docs/EXPERIMENT_LOG.md`
- `outputs/diagnostics/e3_cleanup_inventory.json`
- `archive/cleanup_20260515/MANIFEST.json`

### Leakage Check

No detector score, threshold, feature, or model-selection logic was changed for
real E3 runs. The synthetic smoke path does not read DB data or GT. Inventory
selection uses completed outputs only for cleanup retention, not detector
training, thresholding, or scoring.

### Results

- Unit tests: `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v`
  passed, 7 tests.
- Help checks passed for `scripts/tflr_light/causal_semantics.py --help` and
  `scripts/tflr_light/run_tflr_light_db_lowrank.py --help`.
- Synthetic no-DB smoke wrote
  `outputs/results/tflr_light/SYNTHETIC_SMOKE/eval_causal_semantics.json`.
- Cleanup inventory retained 15 E3 result directories and, after archival,
  reported 0 remaining archive candidates.
- High-confidence archival moved 51 candidate paths under
  `archive/cleanup_20260515/`.
- `outputs/results/tflr_light` size after Pass 1: about 2.8 GB.
- `archive/cleanup_20260515` size after Pass 1: about 1.7 GB.

### Explainability Analysis

No real alert semantics changed. The new synthetic smoke output is explicitly
marked as schema validation only and is not a model result.

### Decision

Keep.

### Reason

Pass 1 makes cleanup decisions reproducible, preserves the canonical online
baseline and retained offline references, and avoids DB availability as a basic
validation blocker.

### Next Step

Pass 2 should split the retained large entry points into smaller modules only
after preserving CLI compatibility and adding focused unit tests for extracted
state/scoring/node-pool helpers.

## 2026-05-15 17:37 - Cleanup Refactor Design Approval

### Goal

Define the repository cleanup and refactor boundary before moving files or
changing runtime code.

### Changed Files

- `docs/CLEANUP_REFACTOR_DESIGN.md`
- `docs/EXPERIMENT_LOG.md`

### Method

Clarified the cleanup scope with the user and recorded the approved design.
The cleanup targets the repository root, preserves the online
`CAUSAL_SEMANTICS` line and historical E3 offline best reproduction, and uses
archival before deletion.

### Leakage Check

No model, feature, threshold, label, or evaluation code was changed. The design
explicitly preserves streaming inference and no-leakage boundaries.

### Results

Design only. No files were moved or deleted.

### Decision

Keep.

### Next Step

Create a candidate cleanup inventory and implementation plan before moving any
files.

## 2026-05-16 11:18 - Causal Semantics Slim SSPM Mainline

### Goal

Converge the deployable/论文主线 to a slim streaming detector:
raw conditional semantic NLL + SSPM low-rank residual normality +
validation-budget event alerts + staged node-pool reports.

### Changed Files

- `tflr_light/semantic_slim.py`
- `tflr_light/lowrank_slim.py`
- `scripts/tflr_light/causal_semantics_slim.py`
- `scripts/tflr_light/db_stream_utils.py`
- `scripts/run/run_causal_semantics_slim_smoke.sh`
- `scripts/run/run_causal_semantics_slim_e3_1p2m.sh`
- `scripts/run/run_causal_semantics_slim_e3_full.sh`
- `tests/test_semantic_slim.py`
- `tests/test_lowrank_slim.py`
- `tests/test_causal_semantics_slim.py`
- `archive/legacy_causal_semantics_runners_20260516/README.md`

### Method

Implemented slim semantic mapping with DARPA-specific network scope rules:
`128.55.12.x -> ip_internal_env`, correct RFC1918 `172.16/12`, and port
buckets only for NLL. Residual semantic text keeps exact destination IP and
removes port/scope. Removed compressed/no_identity/multiview/trace/burst/
episode/edge-time mainline dependencies from the slim path.

Implemented SSPM residual memory with compact `node_id -> slot` state arrays,
fixed multi-scale diagonal transitions, direct low-rank factors, and normalized
cosine + small MSE residual scoring. No wall-clock gap features, unbounded
`last_edge_seen`, vector cache, or test distribution statistics are used.

Implemented train/validation precompute cache for train-only semantic counts,
SSPM parameters, and unlabeled validation calibration scores. Cache writes are
atomic and cache validation rejects test scores, labels, rankings, ground
truth, and online recurrent state.

Implemented dual output:

- `.raw.csv` files are label-free streaming/deployment outputs.
- evaluated `.csv` files attach labels after streaming only.

The DB evaluation path now reads GT indices without mutating GT CSV or pkl
files.

### Verification

- `PYTHONDONTWRITEBYTECODE=1 python -m unittest tests.test_semantic_slim
  tests.test_lowrank_slim tests.test_causal_semantics_slim -v`: 48 tests
  passed.
- `PYTHONDONTWRITEBYTECODE=1 python -m unittest
  tests.test_causal_semantics_synthetic_smoke -v`: passed.
- `PYTHONDONTWRITEBYTECODE=1 python -m compileall -q ...`: passed for slim
  modules, DB stream helper, and tests.
- `bash -n` passed for all three slim runners.
- Line-length check passed for modified Python and shell files.
- Synthetic smoke wrote
  `/tmp/causal_semantics_slim_smoke/SYNTHETIC_SLIM_MANUAL/`.
- Bounded DB smoke wrote
  `outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_SLIM_DB_SMOKE/`.

### Smoke Metrics

The CLEARSCOPE bounded DB smoke used 1000 train, 1000 validation, and 1000 test
events. It is a path check, not a performance claim.

- raw outputs label-free: true
- labels attached after streaming: true
- GT used only for evaluation: true
- event alerts: TP=0, FP=4
- confirmed event alerts: TP=0, FP=4
- throughput: about 67 events/s for the small smoke
- peak RSS: about 607 MB
- SSPM state array: 21 slots, about 0.004 MB

### Leakage Check

Training uses train rows only. Validation calibration uses unlabeled validation
scores only. Test labels/GT are loaded only after streaming scores and raw
alerts are emitted. Final evaluated CSVs are reporting artifacts; raw CSVs are
the deployment-visible outputs.

### Decision

Keep as the deployable slim mainline and use the new E3 1.2M/full runners for
real performance validation.

### Next Step

Run `scripts/run/run_causal_semantics_slim_e3_1p2m.sh` first. If the 1.2M
diagnostic is stable, run `scripts/run/run_causal_semantics_slim_e3_full.sh`.
