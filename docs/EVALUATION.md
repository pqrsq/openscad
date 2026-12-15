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
| 7 | **kernel verdict and mesh agreement** under the declared backend (§3): kernel valid **and** mesh closed | `NOT_WATERTIGHT` / `MESH_KERNEL_DISAGREE` / `POLYSET_UNVERIFIED` / `KERNEL_INVALID` |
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

### 2.1 Cross-platform determinism of computed expectations

`expected` values are computed in floating point by the build platform's libm. glibc (Linux) and
MSVCRT (Windows) may disagree by one unit in the last place, so a corpus rebuilt on another platform
can differ in those numbers and in nothing else.

Measured instance (v2.0.0 built on Linux/glibc 2.36, rebuilt on Windows 11/MSVCRT):

| | |
|---|---|
| `main:0992` `volume_prism` expected | `4419.417382415922` → `4419.4173824159225` |
| difference | `9.095e-13 mm³`, i.e. **1 ULP** (`2.06e-16` relative) |
| declared tolerance | `0.03` (3 %) |
| difference as a fraction of the tolerance | `~7e-15` |

Consequences:

* **Gate conclusions are unaffected.** G4 compares the *measured* volume with the expectation inside a
  3 % band; a 1-ULP shift in the expectation moves that band by ~1e-16 relative. Every check keeps its
  status.
* **`G9(i)` is a same-platform claim.** For a corpus containing computed expectations, byte-identical
  reproduction holds on the platform that built it, and to within ≤1 ULP elsewhere. The platform is
  recorded in `build_summary.build_host` (`system`, `release`, `machine`, `python`, `libc`).
* **A byte diff across platforms is not automatically a defect.** `compare.py` prints the differing
  keys and values; a difference of ≤1 ULP in a computed `expected` is platform noise, not drift. A
  numeric-tolerance mode that reports `ULP: 1` automatically, and quantising `expected` to a documented
  precision from the next version onward, are both on the roadmap — the second removes the class.

## 3. Backend policy — two verdicts, not one

* Verdicts are measured on the **Manifold** backend (the default of OpenSCAD 2025.01.19).
* BOSL2 thread geometry is not always watertight under Manifold. Such a program is re-rendered with
  **CGAL**; if CGAL yields a valid solid, the row is **included** with `backend: "cgal"` and the
  Manifold result preserved in `validation.manifold`.
* If a program is invalid under both backends it is quarantined with `DEFECT_GEOMETRY`.
* No verdict in this repository may be quoted without its backend. "Watertight" alone is not a
  measurement; "watertight on CGAL, not on Manifold" is.

### 3.1 `is_watertight` is not a verdict (owner smoke test, 2026-12-12)

`main:0009`, rendered natively on Windows 11 with OpenSCAD nightly 2026.12.12, prints

    Top level object is a 3D object (manifold):
       Status:     NoError
       Genus:      0
       Vertices:   1085
       Facets:     2166

and the STL it writes loads in trimesh as 1061 vertices / 2166 faces, `is_watertight = False`,
euler 26, **open_edges = 0**, nonmanifold_edges = 24.  The same holds for the OFF export.  The kernel
kept 1085 vertices and called the solid valid; the export welded 24 coincident-but-distinct vertices,
so 24 edges are shared by more than two faces.

A mesh with `open_edges == 0` is **closed** — no face is missing.  `is_watertight` additionally
demands that every edge belongs to exactly *two* faces, which is false for a solid that touches
itself tangentially.  So the criterion is now two-sided:

| | meaning |
|---|---|
| **kernel verdict** | what OpenSCAD's backend printed (`manifold / NoError`, `Nef polyhedron / Simple: yes`, …) |
| **mesh verdict** | what the exported triangles say, with closure (`open_edges`) as the property that matters |

A row is a PASS only when the kernel says valid **and** the mesh is closed
(`KERNEL_OK_WATERTIGHT` or `KERNEL_OK_WELDED_SEAM`).  The welded case is recorded, never hidden:
`mesh_verdict: "WELDED_SEAM"`, with `open_edges`, `nonmanifold_edges` and `euler_number` in the row.
A kernel-valid model whose export *is* open is `MESH_KERNEL_DISAGREE` and goes to the owner.

### 3.2 What this says about the published v2.0.0 backend split

The audit moved 78 programs (176 rows) to CGAL on the strength of `is_watertight` alone.
`make recheck-geometry` re-rendered all 78 with the pinned toolchain and measured them again
(`reports/watertight_recheck.json`):

| | count |
|---|---|
| programs re-measured | 78 |
| kernel verdict `manifold / NoError` | 77 |
| kernel verdict absent (raw `PolySet`) | 1 |
| **`open_edges > 0` — a real hole** | **0** |
| mesh verdict `WELDED_SEAM` (closed, not 2-manifold) | 77 |

Not one of the 78 has a hole.  The CGAL reclassification was caused by an export artefact, not by a
geometry defect — including the 4 programs that CGAL also called non-watertight (they are closed
too, with 1–4 non-manifold edges).  `data/v2.0.0` is frozen, so its `backend` fields are unchanged;
undoing the split is a v2.0.1 decision and needs the owner.

### 3.3 A PolySet top-level object has no kernel verdict at all

`main:0064` (Gear) exports as

    Top level object is a 3D object (PolySet):
       Convex:       no
       Triangles:    4120

with an empty CGAL cache: a direct `polyhedron()` bypasses the kernel, so OpenSCAD prints a census
and **no topology verdict**.  Silence is not a pass.  Such a row is `POLYSET_UNVERIFIED` (closed
mesh) or `POLYSET_OPEN` (open mesh) and must be escalated; it never counts as a PASS, however
perfect its mesh looks.

Scale of the issue in v2.0.0, measured over the 2,295 compiled programs
(`audit/compile_results.jsonl`):

| kernel census | programs | mesh watertight | published as |
|---|---|---|---|
| `manifold` | 1,132 | 1,055 | included (1,055) · re-rendered with CGAL (77) |
| `PolySet` — no kernel verdict | **1,163** | 1,162 | included on **mesh evidence only** (1,162) · 1 re-rendered |
| **total** | **2,295** | | |

So roughly half the corpus was admitted with mesh-only evidence: **1,883 rows rest on a kernel
verdict, 1,636 on STL closure alone** (G3 reports this as `warrant`).  **This is not closable by
re-rendering.**  A native sweep of all 1,163 PolySet programs returned `POLYSET_UNVERIFIED` for every
one of them: they are direct polyhedra (BOSL2 VNF output), and OpenSCAD does not invoke CGAL or
Manifold for them on any toolchain.  The only way to a kernel verdict is to force the kernel path
(`render()`) around a *verification copy* — which measures a transformed program, so
`scripts/native_retest.py --force-kernel-wrap` tags such rows (`kernel_probe: "forced_kernel_wrap"`)
and `build.py` accepts them **only as evidence against a row**: they can demote or escalate, never
upgrade `mesh_only` to `kernel_native`.  Extra evidence may remove a row from the corpus; it cannot
improve the label of a row it did not measure.  In v2.0.1 every included row
carries the label explicitly (`validation.geometry_warrant`: `kernel` / `kernel_native` / `mesh_only`),
a program that stays PolySet even natively is recorded as `POLYSET_UNVERIFIED` with the native verdict
attached, and `build_summary.geometry_disputes` counts any native verdict that contradicts the
mesh-only admission.  Closing the gap for good would mean changing the programs (a `render()`
wrapper is a code transform, so it needs provenance and a prompt-sync check), not changing the
measurement — see `docs/WINDOWS.md`.

### 3.4 User-library contamination is a reproducibility hazard

OpenSCAD always searches its user library directory, and `OPENSCADPATH` only prepends to it. The
owner's box has `pulley-generator.scad` there, so a pulley row that fails everywhere else **renders
locally** (`manifold / NoError / Genus 3 / Vertices 5451 / Facets 10910`). A verdict produced that
way depends on a file that is not in this repository.

`scripts/native_retest.py` therefore runs a canary before any sweep — a program that includes
`pulley-generator.scad`, a library deliberately **not** vendored. If the canary resolves, the machine
has a user library on the path and the sweep is refused (overridable with `--allow-user-libraries`,
which records `isolation.user_library_leak: true` in every row, plus every absolute path OpenSCAD
mentioned that lies outside the repository). BOSL2 is vendored at the pin, so a clean machine needs
nothing outside the repo.

## 4. Leakage (gate G6) — formal definition

This section is the prose mirror of `gates.json → gates.G6_no_leakage`; the numbers below are the
committed v2.0.0 values, not illustrations.

A split is leakage-free when **all four** of the following hold:

1. **No shared programs.** No normalized program appears in more than one split
   (`programs_spanning_splits = 0`). "Program" means the normalized code hash, not the file.
2. **No straddling twins.** A twin pair — two rows whose programs are equal up to numeric
   substitution or language of the prompt — is **atomic**: both rows land in the same split
   (`twins_spanning_splits = 0`).
3. **No numeric instantiation shared.** No numeric instantiation of a program (same skeleton,
   different dimensions) appears in two splits. This is the stricter form of (1): it is not enough
   to move the file, the *task* must move with it.
4. **OOD skeletons are 100 % disjoint.** Skeleton families in `test_ood` share no skeleton with
   train, val or `test_in_domain` (`skeletons_spanning_ood_and_rest = 0`). OOD means unseen task
   family, and a family seen in training is not OOD no matter how the prompt is worded.

And one equality that is **not** a violation:

5. **In-domain skeleton overlap is 100 % BY DESIGN.** Every `test_in_domain` row
   (`in_domain_rows_whose_skeleton_is_in_train = 235`, `in_domain_skeleton_overlap_pct = 100.0`)
   shares its prompt skeleton with a train row, and `in_domain_rows_with_train_program = 0`
   says none of them shares a *program*. `test_in_domain` measures whether the model still solves a
   task family it has seen when the numbers change; requiring disjoint skeletons there would make
   it a second OOD set and delete the only in-distribution generalisation measurement we have.
   The split summary states the same thing in one line: *"in-domain rows share a prompt skeleton
   with train BY DESIGN; they share no program, no twin and no numeric instantiation."*

Consequence for reporting: `test_in_domain` is an **interpolation** score and `test_ood` an
**extrapolation** score. They are not comparable and must never be averaged into one number.

## 5. Toolchain lock (regression-tested)

| component | pin | where enforced |
|---|---|---|
| BOSL2 | commit `8158a705…`, `BOSL_VERSION [2,0,791]` | `third_party/BOSL2/`, `schema.json` `deps.bosl2`, `deps.bosl2.commit` is a JSON-Schema `const` |
| OpenSCAD | 2025.01.19 WASM (`openscad-wasm-prebuilt@1.2.0`) | `validation.compile.cache_parts.openscad_build` |
| Python deps | `requirements.txt` (trimesh 4.5.3, numpy 2.1.3, manifold3d 3.5.5, networkx 3.4.2, jsonschema 4.23.0) | `requirements.txt`, `audit/workspace/PIN.json` |
| Runtime (model) | `Modelfile.chat`: temperature 0, single user turn, no baked SYSTEM line, `Qwen2.5-7B-Instruct.Q8_0.gguf` | `scripts/eval/tests/test_harness.py::TestRuntimeLock` |

A changed pin changes every `cache_key`, so stale verdicts cannot survive a bump: the pipeline
re-renders what the key no longer covers.

## 6. How to run

```bash
make test              # unit tests: defect fixtures, runtime lock, kernel+mesh verdicts, native runner
make eval              # calibration: the dataset's own answers must all PASS; fixtures must all FAIL
make v2-verify         # G9(ii): 50 programs, fixed seed, stratified by family and backend
make recheck-geometry  # re-measure the 78 "non-watertight" programs (§3.2) -> reports/
make native-smoke      # one torx row on a *native* OpenSCAD (owner machine); see §3.1
make native            # the full 236-row native sweep -> build/native/native_results.jsonl
python scripts/native_retest.py --summarise build/native/native_results.jsonl   # coverage report
python scripts/native_retest.py --poly-set-gap --jobs 4 --openscad <native binary>  # the 1,163
python scripts/native_retest.py --poly-set-gap --force-kernel-wrap --jobs 4 --openscad <native binary>
                                                                                  # optional probe: evidence against only
python scripts/tasks.py v2 --version 2.0.1 --accept-native                      # no make needed
```

On Windows (no `make`), `docs/WINDOWS.md` has the complete runbook built on `scripts/tasks.py`.

A sweep is publishable only when `--summarise` reports `complete: true` with no problems: every
pending row covered, no duplicates, the vendored BOSL2 pin on every row, toolchain identity present,
and measured geometry on every COMPILED row. Gate **G10_native_coverage** enforces the same thing at
build time and is `SKIP` (not `PASS`) for a version that has no native verdicts at all.

`make native-smoke` / `make native` need a native OpenSCAD (`OPENSCAD="C:/Program Files/OpenSCAD/openscad.exe"`);
they write to `build/native/` only, and they refuse to run while a user library directory is on the
search path (§3.4).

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

Reports from re-measurements live in `reports/` (`watertight_recheck.json`, `pulley_provenance.json`);
they are evidence for v2.0.1 decisions, not dataset artefacts, and `data/v2.0.0` is not touched by
producing them.

The full gold run over all 3,519 rows is available (`--limit 0`, ≈2.5 h of rendering) but is not
required: gate G9(i) already rebuilds every committed number from the cache.

## 6b. Baselines B0/B1 — the pre-registered comparison (2026-12-12)

`scripts/eval/baseline.py` runs the "do we even need fine-tuning?" experiment. It is separate from
`harness.py` (which scores a generation file): this module *generates*, then scores with the same
`evaluate_one`, so the tolerances and the classify order are shared and cannot drift apart.

**Definition of the metric.** A case passes when the generated program compiles on the pinned native
toolchain, produces a non-degenerate solid, and every analytic check that applies to its family
passes (bbox / volume / length band / across-flats / material-removed — §2 tables). Checks that do
not apply are `SKIP`, never a pass. `UNTESTABLE` (no renderer) is removed from the denominator and
counted separately: an environment failure is not a model failure.

**Baselines.**

| id | what it is |
|---|---|
| B0 | zero-shot: the prompt exactly as published, one instruction line, empty system message |
| B1 | 3 few-shot examples from `split_train` (same family, same language where possible) + 3 BOSL2 documentation extracts from the pinned vendored source + compile-repair loop, max 3 iterations, every attempt logged |
| B2 | `qwen2.5-coder` variant of B1 — deferred until a scope is approved |
| B3 | NL → JSON spec → deterministic BOSL2 assembler for gear/nut/screw families — built, schema v2, measured with perfect extraction (round 12, re-measured round 13); no model involved |

**Guarantees the runner enforces** (each has a regression test):

* preflight hashes every split file against `manifest.sha256` and the test files against
  `gates.json → G7`; mismatch ⇒ abort before the first token;
* every prompt is checked against all test rows for program uid, twin group, skeleton+instantiation,
  quoted program, verbatim prompt — abort on any hit;
* few-shot examples come only from `split_train`;
* the runtime lock (`temperature 0`, `seed 0`, `top_p 1`, `top_k 1`, one turn, empty system) is
  re-verified on every request, and the lock's hash is recorded in every case;
* `test_in_domain` and `test_ood` are reported separately, never averaged; every rate carries a
  Wilson 95 % interval;
* stub output is refused by `aggregate()` — plumbing is never evidence.

**Pre-registration.** `experiments/preregistration.json` holds the decision rule and may be edited by
the owner *before* a run; the file's sha256 is recorded in every case and summary. Default: best
baseline ≥ 80 % `test_in_domain` **and** ≥ 50 % `test_ood` ⇒ prefer hybrid/RAG and skip LoRA;
otherwise LoRA is justified and a Task 4 plan is proposed for separate approval.

**Repair cost** is reported per baseline: mean attempts, cases that needed repair, cases repaired to
pass, prompt/completion tokens and wall-clock spent on repairs, and the count of attempts by index.

**B3 (hybrid assembler) is measured, not argued.** `prototypes/assembler/` emits OpenSCAD from a
versioned JSON spec (v2) for spur gear / metric screw / hex nut, and `ceiling.py` derives a spec for
every gold row in those families, renders the assembler's output with the pinned toolchain and
compares the geometry to the row's recorded geometry inside declared tolerances (1 % bbox, 2 % volume
— tighter than any G4 band for these families).

Measured on v2.0.1: **2,711 / 2,985 rows = 90.8 %** (95 % CI 89.7–91.8) end-to-end; of the 1,618
distinct programs the toolchain produced, **all matched** (100 %). Per family: Gear 1,363/1,369
(99.6 %), Screw 942/1,180 (79.8 %), Nut 406/436 (93.1 %). 2,983 of 2,985 rows yield a spec. The 274
that do not match are 236 torx screws whose *emitted code is the gold code, argument for argument*
(the local WASM build crashes on both; identity, not measurement → 98.7 % conditional), 36 rows the
standards policy refuses (30 nut widths contradicting ISO 4032, 6 gear bores leaving under ½ module of
rim; all 36 match under `policy="permissive"` → 99.9 % conditional) and 2 multi-instance arrangements.
Caveat unchanged: 1,273 of the 1,363 gear matches are against `mesh_only` gold rows; the other 90 are
kernel-verified helical gears, newly in scope with schema v2. Prose:
`prototypes/assembler/README.md`; evidence: `reports/assembler/`. Its tests run with `make test`.

Current status: harness complete, 73 tests green, smoke executed on both baselines with a stub client
and no renderer (`BLOCKED`, not a pass). The first real numbers need the owner's native OpenSCAD and
Ollama — `docs/WINDOWS.md` §9. Report: `reports/baseline/BASELINE_REPORT.md`.

## 7. What is *not* measured yet

* **No model was run for v2.0.0, and none for v2.0.1 yet.** The GGUF is not in this repository and no
  generation log exists; the harness is model-agnostic and calibrated on gold answers only. The
  baseline runner (§6b) now produces such a generation file — its smoke has been executed on this
  side with a stub client only, so the pre-registered comparison remains `BLOCKED` until the owner's
  native + Ollama run.
* **Printability** (wall thickness, overhang, fit, meshing) is out of scope — the project's
  long-term signature, not a v2.0.0 deliverable.
* **Kernel verdicts for the PolySet half of the corpus** (§3.3): 1,163 programs have mesh evidence
  only. Forcing a render path that yields a topology verdict — and re-admitting or quarantining
  those rows on it — is a v2.0.1 item.
* **Semantic task success** beyond parameters: a `screw` answering a `nut` prompt is caught only if
  a family classifier is applied to the output. `synthetic`/family agreement is not yet scored;
  see `ROADMAP.md` (item 4).
