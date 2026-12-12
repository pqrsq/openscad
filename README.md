# OpenSCAD bilingual dataset (Persian / English)

Natural-language → valid, parametric, mechanically correct OpenSCAD models (BOSL2-preferred), for
mechanical parts: screws, nuts, gears, pulleys, primitives and boolean operations.

**Current phase: data and evaluation only. No training happens in this repository.**

| what | where |
|---|---|
| **Dataset v2.0.0 (current)** | `data/v2.0.0/dataset.jsonl` — 1 row per line, schema in `data/v2.0.0/schema.json` |
| Dataset card (what it is, what it is not) | `docs/DATASET_CARD.md` |
| Schema reference | `docs/DATASET_SCHEMA.md` |
| What changed and why | `docs/DATASET_CHANGELOG.md` |
| How it is measured | `docs/EVALUATION.md` |
| What comes next | `docs/ROADMAP.md` |
| Audit that produced v2.0.0 | `audit/AUDIT_REPORT.md`, `audit/METHODS.md` |
| Historical datasets (immutable) | `versions/` — never edited; `data/v2.0.0/` is derived from it |

## Quick start

```bash
git clone <this repo> && cd openscad
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

make v2            # build, split and validate data/v2.0.0 (uses the committed compile cache)
make v2-verify     # G9(ii): re-render 50 stratified programs, assert the verdicts still hold
make test          # harness unit tests (defect fixtures must be rejected)
make eval          # harness calibration on the gold answers
```

Reproducing without the cache (slow, needs the toolchain, ~2 CPU-hours):

```bash
make audit-full    # recompile every unique program from scratch
```

## What the numbers mean

Every record carries its own verdict — which compiler build, which backend, which cache key:

```json
{"id": "main:0052", "validation": {"backend": "manifold",
  "compile": {"status": "COMPILED", "cache_key": "…", "cache_parts": {"openscad_build": "2025.01.19-wasm-…"}},
  "param_checks": [{"check": "volume_cylinder", "status": "PASS"}]}}
```

* **Compile ≠ valid ≠ printable.** A program can compile cleanly and produce nothing
  (`Current top level object is empty`) — the harness treats that as a hard failure.
* **The backend is part of the verdict.** BOSL2 thread geometry is not always watertight under
  Manifold; such rows are included with `backend: "cgal"` and the Manifold result preserved.
* Rows that cannot pass are **quarantined with a reason**, never deleted:
  `data/v2.0.0/quarantine.jsonl` and `data/v2.0.0/pending_native.jsonl`.

## Licensing

Code: Apache-2.0 (`LICENSE`). Data: CC BY 4.0 (`DATA_LICENSE.md`). Third-party notices: `NOTICE`
(BOSL2 is BSD-2-Clause and is vendored at a pinned commit in `third_party/BOSL2/`).

## Repository layout

```
data/v2.0.0/        the dataset, splits, quarantine, gates and manifest  (build outputs, committed)
scripts/v2/         build → split → validate → verify pipeline
scripts/eval/       evaluation harness + unit tests
docs/               dataset card, schema, changelog, evaluation, roadmap, charter
audit/              the read-only audit that produced v2.0.0, plus its compile cache
third_party/BOSL2/  pinned dependency (BSD-2-Clause), vendored for reproducibility
versions/           historical dataset versions — immutable
```
