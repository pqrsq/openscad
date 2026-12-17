# B3 — hybrid assembler and the architecture ceiling (schema v2)

A spec language for three families (spur gear, metric screw, hex nut), a deterministic emitter that
turns a validated spec into OpenSCAD/BOSL2, and a ceiling test that asks the only question a hybrid
has to answer: **if parameter extraction were perfect, how much of the corpus could this architecture
reproduce?** No model runs here. Each gold row's spec is derived from that row's own `params` and
`code`, so the result is an upper bound on any extractor reading the same row.

```
python prototypes/assembler/ceiling.py --calibrate 4 --measure-refused     # full run, ~1 h
python prototypes/assembler/ceiling.py --resume                            # reuse renders, re-measure
python prototypes/assembler/invalid_report.py                              # the refusal report
python prototypes/assembler/extraction.py smoke --client oracle            # B3: coverage, no model
python prototypes/assembler/extraction.py smoke --client ollama --model …   # B3: accuracy, 10 cases
```

`extraction.py` is B3: the same assembler, but the spec comes from a prompt instead of the gold code
(`docs/A3_REPORT.md` §3, `docs/A4_STATUS.md`, `reports/extraction/`).  It runs two arms on the same
cases — `oracle` (gold-derived spec: coverage and chain, no model) and `model` (the model's spec:
accuracy) — and reports `end_to_end = coverage x accuracy_on_covered x chain`, stratified by split,
language, family and geometry track with n and a Wilson interval in every cell.  Policy is per arm
and recorded on every row: **oracle strict, model permissive + mandatory warning**, so a permissive
emission still carries its `standards_conflicts` annotation. The row-by-row standards conflicts that this
assembler refuses are also positive fixtures for standards-awareness
(`fixtures/standards_conflicts.json`), and the three-command native path in `docs/WINDOWS.md` §6c has
its file contract asserted by `tests/test_ceiling_native_seam.py`.

## Result — v2.0.1, three families, 2,985 rows, schema v2

| family | rows | spec derived | emitted | rendered | matched | ceiling (all rows) | of derived | of rendered |
|---|---|---|---|---|---|---|---|---|
| Gear | 1,369 | **1,369** | 1,363 | 1,363 | **1,363** | 99.56 % | 99.56 % | 100 % |
| Screw | 1,180 | **1,178** | 1,178 | 942 | **942** | 79.83 % | 79.97 % | 100 % |
| Nut | 436 | **436** | 406 | 406 | **406** | 93.12 % | 93.12 % | 100 % |
| **all** | **2,985** | **2,983** | 2,947 | 2,711 | **2,711** | **90.82 %** [89.73, 91.80] | 90.90 % | **100 %** |

Every program the toolchain could produce still matched gold inside 1 % bbox / 2 % volume — 2,711 of
2,711. Calibration: 11 of 12 gold programs re-rendered from their own code reproduce the recorded
geometry exactly (0.0 delta); the 12th is a torx screw whose *gold* crashes the WASM build.

**Nothing is out of schema any more.** 2,983 of 2,985 rows now yield a spec. What is left is not
coverage, it is four named things, each counted separately:

| what | rows | why it is not a match |
|---|---|---|
| torx screws the local toolchain cannot render | 236 | the WASM build crashes on their **gold** code too (table overflow in both backends). For all 236 the emitted program is the gold program *argument for argument* (`same_program`), so the identity is reported as `unrendered_equivalent`, never as a match: **with them, 98.73 % [98.26, 99.07]** |
| refused by *standards policy* | 36 | 30 hex nuts whose across-flats is larger than ISO 4032, 6 gears bored until <½ module of rim remains. Both are buildable, and measured under `policy="permissive"`: **36/36 match**. With them too, **99.93 % [99.76, 99.98]** |
| gold programs that place the object N times | 2 | `main:2037`, `main:2999` put the screw in a `for` loop; one spec, one solid |

So the architecture ceiling is **90.8 % measured, 98.7 % with the torx identity, 99.9 % if the
standards policy is relaxed** — and the only hard residual is two arrangements. The 76.1 % of round 12
was a coverage artefact, as claimed: schema v2 added `helical`, `herringbone`, `pressure_angle`,
`slices` (gear) and `thread_len`, `thread` (screw), all verified against the pinned
`third_party/BOSL2` signatures, and the gear family went 67.8 % → 99.6 %.

## Schema v2 delta (assembler/1 → assembler/2)

| field | family | type | source of truth |
|---|---|---|---|
| `helical` | gear | number, −90 < x < 90 | `spur_gear(helical=)`, BOSL2's own assert |
| `herringbone` | gear | boolean | `spur_gear(herringbone=)` |
| `pressure_angle` | gear | number, 0 < x < 90 | `spur_gear(pressure_angle=)` |
| `slices` | gear | integer ≥ 1 | `spur_gear(slices=)` |
| `thread_len` | screw | number ≥ 0, ≤ `length` | `screw(thread_len=)`; BOSL2 asserts `shank_len >= 0` |
| `thread` | screw | class name \| pitch in mm \| boolean | `screw(thread=)`, as the library documents |

Nothing was removed and no bound was loosened. A helical gear's transverse extents are unchanged by
the twist, so the tip-diameter expectation still applies; the twist itself is reported as
`twist_deg` and quantised to the documented 0.001. The 90 kernel-warrant gears in the corpus are all
helical — so v2 also moves gear evidence from *mesh-to-mesh only* to **90 kernel-verified gear
matches**, alongside 1,273 mesh-only ones.

## What this does not measure

* **Tolerances**: 1 % on every bbox axis, 2 % on volume, declared up front and applied to all rows.
  G4 allows 6 % (gear tip) and 8 % (nut across-flats), so a match here is not a loose band.
* **The torx 236 are an identity, not a measurement.** They are excluded from every measured rate and
  reported only as the conditional. `--export-unrendered` + `scripts/native_retest.py` +
  `--native-results` turns them into measurements on a machine with a native OpenSCAD
  (`docs/WINDOWS.md` §6c); the sandbox has none, and the WASM build cannot render them in either
  backend.
* **The 36 refusals are policy *and* physics.** They are emitted and measured under
  `policy="permissive"` and kept out of the ceiling; the reason they matter is the dataset (see
  `reports/assembler/invalid_gold.json`, `reports/gate_changes/v2.0.3_proposal.json` and
  `docs/DATASET_CHANGELOG.md`), not the assembler. Since A3.1 the dataset's own G4 names the same 36
  rows, so this is no longer a disagreement between two gates: `standards_conflicts()` annotates each
  one with `{clause, expected, requested, unit, deviation, source}` on both the refusal and the
  emission path, and the policy is a proposal for the owner (`docs/A3_REPORT.md` §2), not a default.
* **One spec, one solid.** Arrangements are excluded, not modelled.
* **Deduplication**: 2,947 emitted rows share 1,618 distinct programs; each program is rendered once
  and measured once (cached beside the STL), row counts are reported.
* **Measurement is separate from rendering**, and a probe that dies is `PROBE_FAILED`, never "no
  geometry".
