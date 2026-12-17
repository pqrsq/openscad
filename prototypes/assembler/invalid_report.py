#!/usr/bin/env python3
"""A2.3 — the invalid-gold report: which gold rows the assembler refuses, why G4 did not catch them.

Reads the ceiling run's own output (`out/cases.jsonl`, `out/refused.json`) and the dataset, and writes
`reports/assembler/invalid_gold.json`.  No rendering, no judgement beyond what the files say.

The two questions this answers:

* **what is wrong** — the row id, its spec, the violated clause (ISO 4032 across-flats from the pinned
  BOSL2 table; the rim left by the bore against BOSL2's dedendum), and the magnitude;
* **why gate G4 passed it** — G4's own `param_checks` for that row, quoted verbatim.  For a nut with a
  `nutwidth` the across-flats check is *skipped* (the check is written for the standard table case);
  for a gear nothing relates `shaft_diam` to the root radius, so there is nothing to fail.

Usage:  python prototypes/assembler/invalid_report.py [--out reports/assembler/invalid_gold.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

import assembler as A  # noqa: E402

DATA = REPO / "data" / "v2.0.1"
OUT = HERE / "out"


def dataset_rows() -> dict[str, dict]:
    path = DATA / "dataset.jsonl"
    return {r["id"]: r for r in (json.loads(l) for l in path.read_text(encoding="utf-8").splitlines()
                                 if l.strip())}


def cases_path() -> Path:
    """The run's own output, or the committed copy in reports/ (out/ is regenerated, not tracked)."""
    return OUT / "cases.jsonl" if (OUT / "cases.jsonl").exists() \
        else REPO / "reports" / "assembler" / "ceiling_cases.jsonl"


def refused_by_id() -> dict[str, dict]:
    path = OUT / "refused.json" if (OUT / "refused.json").exists() \
        else REPO / "reports" / "assembler" / "refused.json"
    if not path.exists():
        return {}
    out = {}
    for fam in json.loads(path.read_text(encoding="utf-8"))["families"].values():
        for row in fam["rows"]:
            out[row["id"]] = row
    return out


def nut_clause(spec: dict) -> dict:
    t = A.tables()
    row = t.nut(spec["spec"]) or {}
    iso = row.get("width")
    got = spec.get("nutwidth")
    return {"clause": "ISO 4032 (hex nut, width across flats), as pinned in third_party/BOSL2/screws.scad",
            "iso4032_across_flats_mm": iso, "specified_across_flats_mm": got,
            "deviation_mm": round(abs(float(got) - float(iso)), 3) if iso and got is not None else None,
            "deviation_pct": round(100 * abs(float(got) - float(iso)) / float(iso), 1)
            if iso and got is not None else None}


def gear_clause(spec: dict) -> dict:
    m, z = float(spec["module"]), int(spec["teeth"])
    root_r = m * (z / 2 - A.DEDENDUM_MODULES)
    shaft_r = float(spec.get("shaft_diam") or 0) / 2
    return {"clause": "BOSL2 spur gear geometry: root radius = m*(z/2 - 1.25), and a rim must remain "
                      "between the bore and the root circle",
            "module_mm": m, "teeth": z,
            "root_radius_mm": round(root_r, 3), "bore_radius_mm": round(shaft_r, 3),
            "rim_left_mm": round(root_r - shaft_r, 3),
            "minimum_rim_mm": round(max(0.5, 0.5 * m), 3)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(REPO / "reports" / "assembler" / "invalid_gold.json"))
    args = ap.parse_args(argv)

    rows = dataset_rows()
    cases = [json.loads(l) for l in cases_path().read_text(encoding="utf-8").splitlines()
             if l.strip()]
    refused = refused_by_id()

    bad = [c for c in cases if c.get("outcome") == A.INVALID]
    by_code: dict[str, list] = {}
    for rec in bad:
        row = rows[rec["id"]]
        problem = (rec.get("assembler") or {}).get("problems", [{}])[0]
        clause = nut_clause(rec["spec"]) if rec["family"] == "Nut" else gear_clause(rec["spec"])
        g4 = [{"check": c["check"], "status": c["status"]} for c in row["validation"]["param_checks"]]
        entry = {
            "id": rec["id"], "family": rec["family"], "split": row["splits"]["split"],
            "language": row["language"], "problem": problem.get("code"),
            "detail": problem.get("detail"), "spec": rec["spec"], "params": row["params"],
            "code": row["code"].strip(),
            "gold_geometry": row["validation"]["bbox"],
            "warrant": row["validation"]["geometry_warrant"],
            "g4_param_checks": g4,
            "g4_verdict": ("SKIP: the across-flats check is only applied when no `nutwidth` is given"
                           if any(c["status"] == "SKIP" for c in g4)
                           else "PASS: no G4 check relates the bore to the root circle"),
            "clause": clause,
            "standards_conflicts": A.standards_conflicts(rec["spec"]),
        }
        if rec["id"] in refused:
            r = refused[rec["id"]]
            entry["permissive_policy"] = {"outcome": r.get("outcome"),
                                          "comparison": r.get("comparison")}
        by_code.setdefault(problem.get("code") or "UNKNOWN", []).append(entry)

    summary = {
        "dataset": "v2.0.1",
        "families": sorted({e["family"] for v in by_code.values() for e in v}),
        "rows": len(bad),
        "by_problem": {code: len(v) for code, v in sorted(by_code.items())},
        "g4_checks_that_should_have_caught_them": {
            "nut": "none — G4's `across_flats_iso4032` bails when `nutwidth` is present and falls through "
                   "to `no_analytic_expectation` (SKIP). A missing branch, not a missing tolerance.",
            "gear": "none — G4 checks tip diameter (lower/upper bound), the pitch-diameter identity and "
                    "volume > 0. Nothing compares `shaft_diam` with the root radius, so a bore that eats "
                    "the teeth passes every check.",
        },
        "are_they_broken_solids": False,
        "quarantine_proposal": {
            "recommend": "no",
            "why": "Both are buildable parts: BOSL2 renders them and the assembler can emit them under "
                   "policy='permissive'. What is wrong is the corpus's own claim that these are standard "
                   "fasteners (nut) or a gear with a rim (gear). Quarantining would delete valid programs "
                   "to protect a label; the label is the thing to fix.",
            "instead": [
                "add the two checks to G4 in the next version: across-flats within 8 % of ISO 4032 when a "
                "`spec` is given, and rim >= 0.5*module for a gear with a bore",
                "then either (a) keep the rows and mark them `standard=false`, or (b) reclassify them as "
                "`NONCONFORMING` evidence with their own count — both are visible; deletion is not",
                "do not change v2.0.1 or v2.0.2 bytes: this is a change for a version that says so",
            ],
            "note": "BOSL2 will refuse a nut whose across-flats is smaller than its thread if it is "
                    "unbuildable; every row here is a *larger* nut, i.e. physically fine.",
        },
        "evidence": {
            "cases": "prototypes/assembler/out/cases.jsonl",
            "refused_measurements": "prototypes/assembler/out/refused.json",
        },
        "detail": by_code,
    }
    # positive fixtures: the same rows, ready to be used as standards-awareness examples rather
    # than as silent passes.  One record per row, with the clause, the two numbers and the prompt.
    fixtures = []
    for code_rows in by_code.values():
        for e in code_rows:
            row = rows[e["id"]]
            fixtures.append({"id": e["id"], "family": e["family"], "split": e["split"],
                             "language": e["language"], "prompt": row["prompt"],
                             "code": e["code"], "spec": e["spec"],
                             "standards_conflicts": e["standards_conflicts"],
                             "policy_default": "refused (strict)",
                             "why_not_a_silent_pass": "the code is prompt-faithful; the part "
                                                      "contradicts its standard, and both facts are "
                                                      "reported"})
    fixtures_path = REPO / "prototypes" / "assembler" / "fixtures" / "standards_conflicts.json"
    fixtures_path.parent.mkdir(parents=True, exist_ok=True)
    fixtures_path.write_text(json.dumps({
        "dataset": "v2.0.1",
        "n": len(fixtures),
        "note": "rows whose request contradicts a cited standard; kept as fixtures, not deleted",
        "rows": fixtures,
    }, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("rows", "by_problem", "families")}, indent=1))
    print(f"fixtures: {len(fixtures)} rows -> prototypes/assembler/fixtures/standards_conflicts.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
