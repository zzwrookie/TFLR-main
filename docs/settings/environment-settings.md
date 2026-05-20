# Environment Settings

## Scope
This document reflects the current TFLR-Light pipeline in this repository:

- PostgreSQL-backed global chronological event streaming
- lightweight hashed semantic encoding
- leakage-free low-rank latent prediction
- streaming event-by-event node aggregation and propagation
- node-level evaluation against ground truth

The old AE / causal state-space / Hawkes / stage-2 and THEIA semantic-rescue branches are not part of the current executable mainline.

## Suggested Environment
```bash
conda create -n clad python=3.12
conda activate clad
```

## Core Dependencies

The tested environment is `/root/miniconda3/envs/clad`.

Required Python packages:

- `numpy`
- `pandas`
- `psycopg2`
- `pyyaml`

## Run

```bash
bash scripts/run/run_tflr_light_theia.sh
```

The current script expects PostgreSQL database `theia_e3` and uses:

- `CLAD_DB_HOST=localhost`
- `CLAD_DB_USER=postgres`
- `CLAD_DB_PASSWORD=...`
- `CLAD_DB_PORT=5432`

Provide `CLAD_DB_PASSWORD` from the shell environment. Do not write real
passwords into code, config, or markdown.

## Troubleshooting

Issue: `psycopg2.connect()` reports peer authentication failure.

Solution:
- Check your PostgreSQL auth method and user permissions.
- If needed, follow the PostgreSQL auth fix linked in the older project notes or configure a password-authenticated local user.

Issue: `psycopg2.connect()` cannot find the Unix socket.

Solution:
- Make sure PostgreSQL is running.
- If your server uses a non-default socket directory, set `cfg.database.host` to that directory path.
