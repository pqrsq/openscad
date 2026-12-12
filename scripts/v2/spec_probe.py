"""Behavioural domain lint: which fastener specs does the pinned BOSL2 actually accept?

Source scanning does not work here -- BOSL2 builds its metric tables programmatically and contains
no "M4" literal anywhere in its .scad files, so a grep-based lint reports M4 as unknown.  The only
honest test is the compiler: render `screw(spec=…)` / `nut(spec=…)` and see whether geometry comes
out.

Output: data/v2.0.0/cache/spec_probe.json  (committed; the harness reads it)
Usage:  python scripts/v2/spec_probe.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/v2"))
sys.path.insert(0, str(REPO / "audit/scripts"))
import v2_lib as V  # noqa: E402
import render as R  # noqa: E402

OUT = V.CACHE / "spec_probe.json"
HEAD = 'include <BOSL2/std.scad>\ninclude <BOSL2/screws.scad>\n'


def main() -> None:
    specs = set()
    for line in open(V.DATA / "dataset.jsonl", encoding="utf-8"):
        pass  # placeholder so the file handle closes; rows are read below
    for name in ("dataset.jsonl", "quarantine.jsonl", "pending_native.jsonl"):
        p = V.DATA / name
        if not p.exists():
            continue
        for line in open(p, encoding="utf-8"):
            row = json.loads(line)
            code = row["code"]
            for key in ('spec="', ):
                i = 0
                while True:
                    j = code.find(key, i)
                    if j < 0:
                        break
                    k = code.find('"', j + len(key))
                    if k < 0:
                        break
                    specs.add(code[j + len(key):k].split("x")[0])
                    i = k + 1
    specs = sorted(s for s in specs if s.startswith("M") or s.startswith("#"))
    print(f"{len(specs)} distinct specs: {specs}")

    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for spec in specs:
        if spec in prev:
            continue
        results = {}
        for kind, code in (("screw", f'screw(spec="{spec}", length=10);'),
                           ("nut", f'nut(spec="{spec}");')):
            meta = R.run_one("probe_" + V.sha256(kind + spec)[:16], HEAD + code, "Manifold")
            stl = Path(meta["stl"]) if meta.get("stl") else None
            g = R.geometry_proc(stl) if stl and stl.exists() else {}
            results[kind] = {"ok": bool(meta.get("ok")) and g.get("geometry_verdict") == "VALID",
                             "verdict": g.get("geometry_verdict"),
                             "error": (meta.get("stderr") or "")[-200:] if not meta.get("ok") else None}
        prev[spec] = results
        print(f"  {spec:8} screw={'ok' if results['screw']['ok'] else 'FAIL':4} "
              f"nut={'ok' if results['nut']['ok'] else 'FAIL'}", flush=True)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(prev, indent=2, sort_keys=True), encoding="utf-8")
    ok = [s for s, v in prev.items() if v["screw"]["ok"] or v["nut"]["ok"]]
    print(json.dumps({"specs": len(prev), "usable": len(ok), "unusable": sorted(set(prev) - set(ok))}, indent=2))


if __name__ == "__main__":
    main()
