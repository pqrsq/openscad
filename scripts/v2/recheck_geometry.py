"""Re-measure the 78 "non-watertight" programs with the kernel + mesh criterion.

WHY (owner smoke test, 2026-12-12)

    The audit declared 78 programs non-watertight under the Manifold backend and re-rendered all
    78 with CGAL; 74 came back VALID, and the 176 records behind them were published with
    `backend: "cgal"` *in a frozen dataset*.  The owner's native smoke test then showed that
    trimesh's `is_watertight` false-fails a valid solid: main:0009 is `manifold / NoError` with
    **open_edges = 0** and 24 non-manifold edges, because coincident vertices are welded on
    export.  A closed mesh with edges shared by >2 faces is not a hole.

    So the question this script answers is narrow and answerable: of those 78, how many are
    closed (open_edges == 0) under a re-render -- i.e. how many were reclassified into CGAL by
    an export artefact rather than a defect?  It records both verdicts per program, the old
    verdict, and the CGAL re-test verdict, so the number can be checked rather than believed.

Nothing here writes to `data/`.  Output goes to `reports/watertight_recheck.json` (a report, not
a dataset artefact); changing the published `backend` field is a v2.0.1 decision and is *not*
made by this script.

Usage:
    python scripts/v2/recheck_geometry.py [--workers 2] [--limit N] [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "v2"))
sys.path.insert(0, str(REPO / "audit" / "scripts"))

WORK = REPO / "build" / "recheck" / "render"
OUT = REPO / "reports" / "watertight_recheck.json"


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true", help="re-render even if an STL is on disk")
    args = ap.parse_args()

    import mesh_verdict as MV
    os.environ.setdefault("RENDER_WORK", str(WORK))
    os.environ.setdefault("BOSL2_DIR", str(REPO / "third_party" / "BOSL2"))
    import render as R

    (WORK / "code").mkdir(parents=True, exist_ok=True)
    (WORK / "stl").mkdir(parents=True, exist_ok=True)

    geo = {r["uid"]: r for r in load_jsonl(REPO / "audit" / "geometry_results.jsonl")}
    comp = {r["uid"]: r for r in load_jsonl(REPO / "audit" / "compile_results.jsonl")}
    cgal = {r["uid"]: r for r in load_jsonl(REPO / "data/v2.0.0/cache/cgal_retest.jsonl")}
    targets = sorted(u for u, r in geo.items() if r.get("geometry_verdict") != "VALID")
    if args.limit:
        targets = targets[: args.limit]
    codes = R.unique_codes(("main", "helical", "newnut"))
    print(f"{len(targets)} programs to re-measure (Manifold backend, WASM 2025.01.19)")

    def work(uid: str) -> dict:
        code = codes[uid]["code"]
        stl = WORK / "stl" / f"{uid}.stl"
        stderr = ""
        if args.force or not stl.exists():
            meta = R.run_one(uid, code, "Manifold")
            stderr = meta.get("stderr") or ""
            if not meta.get("ok"):
                # keep going: a failed re-render is itself a finding, not an exception
                return {"uid": uid, "rerender": "FAILED", "error_class": meta.get("error_class"),
                        "kernel": MV.parse_kernel(stderr), "mesh": {}, "classified":
                        {"geometry_verdict": "RERENDER_FAILED", "reason": meta.get("error_class")}}
        mesh = MV.measure_stl(stl)
        kernel = MV.parse_kernel(comp.get(uid, {}).get("stderr_tail") or stderr)
        cls = MV.classify(kernel, mesh)
        return {"uid": uid, "record_ids": codes[uid]["records"], "families": sorted(codes[uid]["families"]),
                "rerender": "ok", "kernel": kernel, "mesh": mesh, "classified": cls,
                "published_verdict": geo[uid].get("geometry_verdict"),
                "published_backend": comp.get(uid, {}).get("backend"),
                "cgal_retest": cgal.get(uid, {}).get("geometry_verdict")}

    rows: list[dict] = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(work, u): u for u in targets}
        for i, fut in enumerate(as_completed(futs), 1):
            rows.append(fut.result())
            if i % 10 == 0:
                print(f"  {i}/{len(targets)} ({int(time.time() - t0)}s)", flush=True)
    rows.sort(key=lambda r: r["uid"])

    from collections import Counter
    summary = {
        "programs": len(rows),
        "published_verdict": dict(Counter(r["published_verdict"] for r in rows)),
        "cgal_retest": dict(Counter(r.get("cgal_retest") for r in rows)),
        "kernel": dict(Counter(r["kernel"].get("kernel") for r in rows)),
        "kernel_verdict": dict(Counter(r["kernel"].get("raw_verdict") for r in rows)),
        "geometry_verdict": dict(Counter(r["classified"].get("geometry_verdict") for r in rows)),
        "mesh_verdict": dict(Counter((r.get("mesh") or {}).get("geometry_verdict")
                                     or r["classified"].get("mesh_verdict") for r in rows)),
        "welded_seam": sum(1 for r in rows if r["classified"].get("mesh_verdict") == "WELDED_SEAM"),
        "open_edges_gt0": sum(1 for r in rows if (r.get("mesh") or {}).get("open_edges", 0) > 0),
    }
    report = {
        "generated_by": "scripts/v2/recheck_geometry.py",
        "why": "trimesh is_watertight false-fails valid solids whose coincident vertices are welded "
               "on export (owner smoke test 2026-12-12, main:0009: kernel manifold/NoError, "
               "open_edges 0, nonmanifold_edges 24); re-measure the 78 programs that were moved to "
               "the CGAL backend on that basis",
        "toolchain": {"openscad": "2025.01.19 (WASM, openscad-wasm-prebuilt 1.2.0)",
                      "bosl2": "8158a70535ac09fd6d84235a168610f941e10217 (2.0.791)",
                      "backend": "Manifold", "trimesh": "4.5.3"},
        "summary": summary,
        "programs": rows,
        "note": "reports only; data/v2.0.0 is frozen and its backend fields are unchanged. Changing "
                "them is a v2.0.1 decision and needs the owner.",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=1))
    print(f"report -> {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
