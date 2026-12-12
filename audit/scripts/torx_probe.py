"""audit/torx_probe.json -- how unstable is the torx crash?

Observed sequence: a first sweep crashed 101 of the 118 `drive="torx"` programs and compiled 17;
a retry pass then crashed (some of) those 17.  The crash is therefore *partly nondeterministic*,
and a single attempt cannot be reported as a verdict.

This script gives every torx program two fresh attempts (a fresh node process each time, as the
WASM instance cannot be reused) and records the outcome per attempt.  A program that compiles at
least once is a program the toolchain can accept, so it keeps a COMPILED verdict and is flagged
`flaky`; a program that crashes both times is `TOOLING_CRASH` -- unverifiable here, not broken.

Usage: python audit/scripts/torx_probe.py [--attempts 2]
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402
import render as R  # noqa: E402

REPO = L.REPO
OUT = REPO / "audit/torx_probe.json"
COMPILE = REPO / "audit/compile_results.jsonl"
GEOM = REPO / "audit/geometry_results.jsonl"


def main() -> None:
    attempts = int(sys.argv[sys.argv.index("--attempts") + 1]) if "--attempts" in sys.argv else 2
    codes = R.unique_codes(("main", "helical", "newnut"))
    torx = {u: v for u, v in codes.items() if "torx" in v["code"]}
    print(f"{len(torx)} torx programs, {attempts} attempts each")

    outcomes, best = {}, {}
    for i, (uid, info) in enumerate(sorted(torx.items()), 1):
        seq = []
        for _ in range(attempts):
            meta = R.run_one(uid, info["code"], "Manifold")
            ok = bool(meta.get("ok"))
            seq.append("compiled" if ok else meta.get("error_class"))
            if ok:
                best[uid] = meta
                break
        outcomes[uid] = seq
        if i % 20 == 0:
            print(f"  {i}/{len(torx)}", flush=True)

    compiled = [u for u, s in outcomes.items() if "compiled" in s]
    payload = {
        "command": f"python audit/scripts/torx_probe.py --attempts {attempts}",
        "torx_programs": len(torx),
        "records_represented": sum(v["n_records"] for v in torx.values()),
        "attempts_each": attempts,
        "compiled_at_least_once": len(compiled),
        "crashed_every_attempt": len(torx) - len(compiled),
        "first_attempt_outcomes": dict(Counter(s[0] for s in outcomes.values())),
        "sequence_patterns": {str(k): v for k, v in Counter(str(s) for s in outcomes.values()).items()},
        "outcomes": outcomes,
        "verdict": ("the torx path is unstable in this evaluator: a single crash must not be read "
                    "as 'OpenSCAD rejects this model'"),
    }
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in ("torx_programs", "compiled_at_least_once",
                                              "crashed_every_attempt", "first_attempt_outcomes",
                                              "sequence_patterns")}, indent=2))

    # a program that compiled keeps a COMPILED verdict, flagged as unstable
    if best:
        rows = {r["uid"]: r for r in L.load_jsonl(COMPILE)}
        grows = {r["uid"]: r for r in L.load_jsonl(GEOM)}
        for uid, meta in best.items():
            row = rows.get(uid, {})
            row.update({"uid": uid, "status": "COMPILED", "error_class": "NONE", "rc": meta.get("rc"),
                        "warnings": meta.get("warnings", 0), "backend": meta.get("backend"),
                        "wall_ms": meta.get("wall_ms"), "openscad_ms": meta.get("ms"),
                        "stl_bytes": meta.get("stl_bytes", 0), "stl": meta.get("stl"),
                        "stderr_tail": (meta.get("stderr") or "")[-600:],
                        "flaky": outcomes[uid], "n_attempts": attempts})
            rows[uid] = row
            if meta.get("stl"):
                g = R.geometry_proc(Path(meta["stl"]))
                g.update({"uid": uid, "status": "GEOMETRY_OK", "flaky": outcomes[uid]})
                grows[uid] = g
        for path, data in ((COMPILE, rows), (GEOM, grows)):
            with open(path, "w", encoding="utf-8") as fh:
                for r in data.values():
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"updated {len(best)} compile rows and {len(grows)} geometry rows")


if __name__ == "__main__":
    main()
