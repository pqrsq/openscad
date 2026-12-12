# Evaluation — metrics, tolerances, backend policy

The v1.3 harness decided PASS by **string matching**. That is why `nut_001` — a prompt asking for a
nut, answered with `screw(spec="M8", length=40, head="hex")` — scored a pass
(`audit/eval_gaps.md`). v2 replaces it with measurement; string matching survives only as a smoke
test (`harness.py --smoke`), and a smoke result is never a verdict.

## 1. What a generation must satisfy to count as PASS

In order, first failure wins:

| # | check | rejection reason |
|---|---|---|
| 1 | compiles on the pinned toolchain | `COMPILE_ERROR` / `TOOLCHAIN_CRASH` / `MISSING_LIBRARY` |
| 2 | the top-level object is not empty (the `Current top level object is empty` path) | `EMPTY_OBJECT` |
| 3 | geometry loaded | `NO_GEOMETRY` |
| 4 | volume > 1e-6 mm³ | `ZERO_VOLUME` |
| 5 | every bbox extent > 1e-6 mm | `DEGENERATE_BBOX` |
| 6 | bbox max ≤ 5 000 mm | `OUT_OF_SCALE` |
| 7 | watertight and winding-consistent under the declared backend | `NOT_WATERTIGHT` / … |
| 8 | every applicable analytic parameter check passes (§2) | `CHECK_FAILED` |
| 9 | every `spec=` names a fastener that exists in the pinned BOSL2 tables | domain lint |

Steps 2, 4 and 5 exist because of a specific failure the project shipped: eight programs whose
prompts ask for a part BOSL2 cannot build compile *successfully* and produce nothing. They are now
regression fixtures (`scripts/eval/tests/test_harness.py`, `harness.py --fixtures`).

## 2. Analytic checks and their tolerances (gate G4)

`tolerance` = allowed relative error against the analytic expectation.

| family | check | tolerance | why this number |
|---|---|---|---|
| Prim-Cube | volume = a·b·c; bbox per axis | 1 % / 2 % | exact solid, only float noise |
| Prim-Cylinder | volume = πr²h | 4 % | `$fn` facets shrink the area by up to 1/n; 4 % covers `$fn` ≥ 32 |
| Prim-Cylinder | bbox = 2r, 2r, h | 2 % / 1 % | facets inscribe the circle |
| Prim-Sphere | volume = 4/3·πr³ | 6 % | facet deficit grows with `$fn`; 6 % covers `$fn` ≥ 48 |
| Extrude | bbox_z = height | 1 % | the 2-D profile area is not recoverable from the code |
| Gear | tip diameter = (z+2)·module | 6 % | BOSL2 addendum = 1·module; 6 % absorbs tooth tip chamfer |
| Gear | pitch diameter = z·module | exact (1e-9) | arithmetic identity, not a measurement |
| Nut (hex) | bbox = ISO 4032 across-flats | 8 % | BOSL2 follows the metric nut table; 8 % covers chamfer |
| Nut (square, or `nutwidth` given) | — | SKIP | no standard table applies; documented, counted, not passed |
| Screw | length·0.95 ≤ bbox_z ≤ 2·length | band | head height varies by type; a **sanity band**, not metrology |
| Boolean/Hole | volume < 0.95 · bbox volume | 5 % | a boolean must actually remove material |

`SKIP` is reported separately in `gates.json` (`G4_param_checks.checks.SKIP`). A skipped check is
never counted as a pass — the gate states both numbers.

## 3. Backend policy

* Verdicts are measured on the **Manifold** backend (the default of OpenSCAD 2025.01.19).
* BOSL2 thread geometry is not always watertight under Manifold. Such a program is re-rendered with
  **CGAL**; if CGAL yields a valid solid, the row is **included** with `backend: "cgal"` and the
  Manifold result preserved in `validation.manifold`. The audit measured that ~92 % of these
  convert (`audit/backend_sensitivity.json`).
* If a program is invalid under both backends it is quarantined with `DEFECT_GEOMETRY`.
* No verdict in this repository may be quoted without its backend. "Watertight" alone is not a
  measurement; "watertight on CGAL, not on Manifold" is.

## 4. Toolchain lock (regression-tested)

| component | pin | where enforced |
|---|---|---|
| BOSL2 | commit `8158a705…`, `BOSL_VERSION [2,0,791]` | `third_party/BOSL2/`, `schema.json` `deps.bosl2`, `deps.bosl2.commit` is a JSON-Schema `const` |
| OpenSCAD | 2025.01.19 WASM (`openscad-wasm-prebuilt@1.2.0`) | `validation.compile.cache_parts.openscad_build` |
| Python deps | `requirements.txt` (trimesh 4.5.3, numpy 2.1.3, manifold3d 3.5.5, networkx 3.4.2, jsonschema 4.23.0) | `requirements.txt`, `audit/workspace/PIN.json` |
| Runtime (model) | `Modelfile.chat`: temperature 0, single user turn, no baked SYSTEM line, `Qwen2.5-7B-Instruct.Q8_0.gguf` | `scripts/eval/tests/test_harness.py::TestRuntimeLock` |

A changed pin changes every `cache_key`, so stale verdicts cannot survive a bump: the pipeline
re-renders what the key no longer covers.

## 5. How to run

```bash
make test          # unit tests incl. the 8 defect fixtures (must be rejected) and the runtime lock
make eval          # calibration: the dataset's own answers must all PASS; fixtures must all FAIL
make v2-verify     # G9(ii): 50 programs, fixed seed, stratified by family and backend
```

Model output is scored with:

```bash
python scripts/eval/harness.py --generations out/model_completions.jsonl
```

where each line is `{"id": "<record id>", "code": "<generated OpenSCAD>"}`. The harness reports a
`pass` rate plus a rejection-reason histogram and writes `data/v2.0.0/eval_report_generations.json`.

Calibration artefacts committed with v2.0.0:

| run | result | file |
|---|---|---|
| gold answers, 120-row stratified slice | **120/120 PASS** | `eval_report_gold_calibration.json` |
| the 11 known defect programs | **11/11 rejected** (`EMPTY_OBJECT`) | `eval_report_negative_fixtures.json` |

The full gold run over all 3,519 rows is available (`--limit 0`, ≈2.5 h of rendering) but is not
required: gate G9(i) already rebuilds every committed number from the cache.

## 6. What is *not* measured yet

* **No model was run for v2.0.0.** The GGUF is not in this repository and no generation log exists.
  The harness is model-agnostic and calibrated on gold answers only; any accuracy claim still needs
  a generation file.
* **Printability** (wall thickness, overhang, fit, meshing) is out of scope — the project's
  long-term signature, not a v2.0.0 deliverable.
* **Semantic task success** beyond parameters: a `screw` answering a `nut` prompt is caught only if
  a family classifier is applied to the output. `synthetic`/family agreement is not yet scored;
  see `ROADMAP.md` (item 4).
