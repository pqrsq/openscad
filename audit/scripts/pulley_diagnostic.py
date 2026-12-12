"""audit/pulley_with_library.json -- diagnostic: what happens if the missing pulley
library is supplied?

The 313 pulley rows are `BLOCKED_EXTERNAL` in the main audit because
`pulley-generator.scad` is not in the repository.  This script does NOT fix that and
does NOT change any verdict: it fetches nothing, it uses a copy placed by hand in
audit/workspace/pulley/ (gitignored) and measures what the corpus would do if the
library were vendored.

Provenance of the copy (checked 2026-12-12): `IanSC/openscad.pulley-generator`
(fork of `rbuckland/openscad.parametric-pulley`, original by droftarts Jan 2012,
revision by isc Aug 2021).  Its `pulley3DP(model, teethCount, beltWidth,
shaftDiameter, …)` signature matches the corpus calls exactly.  **Neither GitHub
repository declares a licence** and the Thingiverse original (thing:16627) could not
be checked from this sandbox -> the licence question is the blocker, not the code.

Usage: python audit/scripts/pulley_diagnostic.py [--limit N]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402
import render as R  # noqa: E402

REPO = L.REPO
WORK = REPO / "audit/workspace/pulley"
LIB = WORK / "pulley-generator.scad"
OUT = REPO / "audit/pulley_with_library.json"
TIMEOUT = 240


def run(uid: str, code: str) -> dict:
    code_path = WORK / "code" / f"{uid}.scad"
    stl_path = WORK / "stl" / f"{uid}.stl"
    code_path.parent.mkdir(parents=True, exist_ok=True)
    stl_path.parent.mkdir(parents=True, exist_ok=True)
    code_path.write_text(code, encoding="utf-8")
    cmd = ["node", str(REPO / "audit/scripts/oscad_render.mjs"), "--code", str(code_path), "--stl", str(stl_path),
           "--bosl2", str(REPO / "audit/workspace/BOSL2"), "--backend", "Manifold", "--pulley", str(LIB)]
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
        raw = p.stdout.strip().splitlines()
        meta = json.loads(raw[-1]) if raw else {"ok": False, "error_class": "NO_OUTPUT"}
    except subprocess.TimeoutExpired:
        meta = {"ok": False, "error_class": "TIMEOUT"}
    out = {"uid": uid, "status": "COMPILED" if meta.get("ok") else "COMPILE_ERROR",
           "error_class": meta.get("error_class"), "wall_ms": int((time.time() - t0) * 1000),
           "stl_bytes": meta.get("stl_bytes", 0),
           "stderr_tail": (meta.get("stderr") or "")[-400:]}
    if meta.get("ok") and stl_path.exists():
        g = R.geometry_proc(stl_path)
        out["geometry_verdict"] = g.get("geometry_verdict")
        out["watertight"] = g.get("watertight")
        out["volume_mm3"] = g.get("volume_mm3")
        out["bbox_extents"] = g.get("bbox_extents")
        out["n_bodies"] = g.get("n_bodies")
    return out


def cgal_sample(n: int, seed: int) -> None:
    """Re-render a sample of the non-watertight pulley meshes with the CGAL backend."""
    import random
    data = json.loads(OUT.read_text(encoding="utf-8"))
    bad = sorted(r["uid"] for r in data["results"] if r.get("geometry_verdict") != "VALID")
    sample = random.Random(seed).sample(bad, min(n, len(bad)))
    codes = R.unique_codes(("main", "helical", "newnut"))
    out = []
    for i, uid in enumerate(sample, 1):
        stl = WORK / "stl" / f"{uid}.stl"
        stl.parent.mkdir(parents=True, exist_ok=True)
        code_path = WORK / "code" / f"{uid}.scad"
        code_path.write_text(codes[uid]["code"], encoding="utf-8")
        cmd = ["node", str(REPO / "audit/scripts/oscad_render.mjs"), "--code", str(code_path), "--stl", str(stl),
               "--bosl2", str(REPO / "audit/workspace/BOSL2"), "--backend", "CGAL", "--pulley", str(LIB)]
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        rows = p.stdout.strip().splitlines()
        meta = json.loads(rows[-1]) if rows else {"ok": False}
        g = R.geometry_proc(stl) if meta.get("ok") and stl.exists() else {}
        out.append({"uid": uid, "ok": bool(meta.get("ok")), "wall_ms": int((time.time() - t0) * 1000),
                    "geometry_verdict": g.get("geometry_verdict"), "n_bodies": g.get("n_bodies"),
                    "volume_mm3": g.get("volume_mm3")})
        print(f"  cgal {i}/{len(sample)} {uid} -> {out[-1]['geometry_verdict']}", flush=True)
    data["cgal_sample"] = {
        "population_non_valid_manifold": len(bad), "sample_size": len(out), "seed": seed,
        "valid_under_cgal": sum(1 for r in out if r["geometry_verdict"] == "VALID"), "results": out,
    }
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(data["cgal_sample"], indent=2)[:600])


def main() -> None:
    if "--cgal-sample" in sys.argv:
        n = int(sys.argv[sys.argv.index("--cgal-sample") + 1])
        cgal_sample(n, 42)
        return
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 0
    if not LIB.exists():
        print(f"missing {LIB.relative_to(REPO)} -- place the library there first", file=sys.stderr)
        sys.exit(1)
    codes = R.unique_codes(("main", "helical", "newnut"))
    pulley = {u: v for u, v in codes.items() if any("pulley-generator.scad" in d for d in v["external_deps"])}
    items = list(pulley.items())
    if limit:
        items = items[:limit]
    print(f"{len(pulley)} unique pulley codes ({sum(v['n_records'] for v in pulley.values())} records); running {len(items)}")

    results = []
    with ThreadPoolExecutor(max_workers=int(os.environ.get("WORKERS", "2"))) as ex:
        futs = {ex.submit(run, u, v["code"]): u for u, v in items}
        for i, fut in enumerate(as_completed(futs), 1):
            results.append(fut.result())
            if i % 25 == 0:
                print(f"  {i}/{len(items)}", flush=True)

    from collections import Counter

    ok = [r for r in results if r["status"] == "COMPILED"]
    valid = [r for r in results if r.get("geometry_verdict") == "VALID"]
    payload = {
        "command": "python audit/scripts/pulley_diagnostic.py",
        "library": {
            "file": "audit/workspace/pulley/pulley-generator.scad (gitignored, not vendored)",
            "origin": "https://github.com/IanSC/openscad.pulley-generator (fork of rbuckland/openscad.parametric-pulley)",
            "original": "droftarts, Jan 2012, Thingiverse thing:16627",
            "license_on_github": "none declared (both forks); upstream Thingiverse licence unverified",
            "signature_match": "module pulley3DP(model, teethCount, beltWidth, shaftDiameter, toothWidthTweak, toothDepthTweak)",
            "fetched_at": "2026-12-12",
            "bytes": LIB.stat().st_size,
        },
        "unique_pulley_codes": len(pulley),
        "records_represented": sum(v["n_records"] for v in pulley.values()),
        "tested": len(results),
        "compiled": len(ok),
        "compile_rate_pct": round(100 * len(ok) / max(1, len(results)), 2),
        "geometry_valid": len(valid),
        "geometry_valid_rate_pct": round(100 * len(valid) / max(1, len(results)), 2),
        "error_classes": dict(Counter(r["error_class"] for r in results).most_common()),
        "results": results,
        "verdict_unchanged": "records keep BLOCKED_EXTERNAL in audit/records/*.jsonl; this file is evidence for decision menu (a)",
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("tested", "compiled", "compile_rate_pct", "geometry_valid",
                                              "geometry_valid_rate_pct", "error_classes")}, indent=2))


if __name__ == "__main__":
    main()
