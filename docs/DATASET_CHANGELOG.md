# Dataset changelog

## Versioning policy (enforced in code)

`data/v<X.Y.Z>/` is **immutable the moment its `manifest.sha256` is committed**.  This is not a
convention: `scripts/v2/v2_lib.py::guard_frozen()` refuses to run `build.py`, `split.py`,
`validate.py`, `cgal_retest.py` or `backfill_cgal.py` when the version's `manifest.sha256` exists, so

```bash
make v2                      # -> "REFUSING TO WRITE: data/v2.0.0/ is frozen ..."
make v2 VERSION=2.0.1        # -> a NEW version directory, new manifest, new hashes
make v2-reproduce            # -> rebuilds into build/v2.0.0-repro/ and diffs the manifest
```

* **Never mutate a published version.**  Not for a bug fix, not for a doc tweak, not for a re-run.
  A correction is a new version with a new manifest and an entry in this file.
* **Torx reintegration produces v2.0.1.**  When the native verdicts arrive
  (`data/v2.0.0/native_results.jsonl`), rebuilding is `make v2 VERSION=2.0.1`; the 236 pending rows
  either enter the dataset (native PASS) or move to `quarantine.jsonl` with a reason code (native
  FAIL), and the *published* v2.0.0 keeps its 3,519 rows and its hashes forever.
  A v2.0.1 that changes no row is not written — the guard makes this an explicit decision, not an
  accident.
* The only mutation a frozen version tolerates is a **new file that is not in the manifest** (e.g.
  the `native_results.jsonl` that a CI run drops in).  Adding one to the manifest requires a
  version bump by definition.
* `make v2-reproduce` (gate G9(i)) must print `PASS (9 files)` before any version is called
  reproducible; it compares the rebuilt scratch directory against the committed manifest.


Exact deltas only. Every number here is produced by `make v2`; none is estimated.

---


## Closure round — 2026-12-12 (documentation + tooling; **no data change**, v2.0.0 untouched)

### Reconciliation: 27 duplicate candidates, 26 `DEFECT_DUPLICATE` rows

The newnut source has 49 rows in 22 groups, i.e. 27 rows are nominal duplicates.  The quarantine
holds **26** `DEFECT_DUPLICATE` rows plus 7 `DEFECT_UNSUPPORTED_SPEC` rows (33 newnut rows in
total).  The missing 27th duplicate is **`newnut:0012`**:

* `newnut:0012` is a duplicate of `newnut:0004`, the *kept* row of its group.
* `newnut:0004` carries `DEFECT_UNSUPPORTED_SPEC` (a square M12 nut 2 mm thick — no honest edit of
  the source makes it a supported spec under the pinned BOSL2).

So the group is unsupported, and `newnut:0012` is filed under the reason that explains its group's
first real failure rather than being counted twice.

**Reason-precedence rule** (applied uniformly, and the reason the arithmetic closes):

> A row gets exactly one reason: the one for its **first real failure**, in the order
> `LICENSE_UNVERIFIED` → `DEFECT_*` (compile, geometry, semantic, unsupported spec) →
> `DEFECT_DUPLICATE` → `PENDING_NATIVE`.
> Duplication is a property *relative to a kept twin*; when the twin the row duplicates is itself
> excluded, the duplicate inherits the twin's defect class and is not double-counted.  A row is
> never listed under two reasons, and `sum(reason counts) == excluded rows` is asserted by
> `make audit`.

Consequence: "27 duplicates" is the raw pairwise count, "26 `DEFECT_DUPLICATE`" is the disposition
count, and the difference is explained by one row, not rounded away.

### Native verdicts: pin, divergence, and what is *not* a quarantine

`scripts/native_retest.sh` + `.github/workflows/native-compile.yml` produce
`native_results.jsonl`.  Each row carries its own toolchain identity — OpenSCAD version, build file
name and sha256, BOSL2 commit `8158a705…` (2.0.791), backend flag, render flags, and the WASM
reference it is compared against.  `build.py::native_index()` **ignores** any row missing that
metadata or carrying a different BOSL2 pin: an unpinned verdict cannot be compared with a pinned
one, so it is not a verdict.

* native PASS + WASM PASS → row included (`include_native` if WASM alone could not decide).
* native FAIL → `quarantine.jsonl` with a reason code.  This is the *only* route by which a torx
  row may be called broken; the WASM crash is `UNTESTABLE_TOOLING`, never a defect.
* native ≠ WASM → **`DIVERGENT_BACKEND`**, written to `native_divergent.jsonl` with *both* verdicts
  and **escalated to the owner**.  It is never auto-quarantined: a disagreement is evidence about
  the toolchain, not about the program, and it is not our call to resolve it silently.
* Promotion of native passes needs `V2_ACCEPT_NATIVE=1` (owner switch).  Default is to escalate.

Toolchain caveat, recorded so it cannot be discovered later: there is **no official 2025.01
AppImage** (2025.01.19 exists only as the WASM snapshot; the release list is 2026.11-RC0, 2021.01,
2019.05, …).  The workflow therefore pins the newest official AppImage by digest and records it as
a *different* toolchain; `apt`'s 2021.01 is rejected as an unusable substitute.  Native verdicts are
cross-version by construction until a 2025.01.x native build exists, and they are labelled so.


### Three code-level findings from enforcing the freeze (all fixed here, no data change)

**1. `make eval` used to rewrite a frozen directory.**  The harness wrote
`data/v2.0.0/eval_report_*.json` unconditionally, and those reports embed `wall_ms` and the
`Total rendering time: 0:00:00.143` line from OpenSCAD's stderr — i.e. a frozen, committed artifact
contained the clock.  Running `make eval` therefore produced a dirty tree on every machine, and no
one could tell a real corpus change from a faster CPU.  Fixed both ways: the harness now canonicalises
its reports (drops `wall_ms`, replaces the render-time line with `<elapsed>`) and, when the version is
frozen (`V.is_frozen()`: manifest committed), writes reports to `build/eval/v<VER>/` instead of the
published directory.  `make eval` now leaves `git status` clean: 120/120 gold PASS, 11/11 fixtures
rejected, identical verdicts.  The v2.0.0 reports keep their `wall_ms` values — they are frozen, and
that is the point of a version bump; the canonical form starts with v2.0.1.

**2. Version 2.0.1 could not inherit anything from 2.0.0.**  `V.PUBLISHED` was
`data/v<VERSION>`, so a bump looked for its inputs (schema, cgAL cache, native verdicts) in a
directory that did not exist yet, and the freeze guard would have read the *new* manifest.  Split into
`SELF` (this version's directory) and `PUBLISHED` (newest `data/v*/` whose manifest is **committed** —
an uncommitted half-built version never counts).  `bootstrap_version()` now inherits the schema of the
newest published version, so a bump cannot silently fork it, and refuses to run when there is nothing
to inherit.

The native path was exercised end to end on a throwaway `VERSION=2.0.1` build with three synthetic
verdicts and one deliberately mis-pinned row (all deleted afterwards; v2.0.0 untouched):

| synthetic native verdict | disposition |
|---|---|
| `COMPILED` + `VALID` + measured geometry | included, `backend: native`, `validation.native` populated |
| `COMPILED` but **no** STL measurements | `DIVERGENT_BACKEND` — a row whose prompt cannot be checked is not admissible |
| `FAILED` | `DIVERGENT_BACKEND` by default; quarantine only under `V2_ACCEPT_NATIVE=1` |
| wrong `bosl2_commit` | ignored (`native_results: 1 rows ignored`) |

**3. The CGAL cache producers ignored `VERSION` and wrote timings into a committed artifact.**
`scripts/v2/cgal_retest.py` and `backfill_cgal.py` hard-coded `data/v2.0.0/cache/`, so a
`VERSION=2.0.1` build would have warmed the frozen v2.0.0 cache, and `cgal_retest.jsonl` (a manifest
entry) recorded `wall_ms`, which is exactly what makes a "reproducible" cache not reproducible the
moment a row is re-rendered.  Both now resolve the path through `V.CACHE`, call `V.guard_frozen()`
before doing any work (so `make v2` fails at the first step, not after re-rendering), seed a scratch
build from the published cache instead of re-rendering 78 programs, and no longer store `wall_ms`.
`make v2-reproduce` still reports `PASS (9 files)`; the committed v2.0.0 cache is untouched.

The fabricated geometry (`[10,10,5]`, 300 mm³) was then rejected by **G4** (`param_checks FAIL` on
exactly that row) — the analytic gate doing its job, and the reason `scripts/native_retest.sh` now
refuses to emit a `COMPILED` row without a trimesh measurement of the STL.  Two schema gaps surfaced
the same way and are handled in `bootstrap_version()`: `validation.backend` and
`validation.compile.cache_parts.backend` need the third value `native`, and `compile.status` needs
`TOOLING_CRASH` — but only on `backend: native` rows, re-imposed as `const: COMPILED` for every other
row by an `allOf` branch so the gate is not weakened.  All of this is a **schema change**, so it is
printed by the build and belongs in the v2.0.1 entry, not in this one.

## v2.0.0 — 2026-12-12

**Inputs:** `versions/Current/V.1.5.0/data/dataset-shuffled.json` (3,465),
`helical-dataset.json` (435), `new-nut-dataset.json` (210) → **4,110 rows**.
`versions/`, `hospital/`, `data/` (pre-existing), `notes/`, `pythons/` were not touched.

### Audit corrections carried into the data

* **The v1.3 cure report claimed zero remaining broken gears and screws. That claim is false.**
  The audit found **4 `BROKEN_COMPILE` screw rows in the cured main dataset**
  (`main:1140`, `main:1670`, `main:1686`, `main:3387` — all "M2 cheese head with phillips drive",
  which the pinned BOSL2 cannot build: it returns an empty object). The **7 broken new-nut rows**
  (`newnut:0004`, `0012`, `0130`, `0171`, `0182`, `0207`, `0208`) are **new**, not a regression.
  Those 4 screw rows are the **first entries in the v2.0.0 defect list** and are quarantined with
  `DEFECT_UNSUPPORTED_SPEC`.
* The cure's duplicate accounting is 13 removed / **4** produced by normalisation (not 6).
* "28 thin-rim gears within one module" should read **within two modules** (8 within one).

### Included / excluded

| | v1.5.0 (input) | v2.0.0 (included) | delta |
|---|---|---|---|
| rows | 4,110 | **3,519** | −591 |
| unique programs | 2,581 | 2,290 | −291 |
| Gear | 1,369 | 1,369 | 0 |
| Screw | 1,184 | 944 | −240 |
| Nut | 469 | 436 | −33 |
| Boolean/Hole | 406 | 402 | −4 |
| Pulley | 313 | 0 | −313 |
| Prim-Cylinder | 156 | 156 | 0 |
| Prim-Cube | 149 | 149 | 0 |
| Extrude | 42 | 41 | −1 |
| Prim-Sphere | 20 | 20 | 0 |
| Screw+Nut | 2 | 2 | 0 |

Exclusions, by reason (**591 = 355 quarantine + 236 pending**):

| reason | rows | detail |
|---|---|---|
| `LICENSE_UNVERIFIED` | 313 | pulley; `pulley-generator.scad` has no licence in any upstream fork (owner decision (a): quarantine, do not vendor) |
| `PENDING_NATIVE` | 236 | torx; WASM crash, native verdict pending (owner decision (d)) — **not** labelled broken |
| `DEFECT_DUPLICATE` | 26 | new-nut: 22 code groups / 49 rows collapsed to one row per program (27 duplicates; one of them is itself an unsupported-spec row, so 26 here and 1 there) |
| `DEFECT_UNSUPPORTED_SPEC` | 11 | 4 main screw rows (above) + 7 new-nut rows whose prompts ask for parts BOSL2 cannot build |
| `DEFECT_GEOMETRY` | 4 | non-watertight under **both** backends |
| `DEFECT_SEMANTIC` | 1 | `main:2014`: the boolean removes nothing (measured volume == bbox volume) |

### Geometry triage of the audit's 180 `GEOMETRY_SUSPECT` rows (owner request: categorise first)

| category | rows | action |
|---|---|---|
| `ENVIRONMENT_LIMITATION` | 176 | Manifold mesh not watertight, **CGAL mesh is a valid solid** → included with `backend: "cgal"` |
| `DEFECT_GEOMETRY` | 4 | invalid under both backends → quarantined |
| `FIXABLE_DIMENSION_ERROR` | 0 | — |
| `FIXABLE_PARAM_MISMATCH` | 0 | — |

The 78 non-watertight programs were all re-rendered with CGAL (not sampled): **74 became valid**.
Full table: `data/v2.0.0/geometry_triage.json`.

### Code or prompt edits applied

**None.** No defensible repair existed that would not change the task itself: an M2 cheese-head
cannot take a phillips drive in BOSL2 at any parameter, and a square M12 nut 2 mm thick has no
standard entry. Those rows are quarantined with a reason instead of being rewritten.
`transform_log.jsonl` records `fixes_applied: 0` and the per-row outcome.

### Splits (new)

`train 2,836 / val 346 / test_in_domain 235 / test_ood 102` — group-aware, twins atomic, OOD
skeletons disjoint, frozen in `manifest.sha256`. The audit measured a faithful random 80/10/10 split
to leak 69.7 % exact programs and 68.3 % twins into train; the new split measures **0 / 0**.

### Harness

* String matching demoted to a smoke test; verdicts now come from compile → geometry → analytic
  parameter checks → BOSL2 domain lint.
* New rejections: `EMPTY_OBJECT` (the v1.3 blind spot), `DEGENERATE_BBOX`, `ZERO_VOLUME`,
  `MISSING_LIBRARY`, `TOOLCHAIN_CRASH`, `NO_GEOMETRY`, `OUT_OF_SCALE`, `CHECK_FAILED`.
* 11 defect programs are regression fixtures (`make test`: 18 tests, all passing).
* `Modelfile.chat` recreated: temperature 0, single user turn, no baked SYSTEM line, and
  regression-tested.

### Known, unfixed, carried forward

1. 4 twin pairs with FA-only numbers (`main:0194`, `main:2245`, `main:0775`, `main:2749` and their
   EN twins) — prompt sync would change the task, so it is a roadmap item, not a silent edit.
2. `Screw+Gear` = 65.8 % of included rows; class weights published, macro-averaging required.
3. Pulley (313) and torx (236) still absent — roadmap items 1 and 2.
4. `data/v2.0.0/manifest.sha256` covers the 9 data products but **not** `schema.json` (it is
   hashed by git, not by the manifest).  Adding it changes the manifest, so it is a v2.0.1 item —
   recorded here rather than retrofitted.
5. Native OpenSCAD remains unavailable in the build environment; the torx verdict depends on
   `.github/workflows/native-compile.yml` (now pinned to a digest-verified AppImage — see the
   closure-round note above; there is no 2025.01 native build, so those verdicts are cross-version
   by construction and labelled as such).
