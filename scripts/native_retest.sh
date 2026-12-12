#!/usr/bin/env bash
# Native-CLI retest for data/v2.0.0/pending_native.jsonl (the 236 torx rows).
#
# Why this exists: the WASM build of OpenSCAD 2025.01.19 crashes deterministically on every
# torx-drive program (354 attempts, 0 successes -- audit/torx_probe.json).  That is a property
# of the evaluator, not of the model, so the rows are neither broken nor acquitted; they wait for
# a verdict from a *native* build.  This script produces that verdict.
#
# Requirements: openscad >= 2021.01 on PATH (apt: `openscad`), python3, and the vendored BOSL2.
# Usage:  ./scripts/native_retest.sh [--limit N] [--backend Manifold]
# Output: data/v2.0.0/native_results.jsonl   (then: python scripts/v2/build.py && make v2)
set -euo pipefail
cd "$(dirname "$0")/.."

LIMIT=0
BACKEND=Manifold
while [[ $# -gt 0 ]]; do
  case "$1" in
    --limit) LIMIT="$2"; shift 2 ;;
    --backend) BACKEND="$2"; shift 2 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

command -v openscad >/dev/null || { echo "openscad not on PATH" >&2; exit 1; }
OPENSCAD_VERSION="$(openscad --version 2>&1 | tr -d '\n')"
echo "native: ${OPENSCAD_VERSION}"
export OPENSCADPATH="$PWD/third_party"     # so `include <BOSL2/std.scad>` resolves

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
OUT="data/v2.0.0/native_results.jsonl"
: > "$OUT"

python3 - "$TMP" "$LIMIT" "$BACKEND" "$OUT" "$OPENSCAD_VERSION" <<'PY'
import json, os, subprocess, sys, time
from pathlib import Path

tmp, limit, backend, out_path, version = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
tmp = Path(tmp)
rows = [json.loads(l) for l in open("data/v2.0.0/pending_native.jsonl", encoding="utf-8")]
if limit:
    rows = rows[:limit]
ok_n = 0
with open(out_path, "a", encoding="utf-8") as fh:
    for i, row in enumerate(rows, 1):
        src = tmp / f"{row['id'].replace(':', '_')}.scad"
        stl = src.with_suffix(".stl")
        src.write_text(row["code"], encoding="utf-8")
        t0 = time.time()
        p = subprocess.run(["openscad", "--backend", backend, "-o", str(stl), str(src)],
                           capture_output=True, text=True, timeout=900)
        rec = {"id": row["id"], "openscad": version, "backend": backend,
               "rc": p.returncode, "ok": p.returncode == 0 and stl.exists() and stl.stat().st_size > 0,
               "wall_ms": int((time.time() - t0) * 1000),
               "stl_bytes": stl.stat().st_size if stl.exists() else 0,
               "stderr_tail": (p.stderr or "")[-800:], "empty_object": "empty" in (p.stdout or "").lower()
                                                                    or "empty" in (p.stderr or "").lower()}
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        ok_n += rec["ok"]
        if i % 20 == 0:
            print(f"  {i}/{len(rows)} ({ok_n} ok)", flush=True)
print(json.dumps({"tested": len(rows), "compiled": ok_n, "out": out_path}, indent=2))
PY
echo "done -> $OUT"
echo "next: python scripts/v2/build.py && python scripts/v2/split.py && python scripts/v2/validate.py"
