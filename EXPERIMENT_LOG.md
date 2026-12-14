# EXPERIMENT_LOG.md

One entry per experiment, appended, never rewritten. An entry is a record of what was executed and
what it showed — including the runs that produced nothing usable, which are the ones usually deleted.

Format: `E<n> — <date> — <what was run>` / **result** / **decision it supports** / **artefacts**.

---

## E1 — 2026-12-12 — Preflight of `data/v2.0.1` against its own manifest

**Run:** `python scripts/eval/baseline.py preflight` (9 manifest entries; 4 splits + `dataset.jsonl`
required, plus a cross-check of the two test hashes against `gates.json → G7`).

**Result:** PASS, with a defect. 7 of 9 entries verify exactly; `split_test_in_domain.jsonl`
(`76bd829b…`) and `split_test_ood.jsonl` (`892b8d58…`) match both the manifest and G7. The other two
entries — `cache/cgal_retest.jsonl` and `cache/spec_probe.json` — are **listed in the manifest but do
not exist in the repository**, so nobody can verify them.

**Decision it supports:** the frozen test splits are intact and a baseline may proceed against them;
the publish itself has a provenance gap. Fix in the next version (commit the cache, or stop listing
inputs in the output manifest). Not a reason to distrust the splits — a reason not to call the
manifest complete.

**Artefacts:** `reports/baseline/BASELINE_REPORT.md` §2; `scripts/eval/tests/test_baseline.py::
TestPreflight` (including the test that pins this gap so it cannot be silently "fixed" by deletion).

---

## E2 — 2026-12-12 — Smoke: 10 cases × {B0, B1}, stub client, no renderer

**Run:** `python scripts/eval/baseline.py smoke --client stub` — 5 in-domain + 5 OOD, 6 FA / 4 EN, on
the owner's corpus, in an environment with **no Ollama, no model and no OpenSCAD**.

**Result:** 20 records, all `UNTESTABLE_TOOLING`; 0 leakage problems across 20 prompts with 350 test
rows guarded per prompt; runtime lock verified on every request (`3b76cb7e…`); preflight 18 ms,
retrieval 48 ms/case, guard 24 ms/case; B0 prompts 107–174 chars, B1 prompts 3,524–4,650 chars.
**No model latency and no token counts are reported: none were measured.** Stub output is not
evidence, and `aggregate()` returns `BLOCKED` for it.

**Decision it supports:** the pipeline (preflight → few-shot → retrieval → generate → extract →
score → repair → aggregate → decision) is correct and fails closed. The pre-registered rule **cannot**
be applied yet: `decision = BLOCKED`. Go/no-go awaits the owner's run.

**Artefacts:** `reports/baseline/smoke-stub/{cases.jsonl,summary.json}`;
`reports/baseline/BASELINE_REPORT.md` §4–§6.

---

## E3 — pending — Smoke: 10 cases × {B0, B1}, native OpenSCAD + Ollama on the owner's laptop

**Not yet run.** Requires `ollama pull qwen2.5:7b-instruct-q4_K_M` and
`python scripts/tasks.py baseline --openscad "<openscad.com>" smoke --client ollama ...`.
This entry stays here as a hole until it is filled: a report that lists only completed runs hides
the fact that the decisive one is missing.

**Will produce:** per-case wall-clock and token counts, real verdicts, the first honest
`test_in_domain` / `test_ood` rates, and the repair-loop cost.

**Artefacts (expected):** `reports/baseline/smoke-owner/`.

---

## E4 — pending — Stage-1 stratified run (100 in-domain + 50 OOD × 2 baselines)

**Not approved yet.** Scope option B in `BASELINE_REPORT.md` §10; ~1.5 h on a 6 GB laptop GPU.
Blocked on E3 being read.

---

## Rules this log is kept under

1. An entry states what was **executed**. A plan is a plan, not an entry.
2. Every number in an entry points at a file that contains it.
3. Runs that failed, produced nothing, or turned out to be invalid are recorded, not removed.
4. No entry may claim a model was measured when a stub, a fixture or a cached answer produced the
   number.
