# A3 — the ceiling's blind spots, a standards policy for the owner, and the extraction smoke

One page. Every number below is measured in this tree unless it says *expected*; the artefacts are
`reports/gate_changes/v2.0.3_proposal.json`, `prototypes/assembler/fixtures/standards_conflicts.json`
and `reports/extraction/`.

## 1. Two blind spots closed — and G4 now fails 36 rows

v2.0.2's G4 reported `PASS 8,191 / SKIP 324 / FAIL 0`. Two holes in the check language, not in the
data: the nut branch **bailed** the moment a `nutwidth` was present (recording
`no_analytic_expectation`), so 38 nut rows were never tested against ISO 4032's width across flats;
and **no check related a gear's bore to its root circle**, so a bore that eats the teeth passed.
Both are now implemented from the pinned `third_party/BOSL2` tables — `nutwidth_vs_iso4032`
(`|nutwidth − AF| ≤ 0.05 mm`) and `rim_after_bore` (`shaft_diam/2 ≤ m·(z/2 − 1.25) − max(0.5, m/2)`,
i.e. at least half a module of rim) — with the ISO clause and the dedendum relation cited in the
annotation, not in a comment.

| | SKIP | PASS | FAIL | checks |
|---|---|---|---|---|
| v2.0.2 (published) | 324 | 8,191 | 0 | 8,515 |
| this tree | 286 | 9,187 | **36** | 9,509 |

The delta is fully accounted for: 956 gears gain `rim_after_bore`, 38 nut rows swap one SKIP for two
real checks (+994 checks), 6 rim and 30 nut checks FAIL. The 36 failing rows are also exactly the 36
the deterministic assembler refuses — symmetric difference **empty**, neither set computed from the
other — and they are the same 36 named in `invalid_gold.json`. An 8 % *relative* tolerance was tried
first and let three non-standard nuts (M12 19 vs 18, M10 17 vs 16, M8 14 vs 13) pass; the absolute
0.05 mm rule is what the assembler already used and it is the one that holds.

**A published gate result may not be edited, so it is proposed, not applied:** v2.0.3 keeps
v2.0.2's rows byte-identical except `validation.param_checks`, publishes `G4: FAIL 36`, and adds
`G11_declared_conflicts` (PASS iff the failure set equals the 36 annotated fixtures). `all_pass`
becomes `false`. Quarantining the 36 was rejected — the rows are buildable, their gold renders, the
label "standard" is what is wrong. Owner decides; v2.0.1/v2.0.2 bytes untouched, no `data/v2.0.3`.

## 2. Standards-conflict policy — proposal, not a default

A spec whose across-flats contradicts ISO 4032, or whose bore leaves no rim, is now *annotated*
(`clause, expected, requested, unit, deviation, source, consequence`) on both refusal and emission
paths, so a caller can follow the user (`policy="permissive"`) and still warn. The tradeoff, stated:
strict is faithful to a corpus that claims standard hardware but refuses a part the user asked for
and can be built; permissive follows the user yet lets a non-standard fastener through unless the
caller logs the annotation. Recommended: **strict for the corpus/ceiling, permissive plus a mandatory
warning for extraction pipelines**, with the 36 rows kept as positive fixtures for
standards-awareness rather than silences.

## 3. B3 extraction — designed, 10 cases smoked, **accuracy unmeasured**

The pipeline is `NL prompt → JSON spec (schema v2) → assembler → render → geometry vs gold`, so
`end_to_end = coverage × accuracy × chain`. Preflight hashes the frozen splits against the manifest
*and* `gates.json` G7; few-shot comes only from `split_train`; every prompt passes the leakage guard
(`assert_no_leakage`: uid, twin, skeleton+numbers, verbatim prompt, quoted code); the runtime lock
(temp 0, `top_p` 1, `top_k` 1, seed 0, one user turn, empty system) is asserted on every request.

Two arms ran here, **neither with a model** (`--client oracle|stub`, every row `stub: true`):
coverage **10/10 [0.72, 1.00]** and chain **10/10** — every gold spec the assembler was handed
rendered to geometry matching gold (1 % bbox / 2 % volume), by split in-domain 5/5 [0.57, 1.00] and
OOD 5/5 [0.57, 1.00], EN 6/6 [0.61, 1.00] and FA 4/4 [0.51, 1.00], Gear 4/4, Nut 4/4, Screw 2/2,
kernel-verified 7/7 [0.65, 1.00] vs mesh-only 3/3 [0.44, 1.00]. Those are the denominator, not
extraction quality: **`accuracy` is `null` here** because no model answered, and `prompt_eval`/`eval`
timings are `null` for the same reason. Measured non-model cost per case: guard 46 ms, assemble
12 ms, render 2,741 ms (WASM, mean of 10) — rendering, not extraction, will dominate a real run.
For reference, full-corpus coverage is 2,711/2,985 = 90.8 % [89.7, 91.8], so a 10/10 smoke is
consistent with it and estimates nothing.

**Proposed scope, then stop:** one model (`qwen2.5:7b-instruct-q4_K_M`, digest recorded), seed 0,
up to 150 cases split in-domain/OOD, with family quotas and **per-language quotas to be fixed in the
scope** (the selector alternates FA/EN but stops at the family quota, so a widened run skews EN),
reported per stratum with Wilson intervals never averaged. No training, no full sweep.

**Not done, deliberately:** no long run, no training, no native torx sweep (owner's machine: the
seam between `--export-unrendered`, `native_retest.py --programs` and `--native-results` is now
asserted by tests, but the ~98.7 % remains *expected*, not measured).
