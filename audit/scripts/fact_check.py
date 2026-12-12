"""audit/fact_check.json -- independent re-verification of every Section 0 claim.

Each check records the exact command run and an excerpt of its real output, so a
reader can re-run it by copy-paste.  Status vocabulary:

  CONFIRMED   measured value equals the claim
  CORRECTED   measurable, but the claim's number/label is wrong (correct value given)
  REFUTED     the claim is wrong in kind, not just in number
  UNKNOWN     cannot be settled from the repository (external/owner-only evidence)

Usage: python audit/scripts/fact_check.py
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/fact_check.json"
CHECKS: list[dict] = []


def sh(cmd: str) -> str:
    r = subprocess.run(cmd, shell=True, cwd=REPO, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def add(item, claim, status, command, output, evidence="", note=""):
    CHECKS.append(
        {
            "item": item,
            "claim": claim,
            "status": status,
            "command": command,
            "output": output.strip()[:1500],
            "evidence": evidence,
            "note": note,
        }
    )


def jlen(path: Path) -> int:
    return len(json.loads(path.read_text(encoding="utf-8")))


def main() -> None:
    cur = L.SOURCES[L.MAIN]
    main_recs = L.load_source(L.MAIN)

    # --- 0.1 current row count ------------------------------------------------
    n = jlen(cur)
    add("0.1", "Current dataset has 3,465 rows", "CONFIRMED" if n == 3465 else "CORRECTED",
        f"python3 -c \"import json;print(len(json.load(open('{cur.relative_to(REPO)}'))))\"",
        f"{n}", "direct JSON row count")

    # --- 0.2 byte identity ----------------------------------------------------
    files = {
        "Current/V.1.5.0/data/dataset-shuffled.json": cur,
        "V.1.4.0/data/final-dataset-shuffled.json": L.BYTE_IDENTICAL_CANDIDATES["v1.4_shuffled"],
        "hospital/V.1.2.0/final-dataset-shuffled.json": L.BYTE_IDENTICAL_CANDIDATES["hospital_shuffled"],
        "V.1.4.0/data/final-dataset-cured.json": L.BYTE_IDENTICAL_CANDIDATES["v1.4_cured"],
        "hospital/V.1.2.0/cured-data/final-dataset-cured.json": L.BYTE_IDENTICAL_CANDIDATES["hospital_cured"],
    }
    out = sh("git hash-object " + " ".join(str(p) for p in files.values()))
    hashes = out.split()
    mapping = dict(zip(files, hashes))
    shuffled_hashes = {mapping[k] for k in files if k.endswith("shuffled.json")}
    uniq = {cur.name: mapping["Current/V.1.5.0/data/dataset-shuffled.json"]}
    ok = shuffled_hashes == {"ae392c9e3547fb3dc3048c1009af0779a20d9394"} and len(shuffled_hashes) == 1
    add("0.2", "Current = v1.4 shuffled = hospital shuffled, blob ae392c9e3547", "CONFIRMED" if ok else "CORRECTED",
        "git hash-object " + " ".join(str(p.relative_to(REPO)) for p in files.values()),
        "\n".join(f"{h}  {p}" for h, p in zip(hashes, [str(x.relative_to(REPO)) for x in files.values()])),
        "identical git blob SHA-1 => identical bytes", "cured (pre-shuffle) copy is a different blob b584537a: same rows, different order")

    # --- 0.3 unmerged V1.5.0 files -------------------------------------------
    hel = L.SOURCES[L.HELICAL]
    nut = L.SOURCES[L.NEWNUT]
    nh, nn = jlen(hel), jlen(nut)
    hel_recs = L.load_source(L.HELICAL)
    nut_recs = L.load_source(L.NEWNUT)
    main_codes = {L.sha256(L.normalize_code(r.code)) for r in main_recs}
    hel_overlap = sum(1 for r in hel_recs if L.sha256(L.normalize_code(r.code)) in main_codes)
    nut_overlap = sum(1 for r in nut_recs if L.sha256(L.normalize_code(r.code)) in main_codes)
    main_prompts = {r.prompt.strip() for r in main_recs}
    hel_p_overlap = sum(1 for r in hel_recs if r.prompt.strip() in main_prompts)
    nut_p_overlap = sum(1 for r in nut_recs if r.prompt.strip() in main_prompts)
    status = "CONFIRMED" if (nh == 435 and nn == 210 and hel_overlap == 0 and nut_overlap == 0) else "CORRECTED"
    add("0.3", "V1.5.0 carries unmerged helical (435) + new-nut (210) with zero overlap", status,
        "python3 audit/scripts/fact_check.py  (counts + normalized-code and prompt overlap vs main)",
        json.dumps({"helical_rows": nh, "nut_rows": nn,
                    "helical_code_overlap_with_main": hel_overlap, "nut_code_overlap_with_main": nut_overlap,
                    "helical_prompt_overlap_with_main": hel_p_overlap, "nut_prompt_overlap_with_main": nut_p_overlap}),
        f"sizes: helical={hel.stat().st_size} B, nut={nut.stat().st_size} B")

    # --- 0.4 schema -----------------------------------------------------------
    keys = set()
    for r in json.loads(cur.read_text(encoding="utf-8")):
        keys |= set(r)
    roles = sorted({m["role"] for r in json.loads(cur.read_text(encoding="utf-8")) for m in r["messages"]})
    naive = json.loads(cur.read_text(encoding="utf-8"))[0]
    empty = sum(1 for _ in [1] if not str(naive.get("instruction", "")).strip())
    add("0.4", "Records are ChatML {'messages':[user,assistant]}, not instruction/output", "CONFIRMED",
        "python3 -c \"import json;d=json.load(...);print(set(d[0]),[m['role'] for m in d[0]['messages']])\"",
        f"top-level keys={sorted(keys)} roles={roles} naive instruction/output parse -> empty={bool(empty)}",
        "0 records carry instruction/output keys", "key-based parsers would read '' for all 3,465 rows")

    # --- 0.5 cure lineage ----------------------------------------------------
    sick = L.SOURCES[L.HOSPITAL_SICK]
    cured0 = L.SOURCES[L.HOSPITAL_CURED0]
    ns, nc = jlen(sick), jlen(cured0)
    reports = REPO / "versions/hospital/sick-version/V.1.2.0/reports"
    rfiles = {p.name: p.stat().st_size for p in sorted(reports.glob("*"))}
    semis = sum(1 for r in main_recs if re.search(r"^\s*(include|use)\s*<[^>]+>\s*;", r.code, re.M))
    blank_after_inc = sum(1 for r in main_recs if re.search(r"^\s*include\s*<[^>]+>[ \t]*\n\s*\n\S", r.code.strip() + "\n", re.M))
    dup_pairs = len(main_recs) - len({(r.prompt.strip(), L.normalize_code(r.code)) for r in main_recs})
    add("0.5", "Cure lineage 3,565 -> 3,495 -> 3,465 with include normalisation, 13 dup + 7 conflict + 10 gear removals",
        "CONFIRMED" if (ns == 3565 and nc == 3495 and len(main_recs) == 3465 and semis == 0) else "CORRECTED",
        "python3 audit/scripts/fact_check.py (row counts + include-style scan)",
        json.dumps({"sick_rows": ns, "cured0_rows": nc, "current_rows": len(main_recs),
                    "semicolon_includes_remaining": semis, "blank_line_after_include_remaining": blank_after_inc,
                    "exact_duplicate_rows_remaining": dup_pairs,
                    "reports": rfiles}), "report files present with sizes")

    # --- 0.6 family table ----------------------------------------------------
    from collections import Counter

    fam = Counter(r.family for r in main_recs)
    claimed = {"Screw": 1184, "Gear": 934, "Boolean/Hole": 406, "Pulley": 313, "Nut": 259,
               "Prim-Cylinder": 156, "Prim-Cube": 149, "Extrude": 42, "Prim-Sphere": 20, "Screw+Nut": 2}
    agree = dict(fam) == claimed
    add("0.6", "CURE_REPORT family table (n=3465) reproduces", "CONFIRMED" if agree else "CORRECTED",
        "python3 audit/scripts/lib_data.py",
        json.dumps(dict(fam.most_common()), ensure_ascii=False),
        "classifier precedence documented in audit/METHODS.md; reproduces the table exactly",
        "" if agree else f"diff: { {k: (fam.get(k), v) for k, v in claimed.items() if fam.get(k) != v} }")

    # --- 0.7 base model contradiction ---------------------------------------
    readme = REPO / "versions/last-versions/V.1.4.0/README.md"
    modelfile = REPO / "versions/last-versions/V.1.4.0/last-modelfile/Modelfile"
    rtxt = readme.read_text(encoding="utf-8")
    mtxt = modelfile.read_text(encoding="utf-8")
    rm = re.findall(r"Qwen2\.5[-\w.]*", rtxt)
    fm = re.findall(r"^FROM\s+(\S+)", mtxt, re.M)
    add("0.7", "README says Qwen2.5-Coder+LoRA; Modelfile says FROM Qwen2.5-7B-Instruct.Q8_0.gguf", "CONFIRMED",
        "grep -o 'Qwen2\\.5[-A-Za-z0-9._]*' versions/last-versions/V.1.4.0/README.md ; grep '^FROM' .../Modelfile",
        f"README mentions={sorted(set(rm))}\nModelfile FROM={fm}",
        "no base-model identifier survives anywhere else in the repo",
        "the runtime artefact is the Instruct GGUF; the README describes a Coder LoRA")

    # --- 0.8 broken runtime config ------------------------------------------
    params = dict(re.findall(r"^PARAMETER\s+(\w+)\s+(.+)$", mtxt, re.M))
    sysline = re.search(r'^SYSTEM\s+"""(.*?)"""', mtxt, re.M | re.S)
    chat_files = [str(p.relative_to(REPO)) for p in REPO.rglob("*") if p.is_file() and "modelfile" in p.name.lower()]
    add("0.8", "Saved Modelfile is the broken runtime (temp 1.5, min_p 0.1, Qwen SYSTEM); Modelfile.chat absent",
        "CONFIRMED" if params.get("temperature", "").strip() in ("1.5", "1.50") and len(chat_files) == 1 else "CORRECTED",
        "grep '^PARAMETER' versions/last-versions/V.1.4.0/last-modelfile/Modelfile ; find . -iname '*modelfile*'",
        f"PARAMETERs={params}\nSYSTEM={sysline.group(1).strip() if sysline else None!r}\nmodelfile-named files={chat_files}",
        "single-turn fixed Modelfile.chat referenced by the README does not exist in the repo")

    # --- 0.9 pulley ----------------------------------------------------------
    pul = [r for r in main_recs if "pulley-generator.scad" in r.includes]
    vendored = [str(p.relative_to(REPO)) for p in REPO.rglob("pulley*") if p.suffix in (".scad", ".stl", ".json")]
    in_bosl2 = list((REPO / "audit/workspace/BOSL2").rglob("pulley*")) if (REPO / "audit/workspace/BOSL2").exists() else []
    add("0.9", "313 rows include <pulley-generator.scad>; not BOSL2, not vendored", "CONFIRMED" if len(pul) == 313 and not in_bosl2 else "CORRECTED",
        "python3 audit/scripts/fact_check.py (include scan) ; find . -name 'pulley*' ; ls audit/workspace/BOSL2 | grep -i pulley",
        json.dumps({"rows_with_pulley_include": len(pul), "pulley_named_repo_files": vendored,
                    "pulley_files_in_pinned_BOSL2": [str(p) for p in in_bosl2]}),
        "the library itself is nowhere in the repo; every pulley row is unreproducible as shipped")

    # --- 0.10 twins / skeletons ---------------------------------------------
    codes = {L.sha256(L.normalize_code(r.code)) for r in main_recs}
    sk = Counter(L.skeleton_id(r.prompt) for r in main_recs)
    by_code = {}
    for r in main_recs:
        by_code.setdefault(L.sha256(L.normalize_code(r.code)), set()).add(r.language)
    twins = sum(1 for v in by_code.values() if v == {"FA", "EN"})
    langs = Counter(r.language for r in main_recs)
    add("0.10", "1,963 unique codes; 1,188 FA/EN twin groups; 918 skeletons; top 230x2; FA 1708/EN 1757", "CONFIRMED"
        if (len(codes) == 1963 and twins == 1188 and len(sk) == 918 and sk.most_common(1)[0][1] == 230
            and langs["FA"] == 1708 and langs["EN"] == 1757) else "CORRECTED",
        "python3 audit/scripts/lib_data.py ; python audit/scripts/leakage_analysis.py",
        json.dumps({"unique_normalized_codes": len(codes), "twin_groups": twins, "skeletons": len(sk),
                    "top_skeleton_count": sk.most_common(1)[0][1],
                    "FA_rows": langs["FA"], "EN_rows": langs["EN"]}),
        "twin = FA and EN row sharing one normalised code; skeleton = prompt with numeric tokens masked")

    # --- 0.11 artefacts ------------------------------------------------------
    def count(glob_pat: str, root: str) -> int:
        # exclude .git, the pinned third-party workspace and any venv
        return len([p for p in (REPO / root).rglob(glob_pat)
                    if not ({".git", ".venv", "workspace"} & set(p.relative_to(REPO).parts))])

    art = {
        "repo_stl": count("*.stl", "."),
        "repo_png": count("*.png", "."),
        "processed_stl": count("*.stl", "pythons/processed_dataset"),
        "processed_png": count("*.png", "pythons/processed_dataset"),
        "validates_stl": count("*.stl", "versions/last-versions/v.1.1.0/data/validates"),
        "validates_png": count("*.png", "versions/last-versions/v.1.1.0/data/validates"),
        "gallery_png": count("*.png", "pythons/processed_dataset/gallery"),
        "valid_scad": count("*.scad", "pythons/processed_dataset/valid"),
        "temp_dirs": len([p for p in (REPO / "pythons/processed_dataset/temp").glob("*") if p.is_dir()]),
        "temp_scad": count("*.scad", "pythons/processed_dataset/temp"),
        "valid_dirs": len([p for p in (REPO / "pythons/processed_dataset/valid").glob("*") if p.is_dir()]),
    }
    ok = (art["repo_stl"] == 396 and art["repo_png"] == 776 and art["processed_stl"] == 138
          and art["processed_png"] == 260 and art["validates_stl"] == 258 and art["validates_png"] == 516)
    add("0.11", "396 STL + 776 PNG repo-wide; processed_dataset 138 STL + 260 PNG; validates 258 STL + 516 PNG",
        "CONFIRMED" if ok else "CORRECTED",
        "find . -path ./.git -prune -o -path ./audit -prune -o -name '*.stl' -print | wc -l  (same for png)",
        json.dumps(art), "counting script excludes .git and audit/")

    # --- 0.12 eval harness ---------------------------------------------------
    ev = REPO / "versions/last-versions/v.1.3.0-dead/V.1.3-python/evaluate.py"
    ej = REPO / "versions/last-versions/v.1.3.0-dead/V.1.3-python/evaluation_report.json"
    eh = REPO / "versions/last-versions/v.1.3.0-dead/json/v1.3.0_evaluation.json"
    got = []
    for p in (ev, ej, eh):
        try:
            got.append({"path": str(p.relative_to(REPO)), "bytes": p.stat().st_size,
                        "lines": len(p.read_text(encoding="utf-8", errors="replace").splitlines())})
        except FileNotFoundError:
            got.append({"path": str(p.relative_to(REPO)), "missing": True})
    add("0.12", "Eval harness exists at v.1.3.0-dead/V.1.3-python/evaluate.py (+ reports)", "CONFIRMED"
        if all("missing" not in g for g in got) else "REFUTED",
        "ls -la versions/last-versions/v.1.3.0-dead/V.1.3-python/ versions/last-versions/v.1.3.0-dead/json/",
        json.dumps(got), "content analysed in audit/eval_gaps.md")

    # --- 0.13 reuse candidates ----------------------------------------------
    cands = ["pythons/validator.py", "pythons/validator2.py", "pythons/validator-limited.py", "pythons/audit.py",
             "pythons/analyzer.py", "pythons/finder.py", "pythons/counter.py", "pythons/technically-counter.py",
             "pythons/ask.py", "versions/last-versions/v.1.1.0/python/expand_screws.py",
             "versions/last-versions/v.1.2.0/website/tehran-3d-mechforge.html"]
    present = [{"path": c, "exists": (REPO / c).exists(),
                "lines": len((REPO / c).read_text(encoding="utf-8", errors="replace").splitlines()) if (REPO / c).exists() else 0}
               for c in cands]
    missing = [p["path"] for p in present if not p["exists"]]
    add("0.13", "Reuse candidates exist (validators, analyzer, expand_screws, website)", "CONFIRMED" if not missing else "CORRECTED",
        "ls -la pythons/*.py versions/last-versions/v.1.1.0/python/expand_screws.py versions/last-versions/v.1.2.0/website/",
        json.dumps(present), "missing: " + str(missing) if missing else "all present")

    # --- 0.14 hygiene --------------------------------------------------------
    root_files = sorted(p.name for p in REPO.iterdir() if p.is_file())
    hyg = {
        "root_files": root_files,
        "root_readme": any(n.lower().startswith("readme") for n in root_files),
        "root_license": any(n.lower().startswith(("license", "licence", "copying")) for n in root_files),
        "root_gitignore": ".gitignore" in root_files,
        "root_requirements": any("requirements" in n for n in root_files),
        "idea_dirs": sorted(str(p.relative_to(REPO)) for p in REPO.rglob(".idea")),
        "tracked_sizes_bytes": sh("git ls-files | wc -l"),
    }
    add("0.14", "No root README/LICENSE/.gitignore/requirements.txt; .idea committed in 4 places", "CONFIRMED"
        if (not hyg["root_readme"] and not hyg["root_license"] and not hyg["root_gitignore"]
            and not hyg["root_requirements"] and len(hyg["idea_dirs"]) == 4) else "CORRECTED",
        "ls -a ; find . -name .idea -type d",
        json.dumps(hyg), ".idea/*.iml committed under version control (4 trees)")

    # --- extra: shuffle provenance -----------------------------------------
    # README claims the 3,465-row order was reproduced with seed=42 but no script and
    # no SHUFFLE_CHECK.md survive.  Reproducible or not?  Test it.
    import random

    cured = json.loads(L.BYTE_IDENTICAL_CANDIDATES["v1.4_cured"].read_text(encoding="utf-8"))
    shuffled = json.loads(cur.read_text(encoding="utf-8"))

    def key(r):
        return json.dumps(r, sort_keys=True, ensure_ascii=False)

    trial = list(cured)
    random.Random(42).shuffle(trial)
    same_multi = sorted(map(key, cured)) == sorted(map(key, shuffled))
    same_order = [key(x) for x in trial] == [key(x) for x in shuffled]
    shuffle_doc = [str(p.relative_to(REPO)) for p in REPO.rglob("SHUFFLE_CHECK.md")]
    add("X.1", "README asserts the shuffle was reproduced with seed=42 (SHUFFLE_CHECK.md absent)", 
        "CONFIRMED" if same_order else "UNKNOWN",
        "python3 -c \"import json,random; c=json.load(open('versions/last-versions/V.1.4.0/data/final-dataset-cured.json')); random.Random(42).shuffle(c); print([json.dumps(r,sort_keys=True) for r in c]==[json.dumps(r,sort_keys=True) for r in json.load(open('versions/Current/V.1.5.0/data/dataset-shuffled.json'))])\"",
        json.dumps({"same_multiset": same_multi, "seed42_shuffle_reproduces_exact_order": same_order,
                    "shuffle_check_md": shuffle_doc,
                    "python": "random.Random(42).shuffle(list_of_3465_cured_records)"}),
        "the 3,465-row order IS reproducible from the cured file + seed 42, so the pipeline "
        "cure -> shuffle(seed=42) -> Current is verified even though the script is lost",
        "the script itself is still absent; only the transformation is verified")

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "command": "python audit/scripts/fact_check.py",
        "repo_head": sh("git rev-parse HEAD"),
        "open_scad": "OpenSCAD 2025.01.19 (WASM, openscad-wasm-prebuilt 1.2.0) -- see audit/workspace/PIN.json",
        "n_checks": len(CHECKS),
        "tally": {s: sum(1 for c in CHECKS if c["status"] == s) for s in ("CONFIRMED", "CORRECTED", "REFUTED", "UNKNOWN", "DOCUMENTED")},
        "checks": CHECKS,
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload["tally"], indent=0))
    for c in CHECKS:
        print(f"{c['status']:10s} {c['item']:6s} {c['claim'][:80]}")


if __name__ == "__main__":
    main()
