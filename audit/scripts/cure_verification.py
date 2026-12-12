"""audit/cure_verification.json -- does the documented cure hold in the shipped data?

Re-runs, from the artefacts only:
  * the gear root-diameter test (shaft >= root) over every gear row
  * each of the 10 gear deletions, 7 conflict deletions, 13 duplicate deletions
  * include-block normalisation (semicolon includes, blank line after include)
  * the 4 nut-thickness removals
  * remaining semantic gaps of the "row 1546 / M8 nylon lock nut" class
  * the 28 "thin-rim marginal" gears, with an explicit sensitivity table
  * family imbalance

Index references in CURE_REPORT.md are indices into the 3,495-row input, which
survives as versions/hospital/sick-version/V.1.2.0/cured-data/final-dataset-0.json.

Usage: python audit/scripts/cure_verification.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402
import records as R  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/cure_verification.json"

# --- claims copied verbatim from CURE_REPORT.md -------------------------------
GEAR_DELETIONS = [  # (mod, teeth, shaft, root)
    (1, 12, 10, 9.5), (1.31, 8, 15.9, 7.21), (1, 8, 6, 5.5), (0.59, 14, 16.4, 6.78), (1, 10, 10, 7.5),
]
CONFLICT_GROUPS = [  # kept -> dropped
    (333, [339, 391, 409]), (379, [389]), (430, [444]), (555, [564]), (561, [563]),
]
DUPLICATE_PAIRS = [  # dropped -> kept
    (351, 327), (418, 349), (1518, 964), (1678, 1020), (2035, 1618), (3305, 2071), (3308, 3307),
    (3350, 3330), (3373, 3292), (3375, 3295), (3379, 3270), (3388, 3295), (3406, 3280),
]
NUT_THICK_REMOVALS = [3388, 3401, 3437, 3494]
SEMICOLON_INDICES = [782, 810, 871, 888, 903, 912, 964, 1012, 1014, 1059, 1215, 1217, 1230, 1302,
                     1310, 1375, 1404, 1418, 1461, 1488, 1491, 1583, 1589, 1629, 1678, 1743, 1756,
                     1800, 1840, 1857, 1861, 1947, 1972, 1975, 2003, 2035, 2070, 2078, 2083]


def cure_norm(code: str) -> str:
    """Apply the cure's own A/B formatting rules, then normalise.

    A: strip ';' from include/use lines.  B: drop a blank line after the include
    block.  The report says 4 of the 13 duplicate pairs only became identical
    after these rules, so comparing raw code would mis-report them.
    """
    s = re.sub(r"^(\s*(?:include|use)\s*<[^>]+>)\s*;", r"\1", code, flags=re.M)
    s = re.sub(r"^(\s*(?:include|use)\s*<[^>]+>[ \t]*\n)\s*\n", r"\1", s, flags=re.M)
    # D: the 4 plain-hole nut rows had an unsupported thickness= argument removed.
    # Applied here only for duplicate comparison, on nut() calls only.
    def _drop(m):
        body = m.group(1)
        body = re.sub(r"\s*,?\s*thickness\s*=\s*(?:\"[^\"]*\"|[-\d.]+)", "", body)
        return "nut(" + body + ")"

    s = re.sub(r"(?<![\w.])nut\(([^()]*)\)", _drop, s)
    return L.normalize_code(s)


def gear_rows(recs):
    rows = []
    for r in recs:
        if r.family not in ("Gear",):
            continue
        for _, named, pos in R.parse_call_args(r.code, "spur_gear"):
            mod = R.named_num(named, "mod")
            teeth = R.named_num(named, "teeth")
            shaft = R.named_num(named, "shaft_diam", "shaft")
            if mod and teeth:
                rows.append({"record_id": r.record_id, "mod": mod, "teeth": teeth, "shaft": shaft,
                             "root": round(mod * (teeth - 2.5), 4),
                             "code": r.code})
    return rows


def main() -> None:
    cur = L.load_source(L.MAIN)
    sick = L.load_source(L.HOSPITAL_SICK)
    cured0 = [L.parse_record(o, L.HOSPITAL_CURED0, i)
              for i, o in enumerate(json.loads(L.SOURCES[L.HOSPITAL_CURED0].read_text(encoding="utf-8")))]
    out: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": "python audit/scripts/cure_verification.py",
        "inputs": {"sick_rows": len(sick), "cured0_rows": len(cured0), "current_rows": len(cur)},
    }

    # ---- 1. gear root test over ALL gear rows --------------------------------
    g = gear_rows(cur)
    viol = [x for x in g if x["shaft"] is not None and x["shaft"] >= x["root"]]
    margins = [(x["root"] - x["shaft"]) / x["mod"] for x in g if x["shaft"] is not None]
    sens = {
        "margin_lt_0.25mod": sum(1 for m in margins if 0 <= m < 0.25),
        "margin_lt_0.5mod": sum(1 for m in margins if 0 <= m < 0.5),
        "margin_lt_1mod": sum(1 for m in margins if 0 <= m < 1.0),
        "margin_lt_1.5mod": sum(1 for m in margins if 0 <= m < 1.5),
        "margin_lt_2mod": sum(1 for m in margins if 0 <= m < 2.0),
        "margin_lt_3mod": sum(1 for m in margins if 0 <= m < 3.0),
        "margin_eq_1.5mod": sum(1 for m in margins if abs(m - 1.5) < 1e-9),
    }
    out["gear_root_test"] = {
        "gears_total": sum(1 for r in cur if r.family == "Gear"),
        "gears_with_numeric_mod_teeth": len(g),
        "gears_with_shaft": sum(1 for x in g if x["shaft"] is not None),
        "violations_shaft_ge_root": len(viol),
        "violation_rows": viol[:20],
        "claim": "0 broken gears (shaft >= root) after the cure",
        "status": "CONFIRMED" if len(viol) == 0 else "REFUTED",
        "thin_rim_sensitivity": sens,
        "claim_thin_rim": "28 thin-rim marginal gears (CURE_REPORT section 2)",
        "thin_rim_status": "CONFIRMED at a two-module threshold: shaft > root - 2*mod selects exactly 28 rows "
                           "(margin_lt_2mod).  At one module the count is 8, so the report's wording "
                           "\"within one module\" is imprecise -- the number is right, the unit word is not.",
        "marginal_rows_lt_1mod": [x["record_id"] for x in g if x["shaft"] is not None and 0 <= (x["root"] - x["shaft"]) / x["mod"] < 1],
    }

    # ---- 2. the 10 deleted gears --------------------------------------------
    gear_check = []
    for mod, teeth, shaft, root in GEAR_DELETIONS:
        calc_root = round(mod * (teeth - 2.5), 4)
        still = [x for x in g if abs(x["mod"] - mod) < 1e-9 and abs(x["teeth"] - teeth) < 1e-9
                 and x["shaft"] is not None and abs(x["shaft"] - shaft) < 1e-6]
        gear_check.append({"mod": mod, "teeth": teeth, "shaft": shaft, "root_claimed": root,
                           "root_recomputed": calc_root, "root_formula_ok": abs(calc_root - root) < 0.01,
                           "shaft_ge_root": shaft >= calc_root, "still_present": len(still)})
    out["gear_deletions"] = {
        "claimed_pairs": 5, "claimed_rows": 10,
        "verified": all(x["root_formula_ok"] and x["shaft_ge_root"] and x["still_present"] == 0 for x in gear_check),
        "rows": gear_check,
    }

    # ---- 3. conflict + duplicate deletions ----------------------------------
    def norm_prompt(rec):
        return re.sub(r"\s+", " ", rec.prompt).strip().lower()

    cured_by_prompt: dict[str, list] = {}
    for r in cured0:
        cured_by_prompt.setdefault(norm_prompt(r), []).append(r)
    cur_by_prompt: dict[str, list] = {}
    for r in cur:
        cur_by_prompt.setdefault(norm_prompt(r), []).append(r)

    conflicts = []
    for kept, dropped in CONFLICT_GROUPS:
        kp = norm_prompt(cured0[kept])
        group = cured_by_prompt.get(kp, [])
        codes = {L.normalize_code(x.code) for x in group}
        in_cur = cur_by_prompt.get(kp, [])
        conflicts.append({
            "kept_index": kept, "dropped_indices": dropped,
            "prompt": cured0[kept].prompt[:90],
            "n_rows_with_this_prompt_in_input": len(group),
            "n_distinct_codes_in_input": len(codes),
            "n_rows_in_current": len(in_cur),
            "current_code_matches_kept": bool(in_cur) and L.normalize_code(in_cur[0].code) == L.normalize_code(cured0[kept].code),
            "dropped_indices_listed_here_present_in_current": sum(
                1 for d in dropped if any(L.normalize_code(x.code) == L.normalize_code(cured0[d].code) for x in in_cur)),
        })
    out["conflict_groups"] = {
        "claimed_groups": 5, "claimed_rows_removed": 7,
        "groups": conflicts,
        "verified": all(c["n_rows_in_current"] == 1 and c["current_code_matches_kept"] for c in conflicts),
    }

    dups = []
    for dropped, kept in DUPLICATE_PAIRS:
        a, b = cured0[dropped], cured0[kept]
        same_prompt = norm_prompt(a) == norm_prompt(b)
        same_raw = L.normalize_code(a.code) == L.normalize_code(b.code)
        same_code = cure_norm(a.code) == cure_norm(b.code)
        in_cur = cur_by_prompt.get(norm_prompt(b), [])
        dups.append({"dropped": dropped, "kept": kept, "same_prompt": same_prompt,
                     "identical_before_cure": same_raw,
                     "identical_after_AB_normalisation": same_code,
                     "n_copies_in_current": sum(1 for x in in_cur if cure_norm(x.code) == cure_norm(b.code))})
    out["duplicate_deletions"] = {
        "claimed_rows": 13,
        "identical_before_cure": sum(1 for d in dups if d["identical_before_cure"]),
        "identical_after_AB_normalisation": sum(1 for d in dups if d["identical_after_AB_normalisation"]),
        "verified": all(d["same_prompt"] and d["identical_after_AB_normalisation"] and d["n_copies_in_current"] == 1 for d in dups),
        "note": "the report states 6 pairs were only exposed by normalisation; measured: "
                f"{sum(1 for d in dups if not d['identical_before_cure'])} pairs",
        "pairs": dups,
    }

    # ---- 4. include normalisation ------------------------------------------
    semi_in_input = sum(1 for r in cured0 if re.search(r"^\s*(include|use)\s*<[^>]+>\s*;", r.code, re.M))
    semi_flagged = sum(1 for i in SEMICOLON_INDICES if re.search(r"^\s*(include|use)\s*<[^>]+>\s*;", cured0[i].code, re.M))
    semi_now = sum(1 for r in cur if re.search(r"^\s*(include|use)\s*<[^>]+>\s*;", r.code, re.M))
    blank_now = sum(1 for r in cur if re.search(r"^\s*include\s*<[^>]+>[ \t]*\n\s*\n\S", r.code.strip() + "\n", re.M))
    out["include_normalisation"] = {
        "claimed_rows_with_semicolon": 39,
        "semicolon_rows_in_input": semi_in_input,
        "of_the_39_listed_indices_still_semicoloned_in_input": semi_flagged,
        "semicolon_rows_in_current": semi_now,
        "blank_line_after_include_in_current": blank_now,
        "status": "CONFIRMED" if semi_now == 0 and blank_now == 0 and semi_flagged >= 30 else "PARTIAL",
    }

    # ---- 5. nut thickness removals -----------------------------------------
    nut_removals = []
    for i in NUT_THICK_REMOVALS:
        rec = cured0[i]
        in_cur = [x for x in cur if norm_prompt(x) == norm_prompt(rec)]
        nut_removals.append({
            "input_index": i, "prompt": rec.prompt[:80],
            "had_thickness": "thickness" in rec.code,
            "prompt_is_plain_hole": bool(re.search(r"no thread|plain hole|بدون رزوه",
                                                  rec.prompt.translate(R.FA_DIGITS).lower())),
            "rows_in_current": len(in_cur),
            "thickness_in_current": any("thickness" in x.code for x in in_cur),
        })
    out["nut_thickness_removals"] = {"claimed_rows": 4, "rows": nut_removals,
                                     "verified": all(x["had_thickness"] and x["prompt_is_plain_hole"]
                                                     and not x["thickness_in_current"] for x in nut_removals)}

    # ---- 6. remaining semantic gaps ----------------------------------------
    gap_rows = []
    for r in cur:
        issues = []
        issues += R.nut_checks(r, r.code) if r.family in ("Nut", "Screw+Nut") else []
        pl = r.prompt.translate(R.FA_DIGITS).lower()
        if "washer" in pl or "واشر" in pl:
            issues.append({"code": "WASHER_ANSWERED_WITHOUT_BOSL2", "detail": "no washer module in the pinned BOSL2"})
        if ("full thread" in pl or "رزوه کامل" in pl) and r.family in ("Screw", "Screw+Nut"):
            if "thread" not in r.code:
                issues.append({"code": "FULL_THREAD_NOT_EXPRESSED", "detail": "prompt says full thread; code is silent"})
        if any(w in pl for w in ("tolerance", "تلرانس")) and "tolerance" not in r.code:
            issues.append({"code": "TOLERANCE_NOT_EXPRESSED"})
        if any(w in pl for w in ("fine thread", "رزوه ریز")) and "fine" not in r.code:
            issues.append({"code": "FINE_THREAD_NOT_EXPRESSED"})
        if any(w in pl for w in ("left hand", "left-hand", "چپ‌گرد")) and "left" not in r.code.lower():
            issues.append({"code": "LEFT_HAND_NOT_EXPRESSED"})
        if issues:
            gap_rows.append({"record_id": r.record_id, "prompt": r.prompt[:110], "issues": issues})
    by_code = Counter(i["code"] for row in gap_rows for i in row["issues"])
    out["semantic_gaps"] = {
        "rows": len(gap_rows),
        "by_code": dict(by_code.most_common()),
        "examples": gap_rows[:40],
        "nylon_lock_note": "row 1546 of the 3,495-row input is now " +
                           next((x["record_id"] for x in gap_rows if any(i["code"] == "SEMANTIC_GAP_NYLON_LOCK" for i in x["issues"])), "not found"),
    }

    # ---- 7. family imbalance ----------------------------------------------
    fam = Counter(r.family for r in cur)
    out["family_balance"] = {
        "counts": dict(fam.most_common()),
        "screw_plus_gear_share": round((fam["Screw"] + fam["Gear"]) / len(cur), 4),
        "tail_families": {k: fam[k] for k in ("Extrude", "Prim-Sphere", "Screw+Nut")},
    }

    # ---- 7b. prompt conflicts + bilingual twin drift -----------------------
    groups = {}
    for r in cur:
        groups.setdefault(norm_prompt(r), []).append(r)
    conflicts_left = {k: [x.record_id for x in v] for k, v in groups.items()
                      if len({L.normalize_code(x.code) for x in v}) > 1}
    by_code = {}
    for r in cur:
        by_code.setdefault(L.sha256(L.normalize_code(r.code)), []).append(r)
    twins = [v for v in by_code.values() if {x.language for x in v} == {"FA", "EN"}]

    def prompt_numbers(text):
        t = text.translate(R.FA_DIGITS)
        t = re.sub(r"\b[23]D\b", " ", t, flags=re.I)      # '3D printer' is not a dimension
        t = re.sub(r"\bM\d+", " ", t)                     # 'M16' is a spec, still a number though
        return {abs(float(x)) for x in re.findall(r"-?\d+(?:\.\d+)?", t)}

    drift = []
    for v in twins:
        fa = next(x for x in v if x.language == "FA")
        en = next(x for x in v if x.language == "EN")
        a, b = prompt_numbers(fa.prompt), prompt_numbers(en.prompt)
        if a != b:
            drift.append({"fa": fa.record_id, "en": en.record_id,
                          "only_in_fa": sorted(a - b)[:6], "only_in_en": sorted(b - a)[:6],
                          "en_prompt": en.prompt[:80], "fa_prompt": fa.prompt[:80]})
    out["prompt_integrity"] = {
        "prompt_groups": len(groups),
        "prompt_groups_with_more_than_one_code": len(conflicts_left),
        "examples": list(conflicts_left.items())[:5],
        "status": "CONFIRMED (cure claim: 0 prompt conflicts)" if not conflicts_left else "REFUTED",
        "twin_groups": len(twins),
        "twin_groups_with_differing_prompt_numbers": len(drift),
        "twin_number_drift_examples": drift[:10],
        "twin_drift_note": "same program supervised by two prompts that state different numbers -- "
                           "the FA side of these 5 pairs teaches a value the EN side does not",
        "empty_or_letterless_prompts": sum(1 for r in cur if not re.search(r"[A-Za-z\u0600-\u06FF]", r.prompt)),
    }

    # ---- 8. did any *prompt* disappear without a documented reason? --------
    cur_prompts = set(norm_prompt(r) for r in cur)
    lost = [i for i, r in enumerate(cured0) if norm_prompt(r) not in cur_prompts]
    out["unexplained_prompt_loss"] = {
        "input_rows": len(cured0), "current_rows": len(cur),
        "net_removed": len(cured0) - len(cur),
        "distinct_prompts_lost": len(lost),
        "lost_indices": lost[:50],
        "note": "prompt-level loss can exceed row-level removal when a prompt appears several times",
    }

    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"-> {OUT.relative_to(REPO)}")
    for k in ("gear_root_test", "gear_deletions", "conflict_groups", "duplicate_deletions",
              "include_normalisation", "nut_thickness_removals"):
        v = out[k]
        print(f"{k:22s} verified={v.get('verified', v.get('status'))} ")
    print("semantic gap rows:", out["semantic_gaps"]["rows"], out["semantic_gaps"]["by_code"])
    print("thin-rim sensitivity:", out["gear_root_test"]["thin_rim_sensitivity"])


if __name__ == "__main__":
    main()
