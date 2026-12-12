# Roadmap

Ordered by dependency, not by wish. Everything here is a *follow-up to v2.0.0*, which deliberately
stopped before training.

## 1. Pulley family — rewrite, don't vendor (blocks 313 rows)

The 313 pulley records call `pulley3DP(...)` from `pulley-generator.scad`, which is not in the
repository, not in BOSL2, and **has no declared licence in any upstream copy**
(`IanSC/openscad.pulley-generator`, `rbuckland/openscad.parametric-pulley`, original by droftarts,
Thingiverse thing:16627). With the library supplied by hand, 160/160 programs compile and a 12-row
CGAL sample renders 12/12 valid solids — the code is good, the paperwork is missing.

Plan:
1. Write `bosl2/timing_pulley.scad`: an extruded belt-tooth profile (GT2/GT3/T2.5/T5) plus flanges,
   parameterised as `(teeth, pitch, belt_width, bore, flanges)`. ~150 lines, BOSL2 style.
2. Regenerate the 160 distinct pulley programs from their parameters deterministically — no LLM in
   the loop. The prompts stay; only the code body changes.
3. Re-run `make v2`; the 313 rows leave quarantine and the family enters the split as new groups.
4. Until then the rows stay in `quarantine.jsonl` with `LICENSE_UNVERIFIED` and are excluded from
   every denominator.

## 2. Native torx verdict (blocks 236 rows)

`drive="torx"` crashes the WASM evaluator deterministically (354 attempts, 0 successes). The rows
are in `pending_native.jsonl`; they are neither broken nor acquitted.

Plan:
1. Run `.github/workflows/native-compile.yml` (or `scripts/native_retest.sh` locally).
2. `python scripts/v2/build.py && make v2` — passes are reintegrated with
   `openscad.build = native`, failures are quarantined with `DEFECT_UNSUPPORTED_SPEC` and a reason.
3. If the crash turns out to be a BOSL2 2.0.791 bug, file it upstream with the minimal reproducer
   (`screw(spec="M8", length=25, head="button", drive="torx")`).

## 3. Model card and a real baseline score

* Publish the runtime as `Qwen2.5-7B-Instruct.Q8_0.gguf` + `Modelfile.chat`, and mark the training
  base **UNKNOWN** until an adapter or training log is recovered.
* Generate completions for `test_in_domain` + `test_ood` and run
  `python scripts/eval/harness.py --generations …` to get the first honest numbers: PASS rate,
  rejection-reason histogram, per-family and per-language breakdown.
* Only then discuss training. Any comparison must use the frozen split (`manifest.sha256`).

## 4. Semantic scoring (the gap the string matcher hid)

`nut_001` was answered with a screw and passed. Add:
1. a **family classifier** on the generated code (reuse `lib_data.classify_family`) and a
   `FAMILY_MISMATCH` rejection;
2. **parameter coverage**: every number in the prompt must appear in the code (and vice-versa),
   reusing the audit's `param_mapping_issues` logic as a scored metric rather than a warning;
3. **BOSL2 idiom check**: prefer `screw()/nut()/spur_gear()` over hand-rolled `difference()` when
   the family has a BOSL2 constructor (audit measured 7 rows that do not).

## 5. Standards-aware assembler (long-term thesis)

For families with a closed parameter space (screws, nuts, gears, pulleys) move the LLM out of the
geometry path: NL → JSON spec (validated against ISO tables in `third_party/BOSL2`) → deterministic
emitter. The dataset already contains the spec-level structure (`params`); the assembler makes the
output correct by construction and shrinks the model's job to parsing.

## 6. Dataset growth (after 1–5)

* Fix the 4 twin pairs whose FA prompt carries numbers the EN prompt omits (prompt sync is a
  versioned transform, not a silent edit).
* Grow `test_ood` with *new* skeletons rather than new numbers — the current OOD block is small
  (104 rows) because the corpus is 918 skeletons deep and mostly paraphrases.
* Keep `Screw+Gear ≈ 62 %` visible: report per-family, macro-average, and publish class weights
  (`split_summary.json → class_weights`) so nobody mistakes a corpus average for capability.
