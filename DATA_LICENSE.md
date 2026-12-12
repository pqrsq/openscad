# Data licence — CC BY 4.0

The **dataset** in `data/v2.0.0/` (and the historical dataset files under `versions/` that it was
assembled from) is licensed under the **Creative Commons Attribution 4.0 International** licence.

* Human-readable deed: https://creativecommons.org/licenses/by/4.0/
* Canonical legal code: https://creativecommons.org/licenses/by/4.0/legalcode

## What you must do

Attribute the source, link to the licence, and indicate whether you changed anything. A suitable
attribution:

> "OpenSCAD bilingual dataset v2.0.0" (2026), used under CC BY 4.0. Changes were made: rows were
> filtered, quarantined and split as documented in `docs/DATASET_CHANGELOG.md`.

## Third-party attribution that travels with the data

Many records contain OpenSCAD programs whose geometry comes from **BOSL2** (BSD 2-Clause,
Copyright (c) 2017-2019 Revar Desmera) — see `NOTICE` and `third_party/BOSL2/LICENSE`. Code
records are distributed under CC BY 4.0 *in addition to* any rights you already have in BOSL2;
the CC BY grant does not extend to BOSL2 itself.

## What is NOT covered

* `third_party/BOSL2/` — BSD 2-Clause, its own `LICENSE` applies.
* The 313 pulley records — quarantined, **not** granted under any licence, because the library
  they call has no declared licence.
* Model weights — not distributed here.
