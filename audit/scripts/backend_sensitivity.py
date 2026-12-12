"""audit/backend_sensitivity.json -- is a NOT_WATERTIGHT verdict a model defect or a
backend artefact?

OpenSCAD 2025.01 ships two geometry backends.  The main sweep uses `Manifold` (the
default, and the one the project would use in production); CGAL is the legacy one.
BOSL2's thread geometry is known to be hostile to Manifold's mesh fuser, so a
`NOT_WATERTIGHT` verdict must not be reported as "the model is broken" until the
same STL is re-rendered with CGAL.

This script samples the non-watertight uids (seeded, documented), re-renders them
with CGAL, and reports the conversion rate.  It does not change the primary
verdicts; it quantifies how much of them is backend-dependent.

Usage: python audit/scripts/backend_sensitivity.py [--sample 25] [--seed 42]
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402
import render as R  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/backend_sensitivity.json"
WORK = REPO / "audit/workspace/render"


def run_cgal(uid: str, code: str, timeout: int = 400) -> dict:
    code_path = WORK / "code" / f"{uid}.scad"
    stl_path = WORK / "stl" / f"{uid}.stl"
    code_path.parent.mkdir(parents=True, exist_ok=True)
    stl_path.parent.mkdir(parents=True, exist_ok=True)
    code_path.write_text(code, encoding="utf-8")
    cmd = ["node", str(REPO / "audit/scripts/oscad_render.mjs"), "--code", str(code_path), "--stl", str(stl_path),
           "--bosl2", str(REPO / "audit/workspace/BOSL2"), "--backend", "CGAL"]
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        rows = p.stdout.strip().splitlines()
        meta = json.loads(rows[-1]) if rows else {"ok": False, "error_class": "NO_OUTPUT"}
    except subprocess.TimeoutExpired:
        meta = {"ok": False, "error_class": "TIMEOUT"}
    out = {"uid": uid, "ok": bool(meta.get("ok")), "error_class": meta.get("error_class"),
           "wall_ms": int((time.time() - t0) * 1000)}
    if meta.get("ok") and stl_path.exists():
        g = R.geometry(stl_path)
        out.update({"geometry_verdict": g.get("geometry_verdict"), "watertight": g.get("watertight"),
                    "n_bodies": g.get("n_bodies"), "volume_mm3": g.get("volume_mm3")})
    return out


def main() -> None:
    n = int(sys.argv[sys.argv.index("--sample") + 1]) if "--sample" in sys.argv else 25
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 42
    geom = [json.loads(line) for line in open(REPO / "audit/geometry_results.jsonl", encoding="utf-8")]
    comp = {json.loads(line)["uid"]: json.loads(line)
            for line in open(REPO / "audit/compile_results.jsonl", encoding="utf-8")}
    bad = sorted(r["uid"] for r in geom if r.get("geometry_verdict") == "NOT_WATERTIGHT")
    rng = random.Random(seed)
    sample = rng.sample(bad, min(n, len(bad)))
    codes = R.unique_codes(("main", "helical", "newnut"))

    results = []
    for i, uid in enumerate(sample, 1):
        if uid not in codes:
            continue
        results.append(run_cgal(uid, codes[uid]["code"]))
        print(f"  {i}/{len(sample)} {uid} -> {results[-1].get('geometry_verdict')}", flush=True)

    converted = sum(1 for r in results if r.get("geometry_verdict") == "VALID")
    payload = {
        "command": f"python audit/scripts/backend_sensitivity.py --sample {n} --seed {seed}",
        "question": "of the uids graded NOT_WATERTIGHT under the Manifold backend, how many are watertight under CGAL?",
        "population_not_watertight": len(bad),
        "sample_size": len(results),
        "seed": seed,
        "converted_to_valid_under_CGAL": converted,
        "conversion_rate": round(converted / max(1, len(results)), 4),
        "families_sampled": dict(Counter(comp.get(r["uid"], {}).get("families", ["?"])[0] for r in results)),
        "medians": {
            "cgal_wall_ms": sorted(r["wall_ms"] for r in results)[len(results) // 2] if results else None,
        },
        "results": results,
        "interpretation": (
            "A high conversion rate means the primary NOT_WATERTIGHT verdicts are dominated by a "
            "Manifold-backend limitation on BOSL2 thread geometry, not by invalid models.  Any "
            "printability claim must therefore name the backend it was measured on."
        ),
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("population_not_watertight", "sample_size",
                                              "converted_to_valid_under_CGAL", "conversion_rate",
                                              "families_sampled")}, indent=2))


if __name__ == "__main__":
    main()
