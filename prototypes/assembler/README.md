# B3 — hybrid assembler and the architecture ceiling

A spec language for three families (spur gear, metric screw, hex nut), a deterministic emitter that
turns a validated spec into OpenSCAD/BOSL2, and a ceiling test that asks the only question that
matters for a hybrid: **if parameter extraction were perfect, how much of the corpus could this
architecture reproduce?** No model runs here. The spec for each gold row is derived from that row's
own `params` and `code`, so the result is an upper bound on any extractor reading the same row.

Run it with `.venv/bin/python prototypes/assembler/ceiling.py --calibrate 4` (add `--resume` to
reuse renders and re-measure; `--dry-run` to derive without rendering). Evidence lands in
`prototypes/assembler/out/` and is copied to `reports/assembler/`.

## Result — v2.0.1, three families, 2,985 rows

| family | rows | spec derived | multi-instance | emitted | rendered | matched | ceiling (all rows) | of derived | of rendered |
|---|---|---|---|---|---|---|---|---|---|
| Gear | 1,369 | 934 | 0 | 928 | 928 | **928** | 67.8 % | 99.4 % | 100 % |
| Screw | 1,180 | 1,174 | 2 | 1,174 | 938 | **938** | 79.5 % | 79.9 % | 100 % |
| Nut | 436 | 436 | 0 | 406 | 406 | **406** | 93.1 % | 93.1 % | 100 % |
| **all** | **2,985** | **2,544** | **2** | **2,508** | **2,272** | **2,272** | **76.1 %** [74.6, 77.6] | 89.3 % | 100 % |

**The ceiling is 76.1 %** of these families' rows reproduced end-to-end. The sharper number is the
last column: of the 1,181 distinct programs the pinned toolchain actually produced, **every single one
matched its gold row** inside 1 % bbox / 2 % volume. Nothing failed on geometry.

Calibration: 12 gold programs re-rendered from their own code; **11 reproduce the dataset's recorded
geometry exactly** (0.0 relative delta on bbox and volume). The 12th is a torx screw whose gold code
crashes the WASM build — see below.

## What the missing 713 rows are

| cause | rows | detail |
|---|---|---|
| outside the schema | 439 | 435 gears use `helical` / `herringbone` / `slices` / `pressure_angle`; 4 screws pass `thread_len` or `thread`. No spec is invented for these. |
| physically invalid gold row | 36 | 30 nuts whose `nutwidth` contradicts the ISO 4032 table for their spec, 6 gears whose bore leaves no rim. Real findings about the data, reported as `INVALID`, not worked around. |
| toolchain | 236 | every torx screw. The **gold** code crashes the same WASM backend (`WASM_CRASH`), and these are exactly the 236 `kernel_native` rows in v2.0.1 — a limit of the local renderer, not of the emitted code. |
| arrangement | 2 | `main:2037`, `main:2999`: the gold program places the screw three times in a `for` loop. One spec, one solid, so the row is counted apart rather than as a mismatch. |

So the 23.9 pp gap decomposes as 14.7 pp schema coverage, 7.9 pp a WASM crash, 1.2 pp refusals,
0.07 pp instancing.

## What this does not measure

* **Tolerances are declared up front and are tighter than G4.** 1 % on every bbox axis and 2 % on
  volume, applied identically to all rows. G4 allows 6 % (gear tip diameter) and 8 % (nut across
  flats) on bbox, so a `MATCH` here is not a loose band: a 1 % agreement is a much stronger claim
  than the gate requires.
* **Gear comparisons are mesh-to-mesh.** All 1,279 in-schema spur-gear rows carry `mesh_only`
  warrant; the 90 gear rows the corpus verified on the kernel are all helical, i.e. outside the
  schema. Both sides of a gear match are therefore tessellation measurements, and the agreement
  says the emitter tessellates like the gold program, not that a kernel confirmed a volume.
* **WASM only.** The 236 torx rows were not re-rendered on a native OpenSCAD. That is the one
  check that could turn 7.9 pp of the gap into matches, and it needs the owner's machine
  G10-style native run.
* **One spec, one solid.** Arrangements are excluded, not modelled. Extending the emitter to a
  repeated-placement wrapper is a small change; it is not done here because only 2 rows need it.
* **Deduplication.** 2,508 emitted rows share 1,181 distinct programs; each program is rendered
  once and its measurement is reused. Row counts, not program counts, are reported.
* **Measurement is separated from rendering.** The probe runs sequentially after all renders and
  its result is cached beside the STL. On a 3 GB box a probe child starved by concurrent renders
  dies; that is recorded as `PROBE_FAILED`, never as "no geometry" — the failure mode this project
  has caught three times now, and the reason the first run of this test reported a ceiling of 0.
