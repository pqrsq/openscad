# AUDIT REPORT — task 1/3 (verify & audit, read-only)

**2026-12-12** · branch `audit/v2` · corpus 3,465 (Current) + 435 (helical) + 210 (new-nut) = **4,110 records / 2,581 unique programs**
**Toolchain:** OpenSCAD **2025.01.19** (official WASM) · BOSL2 **2.0.791** @ `8158a705` · Python 3.11 · trimesh 4.5.3
**Reproduce:** `make audit`. Every number below is a key in `audit/*.json`; prose adds no arithmetic.

---

## 0. Headline

| finding | number |
|---|---|
| Section-0 facts re-verified | **15 / 15 confirmed, 0 refuted** |
| Wording corrections | **2** — duplicate accounting 6 → 4; "one module" → two (§1, §4) |
| Every unique program rendered | **2,581 / 2,581**, all 4,110 records covered, 0 without a verdict |
| Compiled | **2,295 / 2,581 (88.9 %)** — median 2.6 s, p95 5.8 s, 1.8 h CPU-work |
| Valid solids (Manifold) | **2,217 / 2,295 (96.6 %)**; **92 %** of the rest are valid under CGAL |
| Duplicated rows | **1,529** of 4,110 |
| Leakage, naive seed-42 80/10/10 | **69.7 % exact code · 68.3 % twin · 81.8 % skeleton** of the test block |
| Pulley | **0 / 313** as shipped; **160 / 160** compile once the library is supplied — and no licensed copy exists |
| Torx | **118 programs / 236 rows** crash the evaluator (354 attempts, 0 successes) |
| Cure claims (10+7+13+4 removals, includes) | **all re-verified true** |

**Verdict in one sentence:** the data is in better shape than the repository hygiene suggests, the
documentation is in worse shape than the data, and the biggest technical risk is not the model but
a split that leaks 70 % of its test set.

---

## 1. What was verified, and how

All of `AGENT_CHARTER.md` §2 was re-derived from files: row counts, git blob hashes
(`ae392c9e…` shuffled, `b584537a…` cured), ChatML schema, family table, Modelfile/README
contradiction, artifact counts, twin/skeleton/flagship statistics. Two items needed more than a
count:

* **Shuffle provenance** (was UNKNOWN) — the README claims seed 42 and ships no script. Tested:
  `random.Random(42).shuffle()` over the 3,465 cured rows reproduces the shipped order at
  **3,465/3,465 positions**. The script is lost; the transformation is **proven**.
* **Duplicate accounting** — reports say normalisation exposed 6 of 13 duplicates. Measured:
  **9 were identical before the cure, 4 became identical after** it. Off by two, no data wrong.

`lineage.json` reconstructs the history the single git commit hides — including the schema
migration: v1.0.0/v1.0.1 use `instruction/output` (1,379 / 1,930 rows), ChatML starts at v1.1.0
(1,776 → 2,388 → 2,612 → 3,565 → 3,495 → 3,465). A ChatML reader on v1.0 returns empty strings;
the trap is historical but live.

---

## 2. Dataset reality

**Families (4,110):** Gear 1,369 · Screw 1,184 · Nut 469 · Boolean/Hole 406 · Pulley 313 ·
Prim-Cylinder 156 · Prim-Cube 149 · Extrude 42 · Prim-Sphere 20 · Screw+Nut 2. On the **main**
corpus the published table reproduces exactly (1,184/934/406/313/259/156/149/42/20/2) under one
documented precedence; Screw+Gear is 61.1 % there, **62.2 %** merged.

**Duplication is structural:** 3,465 main rows → **1,963** programs; 1,529 duplicate rows overall.
1,188 FA/EN twin groups, 918 skeletons, largest 230+230. A random split is therefore not a split:

| test block (n=347) | naive seed-42 80/10/10 | group-aware |
|---|---|---|
| exact duplicate program in train | **69.7 %** | 0 % |
| FA/EN twin partner in train | **68.3 %** | 0 % |
| same prompt skeleton in train | **81.8 %** | 0 % |
| identical prompt string in train | 0 % | 0 % |

The proposed split (twins atomic, whole skeletons held out, `(family, language)` strata) adds an
OOD block of **118 rows, 100 % unseen skeletons**.

**Bilingual flaw:** **4** twin pairs have an FA prompt stating dimensions the EN prompt omits
(FA "M16 × 120 mm" vs EN "long M16 bolt") while both supervise the identical program — the EN side
teaches a value it never names. **Parameter mapping:** 33 main rows encode dimensions the prompt never
state (15 screws with unstated length, 2 numeric nut thicknesses) and 4 state dimensions the code
never uses; across all three sources it is 74 / 152, the 148 "prompt dimension missing from the
code" cases being helical prompts that carry almost no numbers at all. Warnings, spot-checked, noise classes documented.

---

## 3. Compile and geometry — every unique program, not a sample

| outcome | programs | records | note |
|---|---|---|---|
| compiled | **2,295** | 3,550 | 22 only with warnings |
| missing library | 160 | 313 | all Pulley |
| impossible part | **8** | 11 | BOSL2 assertion, empty object |
| evaluator crash | 118 | 236 | torx — toolchain, not model |

**The 8 genuine model errors are the finding.** Not syntax errors: the model wrote a well-formed
`screw(spec="M2", head="cheese", drive="phillips")` or `nut(spec="M12", shape="square",
thickness=2)`, and BOSL2 returned `Assertion '(is_def(thickness) && is_def(width))' failed:
"Unknown thickness, size and shape combination for nut"` → `Current top level object is empty.`
Knowing the *shape* of an API but not its *domain* is exactly what a compile-only evaluator — and
the 14 hand-written eval cases — cannot see.

**Geometry, with its caveat.** 2,217/2,295 watertight single solids (96.6 %), 78 not watertight,
0 zero-volume, 76 multi-body; the 78 are almost all BOSL2 thread geometry. A seeded sample of 25
re-rendered with **CGAL** became **23/25 (92 %) valid single solids**. Honest phrasing: *96.6 %
on Manifold, ≈99.7 % if the legacy backend may rescue the rest* — a printability number that does
not name its backend is not a measurement.

**Pulley, priced.** Library supplied by hand (gitignored, not vendored): **160/160 compile**, all
160 produce geometry, 19 watertight on Manifold, 12/12 of a CGAL sample valid single solids
(median 48 s vs 2.6 s corpus-wide). The programs are *correct calls to a real library*; the
blocker is legal.

| family | compiled | valid (Manifold) |
|---|---|---|
| Gear | **1,369 / 1,369** | 1,369 |
| Boolean/Hole | 406 / 406 | 403 |
| Nut | 462 / 469 | 462 |
| Screw | 944 / 1,184 | 768 |
| Pulley | 0 / 313 (160/160 w/ library) | 0 (19 Manifold, 12/12 CGAL sample) |
| primitives, Extrude, Screw+Nut | 369 / 369 | 369 |

**Torx, stated precisely.** All 118 programs containing `drive="torx"` crash under **both**
backends (`RangeError: WebAssembly.Table.get(): invalid index … into funcref table`). A controlled
re-run — every program, three fresh processes each, **354 attempts** — produced **0 successes**
(`torx_probe.json`). Two qualifications: during the first, memory-saturated sweep 17 of them once
compiled, so memory pressure aggravates it; and `openscad_evaluator` 1.8.1 does not crash but dies
inside `rotate_extrude` (`float(None)`), pointing at BOSL2 2.0.791's torx path. Verdict
`UNTESTABLE_TOOLING` — neither convicted nor acquitted on 236 rows (5.7 %).

---

## 4. The cure holds; what remains is semantic

`cure_verification.json` re-checks every claim row by row: **10** gear deletions (root recomputed,
`shaft ≥ root`, none survive), **5 conflict groups / 7 rows** (one code per prompt), **13 duplicate
pairs** (identical under the cure's normalisation, one copy shipped), **4 nut repairs**, include
normalisation (0 semicolon includes, 0 blank-line-after-include). All pass.

What is left is **7 rows**: 2 washer prompts answered with hand-written `difference()` (BOSL2 has no
washer module); 1 "M8 nylon lock nut" modelled as a plain nut (`main:0862`); 4 nuts whose numeric
thickness is only implied by "thick"/"thin". Thin-rim gears: **8** rows within one module of the
root, **28** within two — right number, wrong unit word. No shaft-≥-root violation exists anywhere.

---

## 5. Model and evaluation (see `model_audit.md`, `eval_gaps.md`)

* **Base model unresolved.** README: Qwen2.5-**Coder** + LoRA. Modelfile and Colab script:
  **`Qwen2.5-7B-Instruct.Q8_0.gguf`** (upstream Apache-2.0, verified). No adapter, log or config
  survives to settle it.
* **Only the broken runtime is preserved:** `temperature 1.5`, `min_p 0.1`, a `SYSTEM` turn the
  dataset never contains, multi-turn tool template. The fixed `Modelfile.chat` the README prescribes
  **does not exist in the repo**.
* **Eval:** 14 cases, 11 PASS / 3 FAIL, 14/14 compiled. `nut_001` asked for a nut, got
  `screw(spec="M8", length=40, head="hex")`, and **compiled fine** — compile is not task success.

---

## 6. DECISION MENU (recommendation ★)

**(a) 313 pulley rows (9.0 % of main, 160 programs).** The library is nowhere in the repo and not
in BOSL2; provenance is now identified — `IanSC/openscad.pulley-generator` (fork of
`rbuckland/openscad.parametric-pulley`, original droftarts, Thingiverse thing:16627) — and its
`pulley3DP(model, teethCount, beltWidth, shaftDiameter)` signature matches the corpus exactly.
**Neither GitHub repository declares a licence**; the Thingiverse original is unverifiable from
here. Options: (1) vendor only with written permission; (2) ★ **quarantine now** — move the 313
rows to `blocked/quarantine/pulley.json`, out of training and out of every denominator; (3)
rewrite as a BOSL2 timing-belt module (~100 lines) and regenerate the 160 programs. With the
library supplied they all compile and render, so this is a paperwork decision, not a quality one.

**(b) Split parameters.** ★ Publish a split file from `leakage_analysis.py` (twins atomic,
skeleton-level OOD block, `(family, language)` strata) and adopt it before any training run. A
random split leaks 69.7 % exact programs and 68.3 % twins — any accuracy from it is fiction.

**(c) Helical + new-nut integration.** No overlap with the corpus (0 codes, 0 prompts), only
`std`/`gears`/`screws` includes. Helical is **435 rows / 435 programs / 432 skeletons / 0 twins** —
a paraphrase cloud, not a twin set; new-nut is **210 rows / 183 programs / 9 twins / 27 dups**, of
which **7 rows are the empty-object defect**. ★ Integrate *after* (a) and (b): run this gate on the
merged corpus, add rows as new split groups (never re-shuffle), regenerate leakage and balance.
Merging makes Gear 33.3 % and Screw+Gear **62.2 %** (67.3 % with pulley quarantined).

**(d) Base-model resolution.** ★ Publish a model card naming the runtime artefact exactly as
verified (`Qwen2.5-7B-Instruct.Q8_0.gguf`) and marking the training base **unknown** until the
adapter or training log is recovered — then recover it or retrain from a named checkpoint. Do not
repeat "Qwen2.5-Coder + LoRA": both surviving artefacts say Instruct.

**(e) Licence.** There is **no LICENSE anywhere** → all rights reserved, which voids every reuse
claim in `positioning.md`. ★ Code: Apache-2.0 (compatible with BOSL2 BSD-2 and Qwen Apache-2.0).
Data: **CC-BY-4.0** plus a `NOTICE` naming BOSL2 (BSD-2-Clause) and OpenSCAD (GPL-2.0, used as a
tool — output not covered). Pulley rows excluded from any grant until (a) resolves.

**(f) Facts refuted.** **None.** 15/15 confirmed, 2 corrected in wording, 1 upgraded
(shuffle proven). Five *new* issues Section 0 did not contain: the torx crash (118 programs); the
Manifold/CGAL geometry sensitivity (78 meshes, 92 % rescued); **no licence anywhere**, including in
the library the corpus depends on; 8 programs asking BOSL2 for parts that do not exist (11 rows);
4 twin pairs with FA-only numbers.

---

## 7. Limits (stated, not hidden)

* **Native OpenSCAD is not installable here** (no apt package, release assets unreachable, no PyPI
  binary). Verdicts come from the official 2025.01.19 **WASM** build with identical flags; anyone
  with a native build re-runs the same commands unchanged.
* Geometry is backend-specific, and `NOT_WATERTIGHT` means "Manifold produced a mesh trimesh calls
  non-watertight", not "unprintable" — the CGAL rescue rate is reported beside every such number.
* Nothing under `versions/`, `hospital/`, `data/`, `notes/`, `pythons/` was modified, moved or
  deleted; this branch's diff is additions only.

**STOP — awaiting owner decisions before any rebuild, integration or training.**
