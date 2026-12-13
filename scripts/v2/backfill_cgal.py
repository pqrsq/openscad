"""Add bbox extents to the CGAL retest rows (the retest stores volume only).

The pinhole: a row included with backend=cgal must carry the *CGAL* bbox/volume, otherwise the
analytic checks compare Manifold numbers against a CGAL verdict.  The CGAL STLs are still on disk
under audit/workspace/render/stl/ (gitignored), so this is a cheap probe, not a re-render.

Usage: python scripts/v2/backfill_cgal.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "audit/scripts"))
import render as R  # noqa: E402
import v2_lib as V  # noqa: E402

V.guard_frozen()
SRC = V.CACHE / "cgal_retest.jsonl"
STL = REPO / "audit/workspace/render/stl"

rows = [json.loads(line) for line in open(SRC, encoding="utf-8")]
changed = 0
missing = []
for r in rows:
    if r.get("bbox_extents"):
        continue
    stl = STL / f"{r['uid']}.stl"
    if not stl.exists():
        missing.append(r["uid"])
        continue
    g = R.geometry_proc(stl)
    r["bbox_extents"] = g.get("bbox_extents")
    r["area_mm2"] = g.get("area_mm2")
    r["volume_mm3"] = g.get("volume_mm3")
    r["n_bodies"] = g.get("n_bodies", r.get("n_bodies"))
    r["probe"] = "backfilled from the CGAL STL"
    changed += 1
with open(SRC, "w", encoding="utf-8", newline="\n") as fh:
    for r in rows:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
print(f"{len(rows)} rows, {changed} backfilled, {len(missing)} STL missing: {missing[:5]}")
