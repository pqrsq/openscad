## Baselines and the architecture question (opened 2026-12-12)

4. **Run the B0/B1 smoke on the owner's machine, then the pre-registered comparison.** The runner,
   preflight, leakage guard, runtime lock and aggregation are in place and tested
   (`scripts/eval/baseline.py`, `reports/baseline/BASELINE_REPORT.md`); what is missing is a machine
   with a native OpenSCAD and a 7B model. Scope options A–E are priced in the report; the default
   recommendation is the 150-case stratified run (~1.5 h) before the full 351.
5. ~~Prototype B3 (NL → JSON spec → deterministic BOSL2 assembler) for gear/nut/screw.~~
   **Built, extended to schema v2, and measured** in `prototypes/assembler/` (A2 + A3, the ceiling
   test; A2.1 re-measured). On v2.0.1 the architecture reproduces **2,711 of 2,985 rows (90.8 %,
   95 % CI 89.7–91.8)** end-to-end, and every one of the 1,618 distinct programs the toolchain could
   produce matched its gold row inside 1 % bbox / 2 % volume. Nothing is out of schema: the remaining
   274 rows are 236 torx programs the local WASM build cannot render (their emitted code *is* the gold
   code, argument for argument → **98.7 %**), 36 rows refused by standards policy (all of which match
   under `policy="permissive"` → **99.9 %**) and 2 arrangements. The remaining work is the
   *extraction* half — NL → spec — now bounded by a measured envelope instead of by hope, and the
   native re-render of the torx 236 on the owner's machine (`docs/WINDOWS.md` §6c).
6. **Improve B1 retrieval.** BM25 over documentation blocks is a first pass: for `Prim-Cylinder` it
   can rank `isosurface.scad` above `shapes3d.scad`. Ranking by module ownership (query family →
   the file that defines the family's modules) would be a small, measurable improvement, and it
   matters because B1's result is only as good as what it retrieves.
7. ~~Fix the v2.0.1 manifest gap.~~ **Done in v2.0.2.** The manifest is derived from the files the
   build reads and writes, a published manifest is audited against HEAD, and `native_results.jsonl`
   (the input whose absence silently cost 236 torx rows) is staged byte-exact with provenance and
   hashed — ten entries, all present, verified from a clean clone. See
   `docs/DATASET_CHANGELOG.md` and `scripts/v2/manifest_audit.py`.
