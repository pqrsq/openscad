"""Re-render every non-watertight program with the CGAL backend (Task 2 triage).

Manifold produced 78 non-watertight meshes out of 2,295 (audit §3).  A 25-program sample
suggested 92 % of them are backend artefacts, not defects.  This script settles it for the
whole population, because the triage categories (ENVIRONMENT_LIMITATION vs DEFECT_*) decide
whether a row is included with backend=CGAL or quarantined.

Output: data/v<VER>/cache/cgal_retest.jsonl  (verdicts only -- no STL blobs, no timings)
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "audit/scripts"))
import lib_data as L          # noqa: E402
import render as R            # noqa: E402
import v2_lib as V            # noqa: E402

OUT = V.CACHE / "cgal_retest.jsonl"


def main() -> None:
    V.guard_frozen()          # a published version's cache is already complete; warming it is a change
    if V.SCRATCH and not OUT.exists():
        # a reproduction build reuses the published verdicts instead of re-rendering 78 programs
        src = V.cache_file("cgal_retest.jsonl")
        if src.exists():
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_bytes(src.read_bytes())
            print(f"cache seeded from {src.relative_to(REPO)}")
    workers = int(sys.argv[sys.argv.index("--workers") + 1]) if "--workers" in sys.argv else 2
    geom = [json.loads(line) for line in open(REPO / "audit/geometry_results.jsonl", encoding="utf-8")]
    bad = sorted(r["uid"] for r in geom if r.get("geometry_verdict") != "VALID")
    codes = R.unique_codes(("main", "helical", "newnut"))
    done = set()
    if OUT.exists():
        done = {json.loads(line)["uid"] for line in open(OUT, encoding="utf-8")}
    todo = [u for u in bad if u not in done]
    print(f"{len(bad)} non-valid programs, {len(done)} already retested, {len(todo)} to go")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "a", encoding="utf-8", newline="\n") as fh:
        def work(uid: str) -> dict:
            meta = R.run_one(uid, codes[uid]["code"], "CGAL")
            stl = Path(meta["stl"]) if meta.get("stl") else None
            g = R.geometry_proc(stl) if stl and stl.exists() else {}
            # no wall_ms: a committed verdict must be reproducible, and a stopwatch is not a verdict
            return {"uid": uid, "ok": bool(meta.get("ok")), "error_class": meta.get("error_class"),
                    "backend": "CGAL",
                    "geometry_verdict": g.get("geometry_verdict"), "watertight": g.get("watertight"),
                    "n_bodies": g.get("n_bodies"), "volume_mm3": g.get("volume_mm3")}

        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(work, u): u for u in todo}
            for i, fut in enumerate(as_completed(futs), 1):
                row = fut.result()
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                if i % 10 == 0:
                    print(f"  {i}/{len(todo)}", flush=True)
    rows = [json.loads(line) for line in open(OUT, encoding="utf-8")]
    from collections import Counter
    print(Counter(r["geometry_verdict"] for r in rows))


if __name__ == "__main__":
    main()
