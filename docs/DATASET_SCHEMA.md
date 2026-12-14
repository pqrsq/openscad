# Dataset schema v2.0.0

> **v2.0.1 delta (unrelased).** v2.0.1 inherits this schema and extends `validation` with the fields a
> native-admitted row needs. Nothing below changes; see "v2.0.1 additions" at the end of this file.
> The frozen `data/v2.0.0/schema.json` is never edited.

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

## v2.0.1 additions

v2.0.1 adds, and only adds:

```json
{"geometry_warrant": "kernel_native",
 "kernel_verdict": "KERNEL_OK",
 "native": {"verdict": "COMPILED", "openscad_version": "OpenSCAD version 2026.12.12",
            "openscad_build": "…", "openscad_build_sha256": "2507d65c…",
            "bosl2_commit": "8158a705…", "backend": "Manifold", "geometry_verdict": "VALID"},
 "native_kernel": {"id": "…uid…", "kernel_verdict": "POLYSET_UNVERIFIED",
                   "mesh_verdict": "CLOSED", "geometry_verdict": "POLYSET_UNVERIFIED",
                   "open_edges": 0, "nonmanifold_edges": 2, "evidence": "neutral",
                   "agrees_with_mesh_admission": true, "kernel_probe": "forced_kernel_wrap"}}
```

| field | type | meaning |
|---|---|---|
| `validation.backend` | `manifold` \| `cgal` \| **`native`** | `native` = the WASM build crashed; the row was admitted on a native-CLI verdict |
| `validation.compile.status` | +**`TOOLING_CRASH`** | the truthful WASM status of a native-admitted row. A schema `allOf` branch re-imposes `COMPILED` for every non-native backend, so the gate gained a branch, not a hole |
| `validation.native` | object | the native verdict the row was admitted on (verdict, toolchain, backend, geometry verdict) |
| `validation.geometry_warrant` | `kernel` \| `kernel_native` \| `mesh_only` | how the geometry verdict was earned — `mesh_only` means STL closure alone, never "kernel-verified" |
| `validation.kernel_verdict` | string \| null | the kernel's own words, e.g. `KERNEL_OK`, `POLYSET_UNVERIFIED` |
| `validation.native_kernel` | object \| null | native program verdict attached to a PolySet row: `evidence` is `neutral` (nothing new) or `against` (contradicts the admission, escalated), and `kernel_probe` marks a verdict from a forced-wrap verification copy — admissible only to disprove, never to upgrade |

`validation.additionalProperties` stays **`false`**. Every new field is declared with a type or a
closed enum, so a future field cannot drift in unnoticed; that is the only reason the schema is worth
validating against at all.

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
| `build_summary.json → build_host` | `{system, release, machine, python, libc}` of the *build* machine. Analytic `expected` values come from that platform's libm, so a corpus reproduces byte-exactly on the platform that built it and to ≤1 ULP elsewhere (see `docs/EVALUATION.md §2.1`). Versions published before this field (v2.0.0, v2.0.1) carry their platform in `docs/DATASET_CHANGELOG.md` instead. |
| `geometry_triage.json` | the audit's 180 suspect rows, categorised |
| `cache/cgal_retest.jsonl` | CGAL verdicts for programs whose Manifold mesh was not watertight |

## Exclusion reasons (closed list)

`LICENSE_UNVERIFIED` · `PENDING_NATIVE` · `DEFECT_UNSUPPORTED_SPEC` · `DEFECT_DUPLICATE` ·
`DEFECT_GEOMETRY`

A new reason is a build failure, not a judgement call: the pipeline raises on anything outside this
list, so a novel failure mode cannot be absorbed into an existing bucket.
