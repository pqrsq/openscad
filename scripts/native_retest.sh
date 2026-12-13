#!/usr/bin/env bash
# Native-CLI retest for the torx rows (data/v<VER>/pending_native.jsonl).
#
# WHICH SCRIPT DO I WANT?
#   * on a machine with a native OpenSCAD installed (Windows, macOS, Linux)  -> scripts/native_retest.py
#     (`make native-smoke` / `make native`; no WSL, no AppImage, kernel+mesh verdicts)
#   * in CI, where there is no native install                              -> this script (AppImage, Linux)
#   Both emit the same native_results.jsonl schema.
#
# A crash is not a verdict.  The WASM build of OpenSCAD crashes on every torx program
# (354 attempts, 0 successes -- audit/torx_probe.json), so those rows wait for a native build.
#
# TOOLCHAIN: there is no official 2025.01 AppImage (2025.01.19 is a WASM snapshot; the release list
# is 2026.11-RC0, 2021.01, 2019.05, ...).  apt on ubuntu-latest is 2021.01 and predates the pinned
# BOSL2 + Manifold backend, so it is not an acceptable substitute.  Default pin = newest official
# AppImage, digest-verified; override OSCAD_APPIMAGE_URL/SHA256 to pin a nightly instead.
#
# Every emitted row records: OpenSCAD version + build + sha256, BOSL2 commit, backend flag,
# render flags, the WASM reference it is being compared with, and the per-program verdict.
# Native and WASM disagreements are tagged DIVERGENT_BACKEND downstream and escalated -- never
# auto-quarantined.
#
# Usage:
#   ./scripts/native_retest.sh --install-only          # download + verify the AppImage
#   ./scripts/native_retest.sh [--limit N] [--backend Manifold] [--no-install]
# Output: data/v${VER:-2.0.0}/native_results.jsonl
set -euo pipefail
cd "$(dirname "$0")/.."

VER="${VERSION:-2.0.0}"
APPIMAGE_URL="${OSCAD_APPIMAGE_URL:-https://github.com/openscad/openscad/releases/download/openscad-2026.11-RC0/OpenSCAD-2026.11-RC0-x86_64.AppImage}"
APPIMAGE_SHA256="${OSCAD_APPIMAGE_SHA256:-78c2050aedcf52cca0186151cdcda1118a771491e3bec934b3172d0b03a9de96}"
BOSL2_COMMIT_PIN="${BOSL2_COMMIT:-8158a70535ac09fd6d84235a168610f941e10217}"
TOOLS="${TOOLS_DIR:-$PWD/.tools}"
APPIMAGE="$TOOLS/openscad.AppImage"

LIMIT=0
BACKEND=Manifold
INSTALL_ONLY=0
NO_INSTALL=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --limit) LIMIT="$2"; shift 2 ;;
    --backend) BACKEND="$2"; shift 2 ;;
    --install-only) INSTALL_ONLY=1; shift ;;
    --no-install) NO_INSTALL=1; shift ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
done

# ---- 1. pinned, digest-verified AppImage -------------------------------------------------
if [[ $NO_INSTALL -eq 0 ]]; then
  mkdir -p "$TOOLS"
  if [[ ! -x "$APPIMAGE" ]]; then
    echo "downloading $APPIMAGE_URL"
    curl -fsSL --retry 3 -o "$APPIMAGE" "$APPIMAGE_URL"
    chmod +x "$APPIMAGE"
  fi
  echo "$APPIMAGE_SHA256  $APPIMAGE" | sha256sum -c -
else
  [[ -x "$APPIMAGE" ]] || { echo "no AppImage at $APPIMAGE and --no-install given" >&2; exit 1; }
fi
[[ $INSTALL_ONLY -eq 1 ]] && { echo "installed: $APPIMAGE"; exit 0; }

OPENSCAD_VERSION="$("$APPIMAGE" --appimage-extract-and-run --version 2>&1 | head -1 | tr -d '\n')"
echo "native: $OPENSCAD_VERSION"
echo "wasm reference: OpenSCAD 2025.01.19 (openscad-wasm-prebuilt 1.2.0), backend flags $BACKEND"

# ---- 2. BOSL2 pin must match, or the comparison is meaningless ---------------------------
test -f third_party/BOSL2/version.scad || { echo "third_party/BOSL2 missing" >&2; exit 1; }
grep -q "BOSL_VERSION = \[2,0,791\]" third_party/BOSL2/version.scad \
  || { echo "BOSL2 in third_party/ is not the pinned 2.0.791 -- refusing to emit unpinned verdicts" >&2; exit 1; }

export OPENSCADPATH="$PWD/third_party"     # so `include <BOSL2/std.scad>` resolves
export LIBGL_ALWAYS_SOFTWARE=1

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
OUT="data/v${VER}/native_results.jsonl"
: > "$OUT"

python3 - "$TMP" "$LIMIT" "$BACKEND" "$OUT" "$OPENSCAD_VERSION" "$APPIMAGE_URL" "$APPIMAGE_SHA256" \
         "$BOSL2_COMMIT_PIN" <<'PY'
import json, subprocess, sys, time
from pathlib import Path

try:                       # geometry measurement is mandatory: a compile verdict alone cannot
    import trimesh         # pass the analytic parameter gate (G4), so an unmeasured row is useless
except ImportError:        # noqa: BLE001
    sys.exit("trimesh missing: pip install -r requirements.txt (a COMPILED verdict without geometry "
             "cannot be checked against the prompt, so the row would be unadmittable)")

tmp, limit, backend, out_path, version, appimage_url, appimage_sha, bosl2_commit = sys.argv[1:9]
tmp, limit = Path(tmp), int(limit)
src_path = Path(f"data/v{Path(out_path).parent.name.lstrip('v')}/pending_native.jsonl")
rows = [json.loads(l) for l in open(src_path, encoding="utf-8")]
if limit:
    rows = rows[:limit]

wasm_reference = {"openscad_version": "2025.01.19",
                  "build": "openscad-wasm-prebuilt 1.2.0", "backend": "Manifold",
                  "note": "the build that crashes on these programs (audit/torx_probe.json)"}

ok_n = 0
with open(out_path, "a", encoding="utf-8") as fh:
    for i, row in enumerate(rows, 1):
        src = tmp / f"{row['id'].replace(':', '_')}.scad"
        stl = src.with_suffix(".stl")
        src.write_text(row["code"], encoding="utf-8")
        t0 = time.time()
        p = subprocess.run([".tools/openscad.AppImage", "--appimage-extract-and-run",
                            "--backend", backend, "-o", str(stl), str(src)],
                           capture_output=True, text=True, timeout=900)
        produced = stl.exists() and stl.stat().st_size > 0
        geom = {"geometry_verdict": None, "bbox_extents": None, "volume_mm3": None,
                "watertight": None, "n_bodies": None}
        if produced and p.returncode == 0:
            try:
                mesh = trimesh.load(str(stl), force="mesh")
                geom = {"watertight": bool(mesh.is_watertight),
                        "n_bodies": len(mesh.split(only_watertight=False)),
                        "bbox_extents": [round(float(x), 4) for x in mesh.extents],
                        "volume_mm3": round(float(mesh.volume), 3),
                        "geometry_verdict": "VALID" if (mesh.is_watertight and mesh.volume > 0) else "INVALID"}
            except Exception as exc:  # noqa: BLE001 - a broken STL is a verdict, not a crash
                geom["geometry_verdict"] = "INVALID"
                geom["probe_error"] = f"{type(exc).__name__}: {exc}"[:200]
        stderr = (p.stderr or "") + (p.stdout or "")
        rec = {
            "id": row["id"],
            # toolchain identity -- a verdict without this cannot be compared with a pinned one
            "openscad_version": version,
            "openscad_build": appimage_url.rsplit("/", 1)[-1],
            "openscad_build_sha256": appimage_sha,
            "openscad_kind": "native-appimage",
            "bosl2_commit": bosl2_commit,
            "bosl2_version": "2.0.791",
            "backend": backend,
            "flags": f"--backend {backend} -o <stl>; OPENSCADPATH=third_party; LIBGL_ALWAYS_SOFTWARE=1",
            "wasm_reference": wasm_reference,
            "rc": p.returncode,
            "verdict": "COMPILED" if (p.returncode == 0 and produced) else "FAILED",
            "geometry_verdict": geom["geometry_verdict"],
            "watertight": geom["watertight"],
            "n_bodies": geom["n_bodies"],
            "bbox_extents": geom["bbox_extents"],
            "volume_mm3": geom["volume_mm3"],
            **({"probe_error": geom["probe_error"]} if "probe_error" in geom else {}),
            "empty_object": "top level object is empty" in stderr.lower(),
            "wall_ms": int((time.time() - t0) * 1000),
            "stl_bytes": stl.stat().st_size if produced else 0,
            "stderr_tail": stderr[-800:],
        }
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        ok_n += rec["verdict"] == "COMPILED"
        if i % 20 == 0:
            print(f"  {i}/{len(rows)} ({ok_n} compiled)", flush=True)
print(json.dumps({"tested": len(rows), "compiled": ok_n, "out": out_path,
                  "openscad": version, "bosl2": bosl2_commit, "backend": backend}, indent=2))
PY

echo "done -> $OUT"
echo "next: python scripts/v2/build.py   (V2_ACCEPT_NATIVE=1 to promote native passes, default: escalate)"
