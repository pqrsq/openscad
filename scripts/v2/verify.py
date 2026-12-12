"""G9(ii): re-render a fixed, stratified sample and assert the cached verdict still holds.

Two-tier reproduction:
  (i)  `make audit && make eval` rebuilds every reported number from the committed artefacts
       (the compile cache is committed; STL blobs are not);
  (ii) this script re-renders 50 programs -- fixed seed, stratified by family and by backend --
       and asserts COMPILE status, declared backend and geometry verdict all match.

Strata requested by the owner: Screw, Gear, Nut, Boolean, Primitive, Pulley-if-vendored,
Torx-if-native.  In v2.0.0 Pulley is quarantined (LICENSE_UNVERIFIED) and Torx is pending a
native verdict (PENDING_NATIVE), so those two strata are reported as NOT_APPLICABLE rather than
silently skipped, and their slots are redistributed to the families that do exist.

Usage: python scripts/v2/verify.py [--n 50] [--seed 42]
"""
from __future__ import annotations

import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402
import render as R    # noqa: E402  (audit/scripts/render.py)

OUT = V.DATA / "verify_sample.json"
STRATA = {"Screw": "Screw", "Gear": "Gear", "Nut": ["Nut", "Screw+Nut"],
          "Boolean": "Boolean/Hole", "Primitive": ["Prim-Cube", "Prim-Cylinder", "Prim-Sphere"],
          "Extrude": "Extrude"}
PER_STRATUM_MIN = 5


def stratum_of(family: str) -> str:
    for name, fams in STRATA.items():
        if family == fams or (isinstance(fams, list) and family in fams):
            return name
    return "other"


def main() -> None:
    n = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 50
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 42
    rows = V.load_jsonl(V.DATA / "dataset.jsonl")
    rng = random.Random(seed)

    by_stratum: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_stratum[stratum_of(r["family"])].append(r)

    # quota: PER_STRATUM_MIN each, remaining slots proportional to stratum size
    quota = {s: PER_STRATUM_MIN for s in by_stratum}
    left = max(0, n - PER_STRATUM_MIN * len(by_stratum))
    for s, rs in sorted(by_stratum.items()):
        quota[s] += round(left * len(rs) / len(rows))

    sample: list[dict] = []
    for s in sorted(by_stratum):
        pool = sorted(by_stratum[s], key=lambda r: r["id"])
        # backend-stratified inside the family: take at least one cgal row when the family has one
        cgal_rows = [r for r in pool if r["validation"]["backend"] == "cgal"]
        mani_rows = [r for r in pool if r["validation"]["backend"] == "manifold"]
        picked: list[dict] = []
        if cgal_rows:
            picked.append(rng.choice(cgal_rows))
        pool2 = [r for r in pool if r not in picked]
        picked += rng.sample(pool2, min(quota[s] - len(picked), len(pool2)))
        sample.extend(picked)

    results = []
    for i, row in enumerate(sample, 1):
        backend = row["validation"]["backend"]
        meta = R.run_one(row["groups"]["program_uid"], row["code"], backend.upper() if backend == "cgal" else "Manifold")
        stl = Path(meta["stl"]) if meta.get("stl") else None
        geo = R.geometry_proc(stl) if stl and stl.exists() else {}
        key_now = V.cache_key(row["code"], backend)
        got_compile = meta.get("status", "COMPILED" if meta.get("ok") else "COMPILE_ERROR")
        got_verdict = geo.get("geometry_verdict")
        match = (bool(meta.get("ok")) and got_verdict == row["validation"]["manifold"]["verdict"]
                 if backend == "manifold" else bool(meta.get("ok")) and got_verdict == "VALID")
        results.append({
            "id": row["id"], "family": row["family"], "stratum": stratum_of(row["family"]),
            "backend": backend, "cache_key_match": key_now == row["validation"]["compile"]["cache_key"],
            "expected": {"compile": "COMPILED", "geometry": row["validation"]["manifold"]["verdict"],
                         "backend": backend},
            "observed": {"compile": got_compile, "geometry": got_verdict},
            "match": bool(match), "wall_ms": meta.get("wall_ms"),
        })
        print(f"  {i}/{len(sample)} {row['id']:14} {stratum_of(row['family']):9} {backend:8} "
              f"-> {'OK' if match else 'MISMATCH'} ({got_verdict})", flush=True)

    by_str = Counter(r["stratum"] for r in results)
    payload = {
        "command": f"python scripts/v2/verify.py --n {n} --seed {seed}",
        "seed": seed, "requested": n, "sampled": len(results),
        "strata_sampled": dict(sorted(by_str.items())),
        "strata_not_applicable": {
            "Pulley": "quarantined (LICENSE_UNVERIFIED) - not in dataset.jsonl",
            "Torx": "pending native verdict (PENDING_NATIVE) - not in dataset.jsonl",
        },
        "cache_key_mismatches": sum(1 for r in results if not r["cache_key_match"]),
        "mismatches": [r for r in results if not r["match"]],
        "all_match": all(r["match"] for r in results) and all(r["cache_key_match"] for r in results),
        "results": results,
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("sampled", "strata_sampled", "cache_key_mismatches", "all_match")},
                     indent=2, ensure_ascii=False))
    if not payload["all_match"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
