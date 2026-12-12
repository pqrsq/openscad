# Dataset changelog

Exact deltas only. Every number here is produced by `make v2`; none is estimated.

---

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
4. Native OpenSCAD remains unavailable in the build environment; the torx verdict depends on
   `.github/workflows/native-compile.yml`.
