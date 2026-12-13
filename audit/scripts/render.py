"""Compile + geometry over UNIQUE normalised codes.

Pipeline per unique code (uid = sha256(normalised code)[:16]):
    code file -> node oscad_render.mjs -> official OpenSCAD (WASM) -> STL
    -> trimesh: watertight / winding / volume / bbox / bodies

Outputs
    audit/compile_results.jsonl   one line per uid: rc, error class, backend, timings
    audit/geometry_results.jsonl  one line per uid: valid/watertight/volume/bbox

Resume: results already present are kept and skipped (--force to redo).
Batching/timeout are per uid; a hang cannot poison the run.

Pulley rows are NOT special-cased here -- they are compiled like everything else
and fail honestly with INCLUDES_MISSING, which the records stage maps to
BLOCKED_EXTERNAL (the library is not in the repo and is not BOSL2).

Usage: python audit/scripts/render.py [--workers 8] [--limit N] [--force]
                                      [--keep-stl] [--sources main,helical,newnut]
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lib_data as L  # noqa: E402

REPO = L.REPO
SCRIPTS = REPO / "audit/scripts"
WORK = Path(os.environ.get("RENDER_WORK", str(REPO / "audit/workspace/render")))
# v2 vendors BOSL2 at the same pin; BOSL2_DIR lets the v2 pipeline render from third_party/
# so a fresh clone needs no network and no audit workspace.
BOSL2 = Path(os.environ.get("BOSL2_DIR", str(REPO / "audit/workspace/BOSL2")))
NODE_PKG = os.environ.get("OSCAD_WASM_DIR", "/tmp/oscadwb/package")
TIMEOUT = int(os.environ.get("RENDER_TIMEOUT", "180"))

COMPILE_OUT = REPO / "audit/compile_results.jsonl"
GEOM_OUT = REPO / "audit/geometry_results.jsonl"


def unique_codes(sources) -> dict[str, dict]:
    """uid -> {code, record_ids, family, external_deps} over the chosen sources."""
    out: dict[str, dict] = {}
    for rec in L.load_all(sources):
        norm = L.normalize_code(rec.code)
        uid = L.sha256(norm)[:16]
        row = out.setdefault(uid, {"uid": uid, "code": rec.code, "records": [], "families": set(),
                                   "external_deps": set(), "n_records": 0})
        row["records"].append(rec.record_id)
        row["families"].add(rec.family)
        row["external_deps"].update(rec.external_deps)
        row["n_records"] += 1
    return out


def classify(meta: dict) -> str:
    if "INCLUDES_MISSING" in meta.get("error_class", "") or "Can't open include file" in meta.get("stderr", ""):
        return "INCLUDES_MISSING"
    return meta.get("error_class", "NONE")


# Retry rules.  NOTE: `error_class` is "NONE" for *successful* compiles, so this filter must be
# keyed on status, not on error_class -- an earlier version re-ran 17 good torx rows and replaced
# their compile verdicts with crashes (the crash is partly nondeterministic; see METHODS).
RETRYABLE_ERR = {"TIMEOUT", "NO_OUTPUT", "OOM"}
RETRY_ERRS_FOR_CRASH = True


def run_one(uid: str, code: str, backend: str) -> dict:
    code_path = WORK / "code" / f"{uid}.scad"
    # callers include the eval harness and one-off re-measurements, not only main(): create the
    # scratch tree here so a fresh clone (audit/workspace/ is gitignored) does not need a warm-up run.
    code_path.parent.mkdir(parents=True, exist_ok=True)
    (WORK / "stl").mkdir(parents=True, exist_ok=True)
    stl_path = WORK / "stl" / f"{uid}.stl"
    code_path.write_text(code, encoding="utf-8")
    cmd = ["node", str(SCRIPTS / "oscad_render.mjs"), "--code", str(code_path), "--stl", str(stl_path),
           "--bosl2", str(BOSL2), "--backend", backend]
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT)
        raw = p.stdout.strip().splitlines()
        meta = json.loads(raw[-1]) if raw else {"ok": False, "error_class": "NO_OUTPUT",
                                                 "stderr": p.stderr[-1500:]}
    except subprocess.TimeoutExpired:
        meta = {"ok": False, "error_class": "TIMEOUT", "stderr": f"subprocess exceeded {TIMEOUT}s"}
    meta["wall_ms"] = int((time.time() - t0) * 1000)
    meta["backend_requested"] = backend
    meta.pop("stdout", None)
    meta["stderr"] = (meta.get("stderr") or "")[:1500]
    if meta.get("ok") and stl_path.exists():
        meta["stl"] = str(stl_path)
    else:
        meta["stl"] = None
    return meta


def geometry_proc(stl_path: Path) -> dict:
    """Geometry in a child process: trimesh does not give memory back, and the parent
    otherwise grows to the machine's limit over 2,581 meshes."""
    try:
        p = subprocess.run([sys.executable, str(SCRIPTS / "geometry_probe.py"), str(stl_path)],
                           capture_output=True, text=True, timeout=600)
        return json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else \
            {"geometry_verdict": "LOAD_FAILED", "detail": (p.stderr or "")[-300:]}
    except subprocess.TimeoutExpired:
        return {"geometry_verdict": "LOAD_FAILED", "detail": "geometry probe timed out"}
    except Exception as e:  # noqa: BLE001
        return {"geometry_verdict": "LOAD_FAILED", "detail": str(e)[:300]}


def geometry(stl_path: Path) -> dict:
    import trimesh

    try:
        # process=True merges duplicate STL vertices -- without it every mesh
        # reads as non-watertight (STL stores no vertex sharing)
        mesh = trimesh.load_mesh(str(stl_path))
    except Exception as e:  # noqa: BLE001
        return {"geometry_verdict": "LOAD_FAILED", "detail": str(e)[:300]}
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(tuple(mesh.dump()))
    if len(mesh.vertices):
        mesh.merge_vertices()
    extents = mesh.extents.tolist() if len(mesh.vertices) else [0, 0, 0]
    bodies = mesh.split(only_watertight=False)
    res = {
        "n_vertices": int(len(mesh.vertices)),
        "n_faces": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "is_volume": bool(mesh.is_volume),
        "euler_number": int(mesh.euler_number),
        "volume_mm3": round(float(abs(mesh.volume)), 4),
        "area_mm2": round(float(mesh.area), 3),
        "bbox_extents": [round(float(x), 4) for x in extents],
        "n_bodies": len(bodies),
        "degenerate_faces": int((mesh.area_faces < 1e-10).sum()),
        "duplicate_faces": int(len(mesh.faces) - len(set(map(tuple, mesh.faces)))),
    }
    if res["n_faces"] == 0 or max(res["bbox_extents"]) <= 0:
        res["geometry_verdict"] = "EMPTY"
    elif not res["watertight"]:
        res["geometry_verdict"] = "NOT_WATERTIGHT"
    elif not res["winding_consistent"]:
        res["geometry_verdict"] = "WINDING_INCONSISTENT"
    elif res["volume_mm3"] <= 0:
        res["geometry_verdict"] = "ZERO_VOLUME"
    elif max(res["bbox_extents"]) > 5000:
        res["geometry_verdict"] = "OUT_OF_SCALE"
    else:
        res["geometry_verdict"] = "VALID"
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--keep-stl", action="store_true")
    ap.add_argument("--sources", default="main,helical,newnut")
    ap.add_argument("--retry-errors", action="store_true",
                    help="re-run only the rows that failed with a retryable class (WASM crash / timeout / no class)")
    args = ap.parse_args()

    (WORK / "code").mkdir(parents=True, exist_ok=True)
    (WORK / "stl").mkdir(parents=True, exist_ok=True)

    done_c: dict[str, dict] = {}
    done_g: dict[str, dict] = {}
    if not args.force:
        if COMPILE_OUT.exists():
            done_c = {r["uid"]: r for r in L.load_jsonl(COMPILE_OUT)}
        if GEOM_OUT.exists():
            done_g = {r["uid"]: r for r in L.load_jsonl(GEOM_OUT)}

    codes = unique_codes(tuple(args.sources.split(",")))
    if args.retry_errors:
        retry = {u for u, r in done_c.items()
                 if u in codes and (r["status"] == "TOOLING_CRASH" or r.get("error_class") in RETRYABLE_ERR)}
        for u in retry:
            done_c.pop(u, None)
            done_g.pop(u, None)
        print(f"retrying {len(retry)} retryable failures")
    need_g = [u for u in done_c if u not in done_g and done_c[u].get("stl")]
    todo = [(u, v) for u, v in codes.items() if u not in done_c]
    if args.limit:
        todo = todo[: args.limit]

    print(f"unique codes: {len(codes)}  already compiled: {len(done_c)}  to compile: {len(todo)}  geometry-only: {len(need_g)}")

    c_lock = open(COMPILE_OUT, "a", encoding="utf-8")
    g_lock = open(GEOM_OUT, "a", encoding="utf-8")

    def handle(uid: str, info: dict, meta: dict) -> None:
        meta.setdefault("error_class", "NONE")
        meta["error_class"] = classify(meta)
        status = "COMPILED" if meta.get("ok") else "COMPILE_ERROR"
        if status == "COMPILE_ERROR" and meta["error_class"] == "WASM_CRASH":
            status = "TOOLING_CRASH"      # evaluator crashed; says nothing about the model
        row = {
            "uid": uid,
            "status": status,
            "rc": meta.get("rc"),
            "error_class": meta["error_class"],
            "warnings": meta.get("warnings", 0),
            "backend": meta.get("backend"),
            "wall_ms": meta.get("wall_ms"),
            "openscad_ms": meta.get("ms"),
            "stl_bytes": meta.get("stl_bytes", 0),
            "stderr_tail": (meta.get("stderr") or "")[-600:],
            "n_records": len(info["records"]),
            "families": sorted(info["families"]),
            "external_deps": sorted(info["external_deps"]),
            "record_ids": info["records"][:5],
        }
        c_lock.write(json.dumps(row, ensure_ascii=False) + "\n")
        c_lock.flush()
        done_c[uid] = row
        if meta.get("stl"):
            g = geometry_proc(Path(meta["stl"]))
            g.update({"uid": uid, "status": "GEOMETRY_OK"})
            g_lock.write(json.dumps(g, ensure_ascii=False) + "\n")
            g_lock.flush()
            done_g[uid] = g

    try:
        if todo:
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = {ex.submit(run_one, u, v["code"], "Manifold"): (u, v) for u, v in todo}
                n = 0
                for fut in as_completed(futs):
                    u, v = futs[fut]
                    meta = fut.result()
                    n += 1
                    if not meta.get("ok") and meta.get("error_class") in ("GEOMETRY_ERROR", "EVAL_ERROR", "OOM"):
                        # one honest retry with the legacy backend
                        meta2 = run_one(u, v["code"], "CGAL")
                        meta2["backend_requested"] = "Manifold"
                        meta = meta2 if meta2.get("ok") else meta
                    handle(u, v, meta)
                    if n % 50 == 0:
                        print(f"  {n}/{len(todo)} compiled ({time.strftime('%H:%M:%S')})", flush=True)
        for u in need_g:
            stl = Path(done_c[u]["stl"]) if False else WORK / "stl" / f"{u}.stl"
            if stl.exists() and u not in done_g:
                g = geometry_proc(stl)
                g.update({"uid": u, "status": "GEOMETRY_OK"})
                g_lock.write(json.dumps(g, ensure_ascii=False) + "\n")
                done_g[u] = g
    finally:
        c_lock.close()
        g_lock.close()

    # compact: last row per uid wins (a retry appends a new line)
    def compact(path: Path) -> None:
        if not path.exists():
            return
        rows = {}
        for r in L.load_jsonl(path):
            if r.get("error_class") == "WASM_CRASH":
                r["status"] = "TOOLING_CRASH"   # normalise rows written before the distinction
            rows[r["uid"]] = r
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows.values():
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    if args.retry_errors:
        compact(COMPILE_OUT)
        compact(GEOM_OUT)
        done_c = {r["uid"]: r for r in L.load_jsonl(COMPILE_OUT)}
        done_g = {r["uid"]: r for r in L.load_jsonl(GEOM_OUT)}

    if not args.keep_stl:
        shutil.rmtree(WORK / "stl", ignore_errors=True)
        (WORK / "stl").mkdir(parents=True, exist_ok=True)

    # summary
    from collections import Counter

    status = Counter(r["status"] for r in done_c.values())
    errs = Counter(r["error_class"] for r in done_c.values())
    geomv = Counter(r.get("geometry_verdict") for r in done_g.values())
    summary = {
        "unique_codes": len(codes),
        "compiled_rows": len(done_c),
        "status": dict(status),
        "error_classes": dict(errs),
        "geometry_verdicts": dict(geomv),
        "records_covered": sum(r.get("n_records", 0) for r in done_c.values()),
    }
    (REPO / "audit/render_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
