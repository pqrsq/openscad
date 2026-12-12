# audit/METHODS.md — how every number in this audit was produced

Everything below is implemented in `audit/scripts/` and re-runnable with `make audit`.
If a number is not produced here, it does not belong in the report.

Toolchain pins (full detail in `audit/workspace/PIN.json`):

| component | version | why |
|---|---|---|
| OpenSCAD | **2025.01.19** (official build, WebAssembly) | see "Toolchain limitation" — the native CLI is not installable in this sandbox |
| BOSL2 | commit `8158a70535ac09fd6d84235a168610f941e10217`, `BOSL_VERSION = [2,0,791]` | every API check is against this source, never the wiki |
| Node | v22.22.3 | runs the WASM build |
| Python | 3.11.2 in `audit/workspace/.venv` | `pip freeze` in `audit/workspace/requirements.txt` |
| trimesh | 4.5.3 | STL → watertight/volume/bbox |

---

## 1. Reading the dataset (`lib_data.py`)

**Schema.** Every record is `{"messages":[{"role":"user","content":…},{"role":"assistant","content":…}]}`.
`parse_record()` *requires* exactly two messages with roles `user`,`assistant`; anything else
returns `schema_ok=false` with a reason rather than an empty string. This is a deliberate
guard: a key-based parser (`rec["instruction"]`) returns `""` for all 3,465 rows and then
happily reports "average answer length 0".

**Normalisation for dedup.**
1. strip `//` and `/* */` comments *without* touching string literals;
2. collapse all whitespace to single spaces, strip ends.

`normalized_code_sha256 = sha256(normalised code)`; `code_uid` = first 16 hex chars.
Dedup is on this hash, so 3,465 rows collapse to 1,963 distinct programs (2,581 when the
helical and new-nut files are included).

**Language.** `FA` if the prompt contains any character in U+0600–U+06FF or ZWNJ (U+200C),
else `EN`. No CLD library, no guessing.

**Family.** Regex on the comment-stripped code with a fixed precedence:
`Screw+Nut` (both `screw(` and `nut(`) → `Screw` → `Nut` → `Gear` (`spur_gear(`) → `Pulley`
(`pulley3DP(`/`pulley(`/`pulleyTeeth(`) → `Boolean/Hole` (`difference(`) → `Extrude`
(`linear_extrude(`/`rotate_extrude(`) → `Prim-Cylinder` (`cylinder(`) → `Prim-Cube` (`cube(`) →
`Prim-Sphere` (`sphere(`) → `Other`.
This precedence is not decoration: it is the *only* one found that reproduces the
`CURE_REPORT.md` table exactly (1184/934/406/313/259/156/149/42/20/2 = 3,465, zero `Other`).
It is checked at every run by `fact_check.py` item 0.6.

**Includes.** `include|use <file>` at line start; `external_deps` = everything not under `BOSL2/`.

**Prompt skeleton.** Numeric tokens — digit run with optional decimal part, Latin *and* Persian
(۰-۹) *and* Arabic-Indic (٠-٩) digits — are replaced by `#`, whitespace collapsed, lowercased.
Masking integers and decimals separately gives 999 skeletons; masking the whole numeric token
gives **918**, matching the documented figure. The distinction is recorded because it changes
the OOD story.

**Twin group.** Two rows are twins when an `FA` row and an `EN` row share one normalised code.
1,188 groups.

---

## 2. Per-record audit (`records.py`)

Each record gets a verdict from static evidence first, then (if the compile sweep has run)
from the compiler:

| column | how |
|---|---|
| `includes`, `external_deps` | §1 |
| `bosl2_api_issues` | call sites of every name declared in the pinned BOSL2 are parsed with balanced-paren args; named args not present in *any* pinned signature → `UNKNOWN_BOSL2_ARG`; calls whose defining file is unreachable through the include graph → `MISSING_INCLUDE`; calls that are neither builtin, BOSL2, user-defined (`module x(`) nor known pulley-generator names → `UNKNOWN_MODULE` |
| `param_mapping_issues` | every numeric literal in the code must appear in the prompt (and vice-versa) → `CODE_DIM_NOT_IN_PROMPT`, `PROMPT_DIM_NOT_IN_CODE`. Persian digits transliterated; `include` lines stripped (a `2` in `<BOSL2/…>` is not a dimension); `$fn`/`$fa`/`$fs`/`slices` ignored; a factor of two is accepted (r = d/2). Known noise, documented rather than hidden: `polygon()` vertex coordinates and `translate()` offsets are counted. Warning class only — it never decides a verdict |
| `invariant_issues` | gear root test (§3), nut thickness support, head/drive mention, nylon-lock semantic gap |
| `verdict` | `BLOCKED_EXTERNAL` (external include) > `BROKEN_SCHEMA` > `BROKEN_INVARIANT` (shaft ≥ root) > `BROKEN_STATIC` > `OK_WITH_WARNINGS` > `OK`; compile stage raises `BROKEN_COMPILE`, geometry stage raises `GEOMETRY_SUSPECT` |

`verdict` never silently hides a failure: a row can be `OK_WITH_WARNINGS` and still carry
`GEOMETRY_SUSPECT` in the join columns. The join columns are authoritative for the report.

---

## 3. Gear invariant

For `spur_gear(mod=M, teeth=N, shaft_diam=S)`:
`root = M × (N − 2.5)` (dedendum 1.25·M each side, the standard full-depth definition the
cure used). `S ≥ root` destroys the toothing → `GEAR_SHAFT_GE_ROOT`.
Marginality is reported as a *sensitivity table* of `(root − S)/M` thresholds rather than a
single number, because the documented "28 thin-rim gears" only reproduces at a two-module
threshold (measured: 8 rows at one module, 28 at two).

---

## 4. Compile + geometry (`render.py`, `oscad_render.mjs`)

### Toolchain limitation (measured, not assumed)

The native OpenSCAD CLI could **not** be installed in this environment:

```
apt-get download openscad      -> E: Unable to locate package openscad
curl release-assets.githubusercontent.com -> curl: (35) OpenSSL SSL_connect: SSL_ERROR_SYSCALL
pypi.org/pypi/openscad/json    -> 404      (no OpenSCAD binary on PyPI)
```

What *is* available and used instead: the **official OpenSCAD 2025.01.19 build compiled to
WebAssembly** (`openscad-wasm-prebuilt@1.2.0`, GPL-2.0), driven by `node`. It is the real
OpenSCAD front end and geometry backends — `--version` prints `OpenSCAD version 2025.01.19`,
`--backend Manifold` and `--export-format binstl` behave exactly as in the native CLI.

Consequences, stated plainly:
* The compile verdict is "OpenSCAD 2025.01.19 accepts this program", not "OpenSCAD 2021.01".
  The dataset was authored in 2026, so 2025.01/2026.x is the more relevant target.
* **`--enable=manifold` rendering is what the model is graded on**; a non-manifold PolySet still
  writes an STL, so a `COMPILED` verdict says nothing about printability — that is what the
  trimesh columns are for.
* BOSL2 is mounted into the WASM FS at `/libraries/BOSL2` (the build's library search path);
  only `*.scad` files are copied (43 MB of images/fonts would exhaust MEMFS).
  A model that includes `<pulley-generator.scad>` fails with
  `WARNING: Can't open include file` — recorded as `INCLUDES_MISSING`.

### Procedure

* One node process per unique code. Emscripten tears the runtime down after `callMain`, and a
  `noExitRuntime` experiment was measured and rejected: the second render hung for 150 s and
  the third aborted. That is why the sweep costs ~2.5 s/model instead of ~0.2 s.
* `--backend Manifold` first; on `GEOMETRY_ERROR`/`EVAL_ERROR`/`OOM` one retry with `CGAL`
  (recorded in `backend`).
* Timeout 180 s per model; a timeout is a result (`TIMEOUT`), not a crash.
* Resume: `audit/compile_results.jsonl` is append-only; a re-run skips finished uids.

### Geometry

STL is loaded with trimesh **with vertex merging** (STL stores no shared vertices; without
merging *every* mesh reads as non-watertight — this was observed and is why the loader is
explicit). Metrics: watertightness, winding consistency, euler number, volume, area, bbox,
number of bodies, degenerate and duplicate faces. `geometry_verdict` is `VALID` only when the
mesh is watertight, consistently wound, single-volume and within 5 m.

Pulley rows are **not** special-cased. They are compiled like everything else and fail with a
real error message; the record stage maps that to `BLOCKED_EXTERNAL`.

### Backend sensitivity (`backend_sensitivity.py`)

`NOT_WATERTIGHT` is measured on the **Manifold** backend. That is not the same statement as
"the model is invalid": BOSL2's thread geometry is hostile to Manifold's mesh fuser, and the
same program re-rendered with **CGAL** produced a single watertight solid in every case the
audit sampled (see `audit/backend_sensitivity.json`, seeded sample, conversion rate reported
with the population size). The report always names the backend it measured on.

### Evaluator crashes are not compile verdicts

**101 of the 118** unique programs that use `drive="torx"` (236 records) crash the WASM evaluator
deterministically — the other 17 torx programs compile and render valid solids, so the trigger is
a *combination* this audit could not reduce to one parameter (it is not head, spec or length) — `RangeError: WebAssembly.Table.get(): invalid index … into funcref table`
or `TypeError: original is not a function` — under **both** Manifold and CGAL, reproducibly.
The independent Python evaluator (`openscad_evaluator` 1.8.1) does not crash but errors inside
`rotate_extrude` (`float(None)`), i.e. BOSL2 2.0.791's torx path pushes an `undef` through a
geometry call. The native CLI would settle it and is unavailable here (see above), so these
rows are recorded as `TOOLING_CRASH` → verdict `UNTESTABLE_TOOLING`, never as
`BROKEN_COMPILE`. Claiming "the model rejects them" would be false.

### Pulley diagnostic (`pulley_diagnostic.py`) — evidence, not a fix

To price decision menu (a), the audit *does* compile the pulley rows once with the missing
library supplied by hand from `IanSC/openscad.pulley-generator` (the fork whose
`pulley3DP(model, teethCount, beltWidth, shaftDiameter, …)` signature matches the corpus
calls). The copy lives in `audit/workspace/pulley/` — **gitignored, not vendored** — because
neither that repository nor its parent declares a licence. Results go to
`audit/pulley_with_library.json`; the records keep their `BLOCKED_EXTERNAL` verdict.

---

## 5. Cure re-verification (`cure_verification.py`)

Re-runs each claim in `versions/hospital/sick-version/V.1.2.0/reports/CURE_REPORT.md` against
the artefacts that survive: `sick-data/final-dataset.json` (3,565), `cured-data/final-dataset-0.json`
(3,495 — the file the report calls its input), and `dataset-shuffled.json` (3,465).

* 10 gear deletions: recompute `root` for each listed `(mod, teeth, shaft)`, assert `shaft ≥ root`,
  assert no such gear survives.
* 7 conflict rows / 13 duplicate rows: index equality of prompt plus code equality under the
  cure's own A/B/D normalisation (strip `;` on include lines, drop the blank line after the
  include block, drop a nut `thickness=` argument), and exactly one copy in the shipped data.
* include normalisation, the 4 nut-thickness removals, and the "row 1546" class are scanned
  directly.

## 6. Leakage (`leakage_analysis.py`)

Twin/skeleton recomputation as in §1, then:

* **naive split** — indices shuffled with `random.Random(42)`, 80/10/10 by index, exactly the
  recipe the README claims was used for the shuffle. Measured on the *test* block:
  exact-code-in-train, identical-prompt-in-train, same-skeleton-in-train, twin-partner-in-train.
* **proposed split** — union-find over records, edges = shared normalised code **or** shared
  skeleton (transitive, so a twin pair and its paraphrases travel together); 15 % of skeletons
  per family are held out whole as an OOD test block; the remaining groups are assigned
  test/val/train inside each `(family, language)` stratum. The same four leakage metrics are
  re-measured on the result.

Both splits are measured, not asserted. The proposed split's leakage is zero *by construction*
and the file records the measurement that proves it.

---

## 6b. Provenance checks (`lineage.py`, `fact_check.py` X.1)

The repo has one commit, so the version history is reconstructed from file contents
(`audit/lineage.json`), including the schema migration (`instruction/output` in v1.0.0/v1.0.1 →
ChatML from v1.1.0 on).

The README's shuffle claim is tested rather than believed: `random.Random(42).shuffle()` over the
3,465 cured rows reproduces the shipped order **exactly** (3,465/3,465 positions). The script is
lost; the transformation is not.

## 7. What `make audit` regenerates

```
make audit         # toolchain, inventory, fact_check, records, compile+geometry (~2.5 s/model), cure, leakage, report stats
make audit-data    # everything except the compile sweep (seconds)
```

Artefacts: `audit/inventory.json`, `audit/fact_check.json`, `audit/lineage.json`,
`audit/records/<source>.jsonl`,
`audit/compile_results.jsonl`, `audit/geometry_results.jsonl`, `audit/cure_verification.json`,
`audit/leakage_analysis.json`, `audit/report_stats.json`.
Hand-written prose (not regenerated): `audit/AUDIT_REPORT.md`, `audit/model_audit.md`,
`audit/eval_gaps.md`, `audit/positioning.md`, `docs/AGENT_CHARTER.md` — every number in them is
quoted from the JSON above, and `report_stats.py` fails loudly if a referenced key is missing.
