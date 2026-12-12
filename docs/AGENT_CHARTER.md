# docs/AGENT_CHARTER.md — project charter (task 1/3, audit phase)

> Persisted by the v2 audit on 2026-12-12. The identity block below is reproduced
> **verbatim** as supplied by the owner. Everything under "Section 0" is the owner's
> fact sheet, re-verified independently; each line carries the verdict this audit
> reached and a pointer to the artefact that proves it (`audit/fact_check.json`
> item numbers). Where this document disagrees with the owner's sheet, **the repo
> wins** and the disagreement is written out.

---

## 1. Project identity (verbatim)

Bilingual (Persian/English) natural language -> valid, parametric, mechanically
correct OpenSCAD models, BOSL2-preferred, for mechanical parts (screws, nuts,
gears, pulleys, primitives, boolean ops). Long-term: a standards-aware mechanical
CAD system where the LLM is one component; known families may use NL -> JSON spec
-> deterministic BOSL2 assembler; physical 3D-print validation (fit/meshing) is a
project signature. Current phase: make dataset + evaluation defensible. NO
training in this task.

---

## 2. Section 0 — facts, re-verified 2026-12-12

Evidence tags: **VERIFIED** (a command in this repo produced it) · **DOCUMENTED**
(a report claims it; nothing contradicts it) · **CORRECTED** (measurable, but the
number or wording was wrong) · **UNKNOWN** (cannot be settled from surviving
files).

| # | Owner's fact | Verdict | Evidence |
|---|---|---|---|
| 1 | `versions/Current/V.1.5.0/data/dataset-shuffled.json`, 3,465 rows | **VERIFIED** | `fact_check` 0.1 |
| 2 | byte-identical (blob `ae392c9e3547…`) to `V.1.4.0/data/final-dataset-shuffled.json` **and** `hospital/V.1.2.0/final-dataset-shuffled.json` | **VERIFIED** | `git hash-object` → `ae392c9e3547fb3dc3048c1009af0779a20d9394` for all three (`fact_check` 0.2). The *cured* (pre-shuffle) copies are a different blob `b584537a…` — same 3,465 rows, different order. |
| 3 | V.1.5.0 carries unmerged `helical-dataset.json` (179,694 B) + `new-nut-dataset.json` (77,659 B); 435 / 210 rows; zero overlap | **VERIFIED** (recomputed) | sizes exact; 435 and 210 rows; overlap with the main corpus = 0 by normalised code and 0 by prompt (`fact_check` 0.3) |
| 4 | Records are ChatML `{"messages":[…]}`; naive key parsers return `""` | **VERIFIED** | 3,465/3,465 rows carry only `messages`, roles `[user, assistant]`; `instruction`/`output` absent everywhere (`fact_check` 0.4) |
| 5 | Cure history 3,495→3,465 with 10 gear + 7 conflict + 13 duplicate removals; include-block normalisation; 4 nut-thickness repairs; earlier 3,565→3,495 step | **VERIFIED** (every listed row re-checked) | 3,565 → 3,495 → 3,465 reproduced; all 10 gear rows, all 5 conflict groups, all 13 duplicate pairs and all 4 nut rows re-verified individually (`audit/cure_verification.json`). **One wording correction:** the report says normalisation exposed *6* duplicate pairs; measured **4** (9 pairs were already identical before the cure). |
| 6 | Family table n=3465: Screw 1184, Gear 934, Boolean/Hole 406, Pulley 313, Nut 259, Prim-Cylinder 156, Prim-Cube 149, Extrude 42, Prim-Sphere 20, Screw+Nut 2; 28 thin-rim gears; row-1546 gap; imbalance | **VERIFIED**, thin-rim **CORRECTED** | table reproduces exactly with a documented precedence (`fact_check` 0.6). Thin-rim: 8 rows at "within one module", **28 at a two-module threshold** — the number is right, the unit word is wrong (`cure_verification.gear_root_test.thin_rim_sensitivity`). Row-1546 class confirmed and re-located (`SEMANTIC_GAP_NYLON_LOCK`). |
| 7 | README says "Qwen2.5-Coder + LoRA, Unsloth, GGUF q8_0"; the Modelfile says `FROM Qwen2.5-7B-Instruct.Q8_0.gguf` | **VERIFIED** — and unresolved | both quotations exist verbatim (`fact_check` 0.7). No third artefact settles it; see `audit/model_audit.md`. |
| 8 | saved Modelfile is the broken runtime (temp 1.5, min_p 0.1, Qwen SYSTEM, multi-turn tool template); the fixed `Modelfile.chat` is absent | **VERIFIED** | `PARAMETER temperature 1.5`, `min_p 0.1`, `SYSTEM "You are Qwen…"`; the only Modelfile-named file in the repo is `V.1.4.0/last-modelfile/Modelfile` (`fact_check` 0.8). |
| 9 | 313 rows `include <pulley-generator.scad>` / `pulley3DP(...)`; not BOSL2, not vendored | **VERIFIED** | 313 rows; no `pulley*` library anywhere in the repo or in pinned BOSL2; a live compile of a pulley row fails with `WARNING: Can't open include file` (`fact_check` 0.9) |
| 10 | 1,963 unique codes; 1,188 FA/EN twin groups; 918 skeletons; top 230×2; FA 1,708 / EN 1,757 | **VERIFIED** | all six numbers reproduce (`fact_check` 0.10); methods in `audit/METHODS.md` §1 |
| 11 | 396 STL + 776 PNG repo-wide; `pythons/processed_dataset` 138 STL + 260 PNG (gallery 130, valid/0000-0129, temp/0000-0008 with `.scad`); `v.1.1.0/data/validates` 258 STL + 516 PNG | **VERIFIED** | exact, including 9 `temp/*/model.scad` and 130 `valid/*` dirs (`fact_check` 0.11) |
| 12 | eval harness at `v.1.3.0-dead/V.1.3-python/evaluate.py` (+ reports) | **VERIFIED** | file + `evaluation_report.json` + `json/v1.3.0_evaluation.json` present; content analysed in `audit/eval_gaps.md` |
| 13 | reuse candidates exist (validators, analyzer, expand_screws, website) | **VERIFIED** | all 11 paths exist (`fact_check` 0.13) |
| 14 | no root README/LICENSE/.gitignore/requirements.txt; `.idea` committed in 4 locations; byte-identical dataset copies across versions | **VERIFIED** | `fact_check` 0.14; 241 byte-identical groups, 1,013 files carry a copy (`audit/inventory.json`) |
| 15 | (additional, not in the sheet) the 3,465-row order was "reproduced with seed=42" | **VERIFIED** (transformation), script still **absent** | `random.Random(42).shuffle(cured_3465_records)` reproduces `dataset-shuffled.json` **exactly**, 3,465/3,465 positions (`fact_check` X.1). The cure → shuffle(42) → Current pipeline is therefore provable from data alone, even though no shuffle script and no `SHUFFLE_CHECK.md` survive. |

### Corrections this audit adds to Section 0

1. **0.5 / duplicate accounting**: the cure removed 13 duplicate rows, but only 9 were
   byte-identical before normalisation; 4 became identical after the A/B/D rules. The report's
   "6" is off by two. No data is wrong — only the bookkeeping.
2. **0.6 / thin-rim**: "within one module" should read "within two modules" for the count 28.
3. **0.2**: there are two distinct 3,465-row blobs, not one — `ae392c9e…` (shuffled, shipped as
   "Current") and `b584537a…` (cured, pre-shuffle). Only the shuffled one is duplicated three
   times.
4. **0.9 has teeth**: the pulley failure is not theoretical — it is a live compile failure on
   every pulley row (313 records, 100 % of that family).
5. **No licence file anywhere** in a repo that redistributes BSD-2-Clause BOSL2-derived code and
   a Qwen-2.5-derived model. This is a blocker, not a hygiene nit (see decision menu (e)).
6. **The shuffle is provable, the cure is provable, and both were undocumented as such.** Two of
   the owner's own "UNKNOWN" items (data order, duplicate accounting) fall out of a single
   re-run — a sign the audit trail, not the data, was the weak link.

---

## 3. Rules this audit worked under (task 1/3)

* Branch `audit/v2` — **read-only** over `versions/`, `hospital/`, `data/`, `notes/`, `pythons/`.
  New files only under `audit/`, `docs/AGENT_CHARTER.md`, `Makefile`. Nothing was modified,
  moved, deleted or "fixed".
* No training, no data merging, no repairs. Findings only.
* Every number must be regenerable with `make audit`; prose without an artefact does not count.
* Tags are mandatory: VERIFIED / DOCUMENTED / INFERRED / UNKNOWN. No metric is quoted from
  memory, and no third-party number is quoted without a live link check.
* Stop at the end of task 1/3 and wait for owner approval before any rebuild.

---

## 4. Environment actually used (pins)

| component | pin | note |
|---|---|---|
| BOSL2 | `8158a70535ac09fd6d84235a168610f941e10217` (`BOSL_VERSION 2,0,791`, 2026-12-04) | `audit/workspace/PIN.json`; API checks use this source, never the wiki |
| OpenSCAD | **2025.01.19, official WebAssembly build** (`openscad-wasm-prebuilt@1.2.0`) | the native CLI is **not installable here** — apt has no package, GitHub release assets are unreachable, PyPI has no binary. Live probes in `audit/METHODS.md` §4 |
| Node | v22.22.3 | |
| Python deps | `audit/workspace/requirements.txt` (trimesh 4.5.3, numpy 2.1.3, manifold3d 3.5.5, networkx 3.4.2) | venv at `audit/workspace/.venv`, not tracked by git |

## 5. What this charter forbids going forward

1. Adding rows to a corpus that already has 1,188 twin groups and 918 skeletons without a
   group-aware split (`audit/leakage_analysis.json`).
2. Quoting a "valid model" count from an LLM self-report. Compile ≠ valid ≠ printable; only
   `audit/geometry_results.jsonl` may be cited for validity.
3. Shipping pulley rows as-is; they cannot compile anywhere without a library that is not in
   the repo and whose licence is unknown.
4. Training on the corpus with a random split; measured cross-split leakage is 69.7 % exact-code
   and 68.3 % twin.
