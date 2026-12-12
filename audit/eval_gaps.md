# audit/eval_gaps.md — what the existing evaluator does, and what must change

*Scope: `versions/last-versions/v.1.3.0-dead/V.1.3-python/evaluate.py` (182 lines) plus its two
data files. Read, not assumed. One-page summary.*

## 1. What `evaluate.py` actually does

1. **14 hand-written cases** from `../json/v1.3.0_evaluation.json` (keys: `id`, `category`,
   `description`, `prompt`, `expected_requirements`). Categories are nut/screw/gear/…, one case
   each. Fourteen cases for a 3,465-row corpus.
2. **Calls Ollama** at `http://localhost:11434/api/generate` with `temperature: 0.0`, model name
   `"v.1.3"`. No `min_p`, no stop tokens, no template control — it takes whatever the served
   Modelfile says.
3. **Text validation**: `must_contain` (substring), `must_not_contain`, and
   `expected_parameters` (regex `param\s*=\s*value`), aggregated as PASS/FAIL sub-scores.
4. **Compilation**: writes `temp_test_eval.scad` **in the current working directory**, runs a
   **hard-coded Windows** binary `C:\Program Files\OpenSCAD\openscad.exe -o temp.stl temp.scad`
   with a 10 s timeout, deletes the temp files, and treats exit code 0 as PASS.
5. **Overall = text PASS and compile PASS**, dumped to `evaluation_report.json`.

Surviving results (`evaluation_report.json`): **14 rows, 11 PASS, 3 FAIL, 14/14 compiled.**

## 2. Why that number means almost nothing

The harness's own data shows the failure mode:

> case `nut_001`, prompt "یک مهره شش‌گوش M8 با ضخامت DIN بساز" (make an M8 hex nut) —
> the model answered with **`screw(spec="M8", length=40, head="hex")`**.
> `compilation: passed = true`. Overall FAIL was caught only because `must_contain` looked for
> the literal string `nut(`.

A screw is a perfectly valid OpenSCAD program. **Compile success is orthogonal to task success**,
and substring matching is the only thing that caught it. The eval reports 11/14 PASS, i.e. 79 %
"success", on a 14-case set that the same author already knew was weak — while the measured
cross-split leakage of the corpus is 69.7 % (`audit/leakage_analysis.json`). Those numbers are
not comparable and neither is evidence of capability.

Further gaps, all verified by reading the file:

* no geometry at all — no watertightness, volume, bbox, body count, or symmetry check;
* no dimensional check (the prompt's numbers are never compared with the model's);
* `must_contain` measures *token presence*: `include <BOSL2/std.scad>` passes whether or not the
  BOSL2 call is correct, and `expected_parameters` misses defaults, keywords in different order,
  or arguments passed positionally;
* hard-coded OS path, temp files in cwd, no seed record, no per-family or per-language reporting;
* no baseline (raw base model), no held-out set, no confidence intervals, single sample per prompt;
* the 14 cases are Persian-only prompts, so the bilingual claim is untested;
* results are not versioned against a BOSL2 pin, so an API change would silently flip them.

## 3. What is worth reusing

* `clean_code_block()` — strips ``` fences; keep it, but the corpus itself has none, so the
  *training* data and the *eval* data disagree about output formatting (fences must be handled
  consistently in both).
* The `must_contain / must_not_contain / expected_parameters` **schema** — a good place to hang
  structural expectations, once it is demoted from "verdict" to "gate 0".
* The Ollama client and the JSON report shape (`id / overall / text_validation / compilation /
  raw_response`) — cheap to extend and already familiar.

## 4. What must become geometric (proposed eval v2, five gates)

| gate | check | artefact |
|---|---|---|
| G0 structure | ChatML-free answer parses; `include` lines resolve; no markdown fence; family matches prompt | `records.py` columns |
| G1 compile | OpenSCAD (pinned version + flags recorded) exits 0 and writes an STL | `compile_results.jsonl` |
| G2 geometry | STL watertight, consistently wound, positive volume, bbox < 5 m, body count as expected | `geometry_results.jsonl` |
| G3 dimensional | prompt numbers ↔ code numbers ↔ **measured bbox/volume** within tolerance; gear root test; nut/screw spec cross-check | new: `dims.jsonl` |
| G4 standards & fit | ISO/DIN class honoured (`spec`, `thread`, `tolerance`); screw/nut fit (nut bore vs screw major diameter + print clearance); gear pair meshing (centre distance = m(z1+z2)/2, shared module/pressure angle) | new: `fit.jsonl` |

G3/G4 are the project's differentiator — "physically validated" is a claim only G4 can support.
Pulley rows are excluded from G1–G4 until the library question is settled (menu (a)).

**Minimum defensible target for the next eval:** every gate reports a pass rate *per family and
per language*, on the group-aware split from `audit/leakage_analysis.json`, with the model
version, BOSL2 commit and OpenSCAD build recorded in the report header. Anything less repeats
the mistake of quoting 11/14 as if it were evidence.
