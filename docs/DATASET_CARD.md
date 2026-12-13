# Dataset card — v2.0.0

**Built:** 2026-12-12 from `versions/Current/V.1.5.0/data/` (main 3,465 + helical 435 + new-nut 210).
**Gate status:** G1–G8 **all PASS** (`data/v2.0.0/gates.json`). **No training has been run on it.**

## 1. What is in it

| | rows | note |
|---|---|---|
| **included** | **3,519** | `dataset.jsonl`, 2,290 unique programs |
| quarantined | 355 | per-record reason, nothing deleted (`quarantine.jsonl`) |
| pending native verdict | 236 | torx, not a defect (`pending_native.jsonl`) |
| **input total** | **4,110** | 3,519 + 355 + 236 — the ledger closes exactly |

By source: main 2,907 of 3,465 · helical 435 of 435 · new-nut 177 of 210.

By family: Gear 1,369 · Screw 944 · Nut 436 · Boolean/Hole 402 · Prim-Cylinder 156 · Prim-Cube 149 ·
Extrude 41 · Prim-Sphere 20 · Screw+Nut 2.
By language: EN 1,783 · FA 1,736.
By validation backend: manifold 3,343 · cgal 176.

Caveat on that split, measured after publication (2026-12-12, `reports/watertight_recheck.json`): all
78 programs that were moved to CGAL are **closed** meshes (`open_edges = 0`), 77 of them with a
`manifold / NoError` kernel verdict. The move was caused by an export artefact (coincident vertices
welded on write), not by a geometry defect; see `docs/EVALUATION.md` §3.2. The numbers above are the
frozen ones and are not revised here — un-doing the split needs a v2.0.1.

## 2. What was excluded, and why (never silently)

| reason | rows | what it means |
|---|---|---|
| `LICENSE_UNVERIFIED` | 313 | pulley rows; the library they call has no declared licence (searched: `reports/pulley_provenance.json`) |
| `PENDING_NATIVE` | 236 | torx; the WASM evaluator crashes, a native verdict is pending |
| `DEFECT_DUPLICATE` | 26 | new-nut re-instantiated the same program with re-worded prompts |
| `DEFECT_UNSUPPORTED_SPEC` | 11 | prompt asks for a part BOSL2 cannot build → empty object |
| `DEFECT_GEOMETRY` | 4 | not watertight under **either** backend |
| `DEFECT_SEMANTIC` | 1 | valid geometry that removes nothing (`main:2014`) |

Every excluded row keeps its prompt, code, provenance and the evidence that excluded it. Nothing is
deleted; `transform_log.jsonl` has one line per input row with the before/after hash.

## 3. Splits (frozen, hashed)

| split | rows | % |
|---|---|---|
| train | 2,836 | 80.59 |
| val | 346 | 9.83 |
| test_in_domain | 235 | 6.68 |
| test_ood | 102 | 2.90 |

* Twins and repeated programs are **atomic**; a group never straddles two splits.
* `test_ood`: whole prompt skeletons removed from train/val/in-domain.
* `test_in_domain`: the *program* (numeric instantiation, twins together) is held out while its
  prompt skeleton stays in train — that is what "in-domain" means, and it is stated rather than
  implied: 235/235 in-domain rows have a skeleton present in train, 0 share a program with train.
* Automated assertions in `split_summary.json → assertion_problems: []`.

## 4. Imbalance, stated up front

Screw+Gear+Screw+Nut = **65.8 %** of the included rows (2,315 of 3,519). A corpus-average accuracy
is therefore a screw-and-gear accuracy. `split_summary.json → class_weights` publishes per-family
inverse-frequency weights; report macro-averaged and per-family numbers, never only the average.

## 5. What it is not

* **Not a capability score.** No model output has been scored. `eval_report_*.json` are harness
  calibrations (gold answers 120/120 PASS; the 11 defect fixtures 11/11 rejected), not benchmarks.
* **Not complete.** Pulley (313) and torx (236) are 13.4 % of the input and are missing by decision,
  not by oversight — see `ROADMAP.md` items 1–2.
* **Not printability-validated.** Watertight and dimensionally plausible ≠ printable.
* **Not monolingual-clean.** 4 twin pairs have FA prompts carrying numbers the EN twin omits; they
  are shipped as-is and listed in `DATASET_CHANGELOG.md`.

## 6. Provenance and licence

Each record links to `source_file` + `source_index`, and the build re-proves the byte equality of
prompt and code against that source row (gate G8). Code: Apache-2.0. Data: CC BY 4.0. BOSL2
(BSD-2-Clause) is vendored at `8158a705…` in `third_party/BOSL2/`; see `NOTICE`.

## 7. Maintenance

```bash
make v2          # rebuild dataset + splits + gates from the committed cache (≈2 min)
make v2-verify   # re-render 50 stratified programs (G9ii)
make test eval   # harness tests and calibration
```

Any change to the corpus must bump the version directory and append to `docs/DATASET_CHANGELOG.md`.
