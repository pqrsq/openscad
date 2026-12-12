# Dataset schema v2.0.0

Machine-readable definition: [`data/v2.0.0/schema.json`](../data/v2.0.0/schema.json) (JSON Schema
2020-12). Every included row is validated against it in gate **G1** — 100 % or the build fails.

## Record

One JSON object per line in `data/v2.0.0/dataset.jsonl`.

| field | type | meaning |
|---|---|---|
| `id` | string `^(main\|helical\|newnut):\d{4}$` | stable id: source file + zero-padded index in that file |
| `provenance` | object | where the row came from and what was done to it (see below) |
| `language` | `FA` \| `EN` | detected from the prompt (Arabic block + ZWNJ ⇒ FA) |
| `family` | enum | Screw, Nut, Screw+Nut, Gear, Pulley, Boolean/Hole, Prim-Cube, Prim-Cylinder, Prim-Sphere, Extrude |
| `task_type` | enum | fastener, gear, pulley, boolean, primitive, profile (derived from `family`) |
| `prompt` | string | the user turn, verbatim from the source |
| `code` | string | the assistant turn, verbatim from the source |
| `params` | object | parameters recovered from `code` (regex-level; the compiler is the authority) |
| `deps` | object | `includes`, `external`, pinned `bosl2{version,commit}`, `openscad{version,build}` |
| `validation` | object | per-record verdicts — compile, manifold, bbox, volume, param_checks, backend |
| `groups` | object | `program_uid` (sha256 of normalised code), `skeleton_id`, `twin_group` |
| `splits` | object | `split` ∈ {train, val, test_in_domain, test_ood}, `group_id` |
| `synthetic` | boolean | true if the row was machine-generated rather than owner-authored (none are, today) |

### `provenance`

```json
{"source_file": "versions/Current/V.1.5.0/data/dataset-shuffled.json",
 "source_index": 52, "source_record_id": "main:0052",
 "source_sha256": "…", "transforms": [{"op": "identity", "detail": "copied unchanged from source"}]}
```

* `source_sha256` = sha256(prompt + "\x00" + code). Gate **G8** re-reads the source file, compares
  the row at `source_index` byte-for-byte with the record, and recomputes this hash. A record whose
  origin cannot be re-proved does not ship.
* `transforms[].op` is closed: `identity`, `backend_fallback`, `dedup_keep`, `prompt_sync`,
  `code_repair`. Only `identity` and `backend_fallback` occur in v2.0.0 (no code was edited).

### `validation`

```json
{"compile": {"status": "COMPILED", "error_class": "NONE", "warnings": 0, "wall_ms": 2264,
             "cache_key": "…32 hex…", "cache_parts": {"normalization": "norm-v1",
             "bosl2_commit": "8158a705…", "openscad_build": "2025.01.19-wasm-…",
             "backend": "manifold", "render_flags": "..."}},
 "manifold": {"watertight": true, "n_bodies": 1, "verdict": "VALID"},
 "bbox": {"extents": [20.0, 20.0, 5.0]},
 "volume": {"mm3": 1570.8},
 "param_checks": [{"check": "volume_cylinder", "status": "PASS", "expected": 1570.8, "actual": 1570.8, "tolerance": 0.04}],
 "backend": "manifold"}
```

* `cache_key` = sha256(normalised code ǀ normalization version ǀ BOSL2 commit ǀ OpenSCAD build ǀ
  backend ǀ render flags). Change any component and the verdict is stale by construction; the
  pipeline never reuses a verdict whose key no longer matches.
* `backend` is the backend whose mesh **is** the record: `manifold` normally, `cgal` when the
  Manifold mesh was not watertight but the CGAL mesh is a valid solid. The Manifold result is kept
  in `validation.manifold` either way, so nothing is hidden by the fallback.
* `param_checks[].status` ∈ {PASS, FAIL, SKIP}. `SKIP` means "no analytic expectation exists for
  this family/parameter combination" — it is counted separately and never reported as a pass.

## Companion files (not part of the schema)

| file | contents |
|---|---|
| `dataset.jsonl` | included rows (schema above) |
| `quarantine.jsonl` | excluded rows + `exclusion{reason, detail, …}`, reason from a closed list |
| `pending_native.jsonl` | torx rows awaiting a native-CLI verdict (`PENDING_NATIVE`) |
| `split_train.jsonl`, `split_val.jsonl`, `split_test_in_domain.jsonl`, `split_test_ood.jsonl` | the frozen split |
| `manifest.sha256` | sha256 of every artefact above (gate G7) |
| `gates.json` | the acceptance table, with counts |
| `transform_log.jsonl` | one line per input row: outcome, reason, before/after hashes |
| `build_summary.json`, `split_summary.json` | counts and per-cell breakdowns |
| `geometry_triage.json` | the audit's 180 suspect rows, categorised |
| `cache/cgal_retest.jsonl` | CGAL verdicts for programs whose Manifold mesh was not watertight |

## Exclusion reasons (closed list)

`LICENSE_UNVERIFIED` · `PENDING_NATIVE` · `DEFECT_UNSUPPORTED_SPEC` · `DEFECT_DUPLICATE` ·
`DEFECT_GEOMETRY`

A new reason is a build failure, not a judgement call: the pipeline raises on anything outside this
list, so a novel failure mode cannot be absorbed into an existing bucket.
