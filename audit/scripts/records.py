"""audit/records/<source>.jsonl -- one row per record: every column the charter asks for.

Stage 1 (always): static checks -- schema, includes, BOSL2 API vs pinned source,
prompt<->code parameter mapping, family-specific geometry invariants.
Stage 2 (when audit/compile_results.jsonl and audit/geometry_results.jsonl exist):
join the compile/geometry verdicts and finalise `verdict`.

Column contract (stable, one JSON object per line):
  record_id, source_file, index, language, family, prompt_sha256, prompt_skeleton,
  skeleton_id, twin_group_id, normalized_code_sha256, code_uid, includes,
  external_deps, user_defined_modules, schema_ok, param_mapping_issues,
  bosl2_api_issues, invariant_issues, issue_codes, warnings, verdict, dup_of,
  compile_status, compile_error_class, geometry

Usage: python audit/scripts/records.py [--stage static|final]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_bosl2 as B  # noqa: E402
import lib_data as L  # noqa: E402

REPO = L.REPO
OUTDIR = REPO / "audit/records"

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

# named args that BOSL2 forwards through structs and that are legitimately
# accepted by many signatures; used only to avoid false "unknown argument" hits.
COMMON_ARGS = {"anchor", "spin", "orient", "atype", "rounding", "chamfer", "chamfer1", "chamfer2",
               "edges", "except", "trim1", "trim2", "color", "width", "height", "length", "size"}

_CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\s*\(")
_USER_MODULE = re.compile(r"^\s*module\s+([A-Za-z_]\w*)", re.M)


def parse_call_args(code: str, name: str) -> list[tuple[int, dict, list]]:
    """Return [(offset, {named:expr}, [positional exprs])] for calls of `name`."""
    out = []
    for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\s*\(", L.strip_comments(code)):
        i = m.end() - 1
        depth = 0
        for j in range(i, len(code)):
            ch = code[j]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
        body = code[i + 1:j]
        named, pos = {}, []
        # split top-level commas
        parts, d, cur = [], 0, []
        for ch in body:
            if ch in "([{":
                d += 1
            elif ch in ")]}":
                d -= 1
            if ch == "," and d == 0:
                parts.append("".join(cur))
                cur = []
            else:
                cur.append(ch)
        if cur:
            parts.append("".join(cur))
        for p in parts:
            p = p.strip()
            if not p:
                continue
            mm = re.match(r"^([A-Za-z_]\w*)\s*=(?!=)\s*(.+)$", p, re.S)
            if mm:
                named[mm.group(1)] = mm.group(2).strip()
            else:
                pos.append(p)
        out.append((m.start(), named, pos))
    return out


def nums(text: str) -> list[float]:
    """Every numeric token.  No left-context restriction: "250x120" and "M8" must both
    yield their numbers (a lookbehind silently dropped the second of an AxB pair)."""
    t = text.translate(FA_DIGITS)
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", t)]


# values that are resolution settings, not dimensions
_RES_KEYS = re.compile(r"\$(?:fn|fa|fs)\s*=\s*[-\d.]+|\bslices\s*=\s*\d+")


def close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def named_num(d: dict, *keys) -> float | None:
    for k in keys:
        if k in d:
            try:
                return float(d[k].strip())
            except ValueError:
                return None
    return None


def check_bosl2_api(code: str, includes: list[str], user_mods: set[str]) -> list[dict]:
    issues = []
    reach = B.reachable_files(includes)
    mod_names = B.module_names()
    all_names = set(B.index()["signatures"])
    for m in _CALL.finditer(L.strip_comments(code)):
        name = m.group(1)
        if name in B.BUILTIN_MODULES or name in B.BUILTIN_FUNCTIONS or name in user_mods:
            continue
        sigs = B.index()["signatures"].get(name)
        if not sigs:
            continue  # unknown name handled separately (UNKNOWN_MODULE)
        calls = parse_call_args(code, name)
        call = next((c for c in calls if c[0] == m.start()), None)
        if call is None:
            continue
        _, named, pos = call
        allowed = set()
        min_params = 99
        for s in sigs:
            allowed |= {p for p in s.params if p and not p.startswith("//")}
            min_params = min(min_params, len(s.params))
        defined_in = B.defining_files(name)
        if defined_in and not (set(defined_in) & reach):
            issues.append({"code": "MISSING_INCLUDE", "symbol": name, "needs": defined_in[0]})
        unknown = sorted(k for k in named if k not in allowed and k not in COMMON_ARGS)
        if unknown:
            issues.append({"code": "UNKNOWN_BOSL2_ARG", "symbol": name, "args": unknown,
                           "signature_file": defined_in[0] if defined_in else None})
        if pos and len(pos) > len(allowed) and len(pos) > 3:
            issues.append({"code": "TOO_MANY_POSITIONAL", "symbol": name, "n": len(pos)})
    return issues


def check_unknown_modules(code: str, includes: list[str], user_mods: set[str], external: list[str]) -> list[dict]:
    issues = []
    known = B.BUILTIN_MODULES | B.BUILTIN_FUNCTIONS | set(B.index()["signatures"]) | user_mods
    ext_names = {"pulley3DP", "pulleyTeeth", "pulley2D", "pulley", "belt", "gt2", "pulley_3dp"}
    seen = set()
    for m in _CALL.finditer(L.strip_comments(code)):
        name = m.group(1)
        if name in known or name in seen:
            continue
        seen.add(name)
        if name in ext_names and external:
            continue  # covered by BLOCKED_EXTERNAL
        # language keywords that look like calls
        if name in {"if", "for", "while", "each", "let", "function", "module", "echo", "assert", "undef"}:
            continue
        issues.append({"code": "UNKNOWN_MODULE", "symbol": name})
    return issues


def check_numeric_mapping(rec, code_nums: list[float]) -> list[dict]:
    """Compare dimension-like numbers in code against numbers in the prompt."""
    issues = []
    pn = nums(rec.prompt)
    if not pn:
        return issues
    # radius/diameter is the one transformation that is always legitimate in this corpus:
    # cylinder(d=40) and cylinder(r=20) are the same part, so a factor of two matches.
    def matches(a, b):
        return close(a, b) or close(2 * a, b) or close(a, 2 * b)

    missing_in_prompt = sorted({n for n in code_nums if not any(matches(n, p) for p in pn)})
    missing_in_code = sorted({p for p in pn if not any(matches(p, n) for n in code_nums)})
    if missing_in_prompt:
        issues.append({"code": "CODE_DIM_NOT_IN_PROMPT", "values": missing_in_prompt[:12]})
    if missing_in_code:
        issues.append({"code": "PROMPT_DIM_NOT_IN_CODE", "values": missing_in_code[:12]})
    return issues


GEAR_WORDS = {"teeth", "dandane", "دندانه", "module", "mod", "مدول", "ماژول", "thickness", "ضخامت",
              "shaft", "شفت", "helical", "مارپیچ", "pressure", "فشار", "angle", "زاویه"}
SCREW_HEADS = {"flat", "socket", "hex", "button", "pan", "cheese", "countersunk", "cap", "oval", "fillister",
               "سرصاف", "آلن", "شش‌گوش", "شش گوش", "دکمه‌ای", "پن", "چرخ"}
DRIVES = {"hex", "slot", "phillips", "torx", "pozidriv", "robertson", "آلن", "ستاره‌ای", "شیار"}


def gear_invariants(code: str) -> list[dict]:
    issues = []
    for _, named, pos in parse_call_args(code, "spur_gear"):
        mod = named_num(named, "mod")
        teeth = named_num(named, "teeth")
        shaft = named_num(named, "shaft_diam", "shaft")
        if mod is None or teeth is None:
            continue
        root = mod * (teeth - 2.5)
        if shaft is not None:
            if shaft >= root:
                issues.append({"code": "GEAR_SHAFT_GE_ROOT", "mod": mod, "teeth": teeth,
                               "shaft": shaft, "root": round(root, 4)})
            elif shaft >= root - mod:
                issues.append({"code": "GEAR_THIN_RIM", "mod": mod, "teeth": teeth,
                               "shaft": shaft, "root": round(root, 4)})
        if teeth < 8:
            issues.append({"code": "GEAR_LOW_TOOTH_COUNT", "teeth": teeth})
    return issues


def nut_checks(rec, code: str) -> list[dict]:
    issues = []
    prompt = rec.prompt.translate(FA_DIGITS).lower()
    # A thickness value is "supported" only when the prompt actually says it --
    # either the same number, or the English/Persian word for that class.
    THICK_SYNONYMS = {
        "thin": ("thin", "نازک", "باریک", "ضخامت کم", "کم‌ضخامت"),
        "thick": ("thick", "ضخیم", "کلفت", "ضخامت بالا", "بالا"),
        "normal": ("normal", "معمولی", "استاندارد", "نرمال", "عادی", "standard"),
        "undersized": ("undersized", "زیراندازه", "undersize", "کمتر از استاندارد", "آندرسایز",
                       "اندر سایز", "اندرز سایز"),
        "din": ("din", "دین"),
    }
    SQUARE_WORDS = ("square", "چهارگوش", "مربعی", "مربع")
    HEX_WORDS = ("hex", "شش‌گوش", "شش گوش", "ششگوش")
    for _, named, pos in parse_call_args(code, "nut"):
        if "thickness" in named:
            val = named["thickness"].strip().strip('"').lower()
            if re.match(r"^-?\d+(\.\d+)?$", val):
                supported = any(close(float(val), p) for p in nums(rec.prompt))
            else:
                supported = any(w in prompt for w in THICK_SYNONYMS.get(val, (val,)))
            if not supported:
                issues.append({"code": "NUT_THICKNESS_UNSUPPORTED", "value": named["thickness"]})
        shape = named.get("shape", "").strip().strip('"').lower()
        if shape == "square" and not any(w in prompt for w in SQUARE_WORDS):
            issues.append({"code": "NUT_SHAPE_NOT_STATED", "value": "square"})
        if shape in ("hex", "") and any(w in prompt for w in SQUARE_WORDS):
            issues.append({"code": "NUT_SHAPE_MISMATCH", "prompt_says": "square", "code_says": shape or "default(hex)"})
        if any(w in prompt for w in ("nylon", "نایلون", "lock", "قفل", "self-locking", "nyloc")):
            issues.append({"code": "SEMANTIC_GAP_NYLON_LOCK", "detail": "prompt asks for nylon-insert lock nut; "
                                                                       "nut() has no nylon-insert parameter"})
    return issues


def label_checks(rec) -> list[dict]:
    """Prompt mentions a screw head/drive the code does not realise."""
    issues = []
    prompt = rec.prompt.translate(FA_DIGITS).lower()
    if rec.family not in ("Screw", "Screw+Nut"):
        return issues
    calls = parse_call_args(rec.code, "screw")
    if not calls:
        return issues
    named = calls[0][1]
    head_words = [w for w in ("flat", "socket", "button", "pan", "cheese", "countersunk", "cap", "hex") if w in prompt]
    if head_words and "head" not in named:
        issues.append({"code": "HEAD_MENTIONED_NOT_SET", "words": head_words})
    return issues


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=("static", "final"), default="final")
    args = ap.parse_args()

    sources = L.AUDITED_SOURCES
    recs = L.load_all(sources)
    if args.stage == "static":
        recs = [r for r in recs if True]  # same corpus; final only adds joins

    # group-level ids
    by_code: dict[str, list] = defaultdict(list)
    for r in recs:
        by_code[L.sha256(L.normalize_code(r.code))].append(r)
    twin_group: dict[str, str] = {}
    for h, group in by_code.items():
        langs = {r.language for r in group}
        if langs == {"FA", "EN"}:
            gid = "tw_" + h[:12]
            for r in group:
                twin_group[r.record_id] = gid

    compile_map, geom_map = {}, {}
    cpath = REPO / "audit/compile_results.jsonl"
    gpath = REPO / "audit/geometry_results.jsonl"
    if args.stage == "final":
        if cpath.exists():
            for row in L.load_jsonl(cpath):
                compile_map[row["uid"]] = row
        if gpath.exists():
            for row in L.load_jsonl(gpath):
                geom_map[row["uid"]] = row

    rows_by_source = defaultdict(list)
    for rec in recs:
        norm = L.normalize_code(rec.code)
        code_sha = L.sha256(norm)
        uid = code_sha[:16]
        user_mods = set(_USER_MODULE.findall(rec.code))
        issues, warnings = [], []
        param_issues, api_issues, inv_issues = [], [], []

        api_issues = check_bosl2_api(rec.code, rec.includes, user_mods)
        api_issues += check_unknown_modules(rec.code, rec.includes, user_mods, rec.external_deps)

        # strip include lines first: "<BOSL2/std.scad>" contains a '2' that is not a dimension
        code_body = re.sub(r"^\s*(include|use)\s*<[^>]*>", " ", L.strip_comments(rec.code), flags=re.M)
        code_body = _RES_KEYS.sub(" ", code_body)
        code_nums = nums(code_body)
        if rec.family in ("Screw", "Nut", "Screw+Nut", "Gear") or rec.family.startswith("Prim") or rec.family in ("Extrude",):
            param_issues = check_numeric_mapping(rec, code_nums)
        inv_issues = gear_invariants(rec.code) if rec.family == "Gear" else []
        if rec.family in ("Nut", "Screw+Nut"):
            inv_issues += nut_checks(rec, rec.code)
        inv_issues += label_checks(rec)

        for i in api_issues + param_issues + inv_issues:
            (issues if i["code"] in ("MISSING_INCLUDE", "GEAR_SHAFT_GE_ROOT", "UNKNOWN_MODULE") else warnings).append(i["code"])

        verdict = "OK"
        if not rec.schema_ok:
            verdict = "BROKEN_SCHEMA"
        elif rec.external_deps:
            verdict = "BLOCKED_EXTERNAL"
        elif "GEAR_SHAFT_GE_ROOT" in issues:
            verdict = "BROKEN_INVARIANT"
        elif "MISSING_INCLUDE" in issues or "UNKNOWN_MODULE" in issues:
            verdict = "BROKEN_STATIC"
        elif warnings:
            verdict = "OK_WITH_WARNINGS"

        compile_row = compile_map.get(uid) if args.stage == "final" else None
        geom_row = geom_map.get(uid) if args.stage == "final" else None
        compile_status = compile_row["status"] if compile_row else ("PENDING" if args.stage == "final" else "NOT_RUN")
        # normalise rows written before the WASM_CRASH distinction existed
        if compile_row and compile_row.get("error_class") == "WASM_CRASH":
            compile_status = "TOOLING_CRASH"
        if compile_status == "TOOLING_CRASH":
            # the evaluator crashed on this program; the model is neither accepted nor rejected
            if verdict in ("OK", "OK_WITH_WARNINGS"):
                verdict = "UNTESTABLE_TOOLING"
        if compile_row:
            if compile_row["status"] == "COMPILE_ERROR" and verdict not in ("BLOCKED_EXTERNAL",):
                verdict = "BROKEN_COMPILE"
            elif compile_row["status"] == "TIMEOUT" and verdict in ("OK", "OK_WITH_WARNINGS"):
                verdict = "UNTESTABLE_TOOLING"
            elif compile_row["status"] == "COMPILED" and geom_row and geom_row.get("geometry_verdict") not in (None, "VALID"):
                if verdict in ("OK", "OK_WITH_WARNINGS"):
                    verdict = "GEOMETRY_SUSPECT"
            elif compile_row["status"] == "COMPILED" and verdict in ("OK", "OK_WITH_WARNINGS"):
                verdict = "OK" if verdict == "OK" else "OK_WITH_WARNINGS"
        if compile_status in ("BLOCKED_EXTERNAL",):
            verdict = "BLOCKED_EXTERNAL"

        dup = len(by_code[code_sha]) - 1
        rows_by_source[rec.source].append({
            "record_id": rec.record_id,
            "source_file": str(L.SOURCES[rec.source].relative_to(REPO)),
            "index": rec.index,
            "language": rec.language,
            "family": rec.family,
            "prompt_sha256": L.sha256(rec.prompt),
            "prompt_skeleton": L.prompt_skeleton(rec.prompt),
            "skeleton_id": L.skeleton_id(rec.prompt),
            "twin_group_id": twin_group.get(rec.record_id),
            "normalized_code_sha256": code_sha,
            "code_uid": uid,
            "includes": rec.includes,
            "external_deps": rec.external_deps,
            "user_defined_modules": sorted(user_mods),
            "schema_ok": rec.schema_ok,
            "schema_problem": rec.schema_problem,
            "param_mapping_issues": param_issues,
            "bosl2_api_issues": api_issues,
            "invariant_issues": inv_issues,
            "issue_codes": sorted(set(issues + warnings)),
            "warning_codes": sorted(set(warnings)),
            "duplicate_code_count": dup,
            "dup_of": None,
            "compile_status": compile_status,
            "compile_error_class": compile_row.get("error_class") if compile_row else None,
            "geometry": geom_row,
            "verdict": verdict,
        })

    OUTDIR.mkdir(parents=True, exist_ok=True)
    summary = {}
    for src, rows in rows_by_source.items():
        # mark duplicates deterministically (later index is the duplicate)
        first: dict[str, str] = {}
        for row in rows:
            h = row["normalized_code_sha256"]
            if h in first:
                row["dup_of"] = first[h]
            else:
                first[h] = row["record_id"]
        L.dump_jsonl(OUTDIR / f"{src}.jsonl", rows)
        summary[src] = {
            "rows": len(rows),
            "verdicts": dict(Counter(r["verdict"] for r in rows).most_common()),
            "issue_codes": dict(Counter(c for r in rows for c in r["issue_codes"]).most_common()),
            "with_compile_join": sum(1 for r in rows if r["compile_status"] not in ("NOT_RUN", "PENDING")),
        }
        print(f"{src}: {len(rows)} rows -> {OUTDIR / (src + '.jsonl')}")

    (REPO / "audit/records_summary.json").write_text(
        json.dumps({"stage": args.stage, "sources": summary}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False)[:3000])


if __name__ == "__main__":
    main()
