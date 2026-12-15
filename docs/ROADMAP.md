## Baselines and the architecture question (opened 2026-12-12)

4. **Run the B0/B1 smoke on the owner's machine, then the pre-registered comparison.** The runner,
   preflight, leakage guard, runtime lock and aggregation are in place and tested
   (`scripts/eval/baseline.py`, `reports/baseline/BASELINE_REPORT.md`); what is missing is a machine
   with a native OpenSCAD and a 7B model. Scope options A–E are priced in the report; the default
   recommendation is the 150-case stratified run (~1.5 h) before the full 351.
5. ~~Prototype B3 (NL → JSON spec → deterministic BOSL2 assembler) for gear/nut/screw.~~
   **Built and measured** in `prototypes/assembler/` (A2 + A3, the ceiling test). On v2.0.1 the
   architecture reproduces **2,272 of 2,985 rows (76.1 %, 95 % CI 74.6–77.6)** across the three
   families end-to-end, and **every one of the 1,181 distinct programs the toolchain produced
   matched its gold row** inside 1 % bbox / 2 % volume. The gap is 439 rows outside the spec schema
   (435 helical gears), 236 torx screws the WASM backend crashes on (the same crash as their gold
   code — these are the `kernel_native` rows), 36 physically invalid gold rows and 2 arrangements.
   The remaining work is the *extraction* half — NL → spec — now bounded by a measured envelope
   rather than by hope. Next: extend the schema to helices only if the corpus warrants it (435
   rows, and they are the only kernel-verified gears), and re-render the torx rows natively.
6. **Improve B1 retrieval.** BM25 over documentation blocks is a first pass: for `Prim-Cylinder` it
   can rank `isosurface.scad` above `shapes3d.scad`. Ranking by module ownership (query family →
   the file that defines the family's modules) would be a small, measurable improvement, and it
   matters because B1's result is only as good as what it retrieves.
7. **Fix the v2.0.1 manifest gap.** Two entries (`cache/cgal_retest.jsonl`, `cache/spec_probe.json`)
   name files that were never committed, so the manifest cannot be fully verified. Either commit the
   inputs or keep inputs out of the output manifest — in the next version, not by editing v2.0.1.

## Cross-platform determinism (opened 2026-12-12)

1. **Quantise computed `expected` values to a documented precision from v2.0.2 onward.** Analytic
   expectations (`volume_prism`, `volume_cylinder`, …) are computed with the build platform's libm and
   can differ by 1 ULP between glibc and MSVCRT. Rounding them to a fixed number of decimals (and
   documenting that precision in `docs/EVALUATION.md §2`) makes future corpora byte-identical on every
   platform, instead of byte-identical on the one that built them.
2. **Numeric-tolerance mode in `compare.py`.** Today a 1-ULP difference is reported as `DIFF` with the
   differing keys, which is honest but blunt. The mode should parse both sides as JSON and report
   `ULP: 1` for numeric fields, so platform noise and real drift are distinguishable at a glance.
   A difference of ≤1 ULP in a field whose name ends in `expected`/`tolerance` is not a defect.
3. ~~Eval resolution tests must isolate themselves with `roots=`.~~ **Done** in `0bf6582`:
   `_candidates(roots=…)` / `renderer_status(roots=…)` exist and both resolution tests use them, so a
   machine with OpenSCAD installed no longer leaks into the fixtures.

# Roadmap

Ordered by dependency, not by wish. Everything here is a *follow-up to v2.0.0*, which deliberately
stopped before training.

## 1. Pulley family — rewrite, don't vendor (blocks 313 rows)

The 313 pulley records call `pulley3DP(...)` from `pulley-generator.scad`, which is not in the
repository, not in BOSL2, and **has no declared licence in any upstream copy**
(`IanSC/openscad.pulley-generator`, `rbuckland/openscad.parametric-pulley`). With the library
supplied by hand, 160/160 programs compile and a 12-row CGAL sample renders 12/12 valid solids —
the code is good, the paperwork is missing.

Provenance settled 2026-12-12 (`reports/pulley_provenance.json`): the owner's local copy is the
IanSC fork byte-for-byte (27,125 bytes), headed *"Parametric Pulley with multiple belt profiles /
by droftarts January 2012 / by isc August 2021"*, crediting thing:11256, prusajr/PrusaMendel,
thing:3104 (GilesBathgate) and thing:2079 (nophead). A licence search of the file returns nothing
but credit URLs, and GitHub reports no licence for the repo. The quarantine therefore stands on
evidence, not on a guess — and one more reason not to vendor it: a local render only works because
a user library directory is searched (see `docs/EVALUATION.md` §3.4).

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

Update 2026-12-12: the smoke test passed on the owner's machine (`main:0009`, 0.076 s, `manifold /
NoError / Genus 0`), so torx is a WASM-only failure — see the changelog. **The full sweep has now
run: 235/235 rendered rows COMPILED and valid, 56 s, OpenSCAD 2026.12.12 native, BOSL2 pinned.** What
remains is not rendering: `--summarise` (expect 236 of 236 covered), `--ingest 2.0.1`, then a build
with `V2_ACCEPT_NATIVE=1`, gated by G10_native_coverage.

Plan:
1. ~~Run the native sweep~~ **done 2026-12-12** (235/235 rendered). Run the second sweep for the
   PolySet gap (`--poly-set-gap`, 1,163 programs, minutes), then publish both into **one** version:
   `python scripts/tasks.py native-ingest --version 2.0.1` and
   `python scripts/tasks.py v2 --version 2.0.1 --accept-native`. Full Windows runbook:
   `docs/WINDOWS.md`. `.github/workflows/native-compile.yml` remains the CI path.
2. `python scripts/v2/build.py && make v2 VERSION=2.0.1` — passes are reintegrated with
   `openscad.build = native`, failures are quarantined with `DEFECT_UNSUPPORTED_SPEC` and a reason.
3. Check the native sweep for `DIVERGENT_BACKEND` rows (native and WASM disagreeing) before trusting
   either verdict; those escalate to the owner rather than being quarantined.
4. If the crash turns out to be a BOSL2 2.0.791 bug, file it upstream with the minimal reproducer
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
