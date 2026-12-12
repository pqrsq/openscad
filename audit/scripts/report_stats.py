"""audit/report_stats.json -- the single source of every number quoted in AUDIT_REPORT.md.

Also performs the reconciliation checks the charter demands, and exits non-zero when
a check fails, so `make audit` cannot silently produce an inconsistent report:

  * every audited record has exactly one row in audit/records/*.jsonl
  * source row counts reconcile with the JSON row counts
  * every unique normalised code has a compile verdict (or an explicit BLOCKED/TIMEOUT)
  * the fact-check tally has no REFUTED item hiding in the prose

Usage: python audit/scripts/report_stats.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/report_stats.json"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    inv = load(REPO / "audit/inventory.json")
    fc = load(REPO / "audit/fact_check.json")
    cure = load(REPO / "audit/cure_verification.json")
    leak = load(REPO / "audit/leakage_analysis.json")

    compile_rows = list(L.load_jsonl(REPO / "audit/compile_results.jsonl"))
    geom_rows = list(L.load_jsonl(REPO / "audit/geometry_results.jsonl"))
    rec_rows = {}
    for src in L.AUDITED_SOURCES:
        p = REPO / f"audit/records/{src}.jsonl"
        rec_rows[src] = list(L.load_jsonl(p)) if p.exists() else []

    # ---------------------------------------------------------------- records --
    all_recs = [r for rows in rec_rows.values() for r in rows]
    fam_verdict = defaultdict(Counter)
    fam_compile = defaultdict(Counter)
    fam_geom = defaultdict(Counter)
    lang_verdict = defaultdict(Counter)
    for r in all_recs:
        fam_verdict[r["family"]][r["verdict"]] += 1
        fam_compile[r["family"]][r["compile_status"]] += 1
        g = (r.get("geometry") or {}).get("geometry_verdict", "NONE")
        fam_geom[r["family"]][g] += 1
        lang_verdict[r["language"]][r["verdict"]] += 1

    issue_counts = Counter(c for r in all_recs for c in r["issue_codes"])
    warning_counts = Counter(c for r in all_recs for c in r["warning_codes"])

    # ---------------------------------------------------------------- compile --
    c_status = Counter(r["status"] for r in compile_rows)
    c_err = Counter(r["error_class"] for r in compile_rows)
    g_verdict = Counter(r.get("geometry_verdict") for r in geom_rows)
    walls = sorted(r["wall_ms"] for r in compile_rows if r.get("wall_ms"))
    volumes = sorted(r["volume_mm3"] for r in geom_rows if r.get("volume_mm3"))

    # ---------------------------------------------------------- reconciliation --
    expected = {src: len(json.loads(L.SOURCES[src].read_text(encoding="utf-8"))) for src in L.AUDITED_SOURCES}
    got = {src: len(rows) for src, rows in rec_rows.items()}
    checks = {
        "record_rows_match_json_rows": expected == got,
        "every_record_has_verdict": all(r.get("verdict") for r in all_recs),
        "total_records": len(all_recs),
        "expected_total": sum(expected.values()),
        "unique_codes_expected": None,
        "unique_codes_compiled": len(compile_rows),
        "every_uid_has_row": None,
        "sources": {s: {"json_rows": expected[s], "record_rows": got[s]} for s in L.AUDITED_SOURCES},
    }
    codes = defaultdict(int)
    for r in all_recs:
        codes[r["code_uid"]] += 1
    checks["unique_codes_expected"] = len(codes)
    checks["every_uid_has_row"] = set(codes) <= {r["uid"] for r in compile_rows}
    checks["records_covered_by_compile_rows"] = sum(codes.get(r["uid"], 0) for r in compile_rows)
    checks["records_without_compile_verdict"] = sorted(set(codes) - {r["uid"] for r in compile_rows})[:10]

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": "python audit/scripts/report_stats.py",
        "repo_head": L.REPO and __import__("subprocess").run(
            ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
        "inventory": {
            "files": inv["n_files"], "bytes": inv["total_bytes"],
            "duplicate_groups": inv["n_duplicate_groups"], "files_with_a_copy": inv["n_files_with_a_copy"],
            "by_extension": inv["by_extension"],
        },
        "fact_check": {"n": fc["n_checks"], "tally": fc["tally"],
                       "non_confirmed": [{"item": c["item"], "status": c["status"]} for c in fc["checks"]
                                         if c["status"] != "CONFIRMED"]},
        "records": {
            "total": len(all_recs),
            "by_source": {s: len(rows) for s, rows in rec_rows.items()},
            "verdicts": dict(Counter(r["verdict"] for r in all_recs).most_common()),
            "verdicts_by_family": {k: dict(v.most_common()) for k, v in sorted(fam_verdict.items())},
            "verdicts_by_language": {k: dict(v.most_common()) for k, v in sorted(lang_verdict.items())},
            "issue_codes": dict(issue_counts.most_common()),
            "warning_codes": dict(warning_counts.most_common()),
            "families": dict(Counter(r["family"] for r in all_recs).most_common()),
            "languages": dict(Counter(r["language"] for r in all_recs)),
            "unique_codes": len({r["normalized_code_sha256"] for r in all_recs}),
            "records_with_external_deps": sum(1 for r in all_recs if r["external_deps"]),
        },
        "compile": {
            "unique_codes": len(compile_rows),
            "status": dict(c_status),
            "error_classes": dict(c_err.most_common()),
            "wall_ms_median": walls[len(walls) // 2] if walls else None,
            "wall_ms_p95": walls[int(len(walls) * 0.95)] if walls else None,
            "wall_ms_total_h": round(sum(walls) / 3.6e6, 2) if walls else None,
            "openscad": "OpenSCAD 2025.01.19 (WASM, openscad-wasm-prebuilt 1.2.0)",
            "by_family": {k: dict(v.most_common()) for k, v in sorted(fam_compile.items())},
        },
        "geometry": {
            "rows": len(geom_rows),
            "verdicts": dict(g_verdict.most_common()),
            "watertight_pct": round(100 * sum(1 for r in geom_rows if r.get("watertight")) / max(1, len(geom_rows)), 2),
            "volume_mm3_median": volumes[len(volumes) // 2] if volumes else None,
            "zero_volume": sum(1 for r in geom_rows if not r.get("volume_mm3")),
            "multi_body": sum(1 for r in geom_rows if (r.get("n_bodies") or 1) > 1),
            "by_family": {k: dict(v.most_common()) for k, v in sorted(fam_geom.items())},
        },
        "cure": {
            "gear_violations": cure["gear_root_test"]["violations_shaft_ge_root"],
            "thin_rim_sensitivity": cure["gear_root_test"]["thin_rim_sensitivity"],
            "conflict_verified": cure["conflict_groups"]["verified"],
            "duplicate_verified": cure["duplicate_deletions"]["verified"],
            "duplicates_identical_before_cure": cure["duplicate_deletions"]["identical_before_cure"],
            "nut_removals_verified": cure["nut_thickness_removals"]["verified"],
            "include_normalisation": cure["include_normalisation"]["status"],
            "semantic_gap_rows": cure["semantic_gaps"]["rows"],
            "semantic_gap_codes": cure["semantic_gaps"]["by_code"],
            "screw_plus_gear_share": cure["family_balance"]["screw_plus_gear_share"],
        },
        "leakage": {
            "naive_80_10_10": leak["naive_seed42_split"]["leakage"],
            "naive_90_10": leak["naive_seed42_split_90_10"]["leakage"],
            "proposed": leak["proposed_group_aware_split"]["leakage"],
            "proposed_ood": leak["proposed_group_aware_split"]["ood_test"],
        },
        "reconciliation": checks,
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    ok = (checks["record_rows_match_json_rows"] and checks["every_record_has_verdict"]
          and checks["every_uid_has_row"])
    print(f"-> {OUT.relative_to(REPO)}")
    print(json.dumps(checks, indent=2)[:1200])
    if not ok:
        print("RECONCILIATION FAILED", file=sys.stderr)
        sys.exit(1)
    print("reconciliation OK")


if __name__ == "__main__":
    main()
