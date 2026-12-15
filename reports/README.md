# reports/

Evidence produced *after* v2.0.0 was published. Nothing here is a dataset artefact: `data/v2.0.0`
stays frozen, and every file below is either a measurement that contradicts something the dataset
claims, or the paperwork behind a quarantine decision. Regenerate, don't trust:

| file | produced by | what it shows |
|---|---|---|
| `watertight_recheck.json` | `make recheck-geometry` (`scripts/v2/recheck_geometry.py`) | all 78 programs that were moved to the CGAL backend, re-rendered on the pinned toolchain and measured with the kernel + mesh criterion: 77 have a `manifold / NoError` kernel verdict, **0 have a real hole**, 1 is a raw PolySet. The CGAL split was an export artefact. |
| `assembler/ceiling_cases.jsonl`, `ceiling_summary.json`, `calibration.json` | `python prototypes/assembler/ceiling.py --calibrate 4` (A3, the ceiling test) | per-row result of deriving a spec for all 2,985 gear/screw/nut rows of v2.0.1, emitting, rendering and comparing geometry: 2,272 matches (76.1 %, CI 74.6–77.6), and 100 % of the 1,181 programs the toolchain produced. Every non-match has a named cause; 11 of 12 re-rendered gold programs reproduce their recorded geometry exactly. |
| `pulley_provenance.json` | manual check, 2026-12-12 | the owner's `pulley-generator.scad` is the `IanSC/openscad.pulley-generator` fork byte-for-byte (27,125 bytes); header credits droftarts (2012) / isc (2021) + four upstream designs; a licence search returns nothing but credit URLs, and GitHub reports `license: null`. Supports `LICENSE_UNVERIFIED` for 313 rows. |

Why here and not in `data/`: a published version is immutable (`docs/DATASET_CHANGELOG.md`
"Versioning policy"). These findings change what v2.0.1 has to decide — un-doing the CGAL backend
split, and what to do with the 1,163 programs that never got a kernel verdict at all
(`docs/EVALUATION.md` §3.3) — so they are recorded as reports and left for that version.
