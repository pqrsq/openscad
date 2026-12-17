# reports/

Evidence produced *after* v2.0.0 was published. Nothing here is a dataset artefact: `data/v2.0.0`
stays frozen, and every file below is either a measurement that contradicts something the dataset
claims, or the paperwork behind a quarantine decision. Regenerate, don't trust:

| file | produced by | what it shows |
|---|---|---|
| `watertight_recheck.json` | `make recheck-geometry` (`scripts/v2/recheck_geometry.py`) | all 78 programs that were moved to the CGAL backend, re-rendered on the pinned toolchain and measured with the kernel + mesh criterion: 77 have a `manifold / NoError` kernel verdict, **0 have a real hole**, 1 is a raw PolySet. The CGAL split was an export artefact. |
| `assembler/ceiling_cases.jsonl`, `ceiling_summary.json`, `calibration.json`, `refused.json` | `python prototypes/assembler/ceiling.py --calibrate 4 --measure-refused` (A3 / A2.1, the ceiling test) | per-row result of deriving a spec for all 2,985 gear/screw/nut rows of v2.0.1 under schema v2, emitting, rendering and comparing geometry: **2,711 matches (90.8 %, CI 89.7–91.8)**, 100 % of the 1,618 programs the toolchain produced, 98.7 % counting 236 torx rows whose emitted program is the gold program argument for argument, 99.9 % if the 36 policy refusals are also admitted (they all match — `refused.json`). 11 of 12 re-rendered gold programs reproduce their recorded geometry exactly. |
| `assembler/invalid_gold.json` | `python prototypes/assembler/invalid_report.py` (A2.3) | the 36 gold rows the standards policy refuses: row ids, the violated clause with magnitudes, the G4 `param_checks` that let them through (30 SKIPs, 6 PASSes), and a quarantine recommendation — **no**, the rows are buildable and the label is what is wrong. |
| `gate_changes/v2.0.3_proposal.json` | `scripts/v2/build.py` + `scripts/v2/validate.py` on a scratch tree (A3.1), cross-checked against `assembler.standards_conflicts()` (A3.2) | what a v2.0.3 would change and cost: G4 goes from `PASS 8,191/324 SKIP/0 FAIL` to `FAIL 36` on the same 3,755 rows, the +994 checks and the +36 failures are itemised row-by-row by family, the failing set is identical to the 36 rows the assembler refuses (symmetric difference empty), and three dispositions are costed — publish with `G4 FAIL` + a `G11_declared_conflicts` gate (recommended), quarantine (rejected), or document only (rejected). Nothing published. |
| `extraction/smoke-oracle/`, `extraction/smoke-stub/` | `python prototypes/assembler/extraction.py smoke --client oracle\|stub` (A3.4) | the B3 harness end to end on 10 cases (5 in-domain, 5 OOD; Gear/Nut/Screw; FA+EN): frozen-split preflight, train-only few-shot, the leakage guard on every prompt, the runtime lock on every request, spec → assembler → render → geometry. Oracle arm: coverage 10/10 [0.72, 1.00], chain 10/10, every stratum with its own Wilson interval. **No model answered, so `accuracy`, `prompt_eval` and `eval` are `null` — this is a denominator, not an extraction result.** |
| `pulley_provenance.json` | manual check, 2026-12-12 | the owner's `pulley-generator.scad` is the `IanSC/openscad.pulley-generator` fork byte-for-byte (27,125 bytes); header credits droftarts (2012) / isc (2021) + four upstream designs; a licence search returns nothing but credit URLs, and GitHub reports `license: null`. Supports `LICENSE_UNVERIFIED` for 313 rows. |

Why here and not in `data/`: a published version is immutable (`docs/DATASET_CHANGELOG.md`
"Versioning policy"). These findings change what v2.0.1 has to decide — un-doing the CGAL backend
split, and what to do with the 1,163 programs that never got a kernel verdict at all
(`docs/EVALUATION.md` §3.3) — so they are recorded as reports and left for that version.
