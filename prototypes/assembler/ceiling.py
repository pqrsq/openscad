#!/usr/bin/env python3
"""THE CEILING TEST (task A3) — how much of the corpus a hybrid could reach with perfect extraction.

No model is involved.  For every gold program in the three assembled families (spur gear, metric
screw, hex nut) the spec is *derived from the dataset's own params and code*, validated, emitted, and
rendered.  The rendered geometry is compared with the gold row's recorded geometry inside the
dataset's declared G4 tolerances.  The result is the architecture ceiling: what NL -> JSON spec ->
deterministic BOSL2 assembler could achieve if parameter extraction were flawless.

What each row can be
--------------------
NOT_DERIVABLE   the gold program uses something the spec language does not express (a helical gear,
                an extra BOSL2 argument), or its params contradict its code.  No spec is invented.
MULTI_INSTANCE  the spec is expressible but the gold program repeats the object (a `for` loop over
                `translate`s), so the gold geometry is an arrangement of N solids.  One spec, one
                solid: the two are not like-for-like, and the row is counted apart, not as a match.
UNSUPPORTED     a spec was derived but is outside the schema (mirror of the assembler's verdict).
INVALID         a spec was derived and is inside the schema but physically wrong -- a real finding
                about the gold row, e.g. a bore that leaves no rim.
RENDER_FAIL     the assembler's code was emitted but did not render.
MATCH           rendered geometry agrees with the gold row's recorded geometry: max bbox deviation
                <= 1 % and volume deviation <= 2 % (both far inside the G4 bands), and the solid is
                closed.  The 1 %/2 % split is stated here and applied to every row identically.
GEOMETRY_DIFF   it rendered, but disagrees beyond that -- with the deltas kept.

The gold side is the corpus's own recorded `validation.bbox/volume`, not a fresh render: it is the
frozen measurement the dataset's gates were computed on, and re-rendering 2,700 programs to
reconstruct numbers that are already committed would add hours without adding evidence.  A
`--calibrate` run re-renders a sample of gold programs and shows the recorded numbers reproduce.

Usage
  python prototypes/assembler/ceiling.py --dry-run            # derivation only, no rendering
  python prototypes/assembler/ceiling.py --workers 2          # the real thing
  python prototypes/assembler/ceiling.py --calibrate 6        # gold re-render check only
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "scripts/v2"))
sys.path.insert(0, str(REPO / "audit/scripts"))

os.environ.setdefault("BOSL2_DIR", str(REPO / "third_party/BOSL2"))
os.environ.setdefault("OSCAD_WASM_DIR", "/tmp/oscadwb/package")
os.environ.setdefault("RENDER_WORK", str(REPO / "build/assembler_render"))

import assembler as A                      # noqa: E402
import v2_lib as V                         # noqa: E402
import render as R                         # noqa: E402  (the pinned rendering path)

DATA = REPO / "data" / "v2.0.1"
OUT = HERE / "out"
FAMILIES = ("Gear", "Screw", "Nut")
FAMILY_SPEC = {"Gear": "gear", "Screw": "screw", "Nut": "nut"}

BBOX_TOL = 0.01        # 1 %  -- tighter than G4's 1-2 %, so a MATCH is a strong statement
VOLUME_TOL = 0.02      # 2 %  -- tighter than G4's 3-4 %

DERIVABLE, NOT_DERIVABLE, MULTI_INSTANCE = "DERIVABLE", "NOT_DERIVABLE", "MULTI_INSTANCE"


# ---------------------------------------------------------------------------------------------
# spec derivation -- from the dataset's params and code, never from a guess
# ---------------------------------------------------------------------------------------------
_CALL = re.compile(r"\b(spur_gear|screw|nut)\s*\((.*?)\)\s*;", re.S)
_ARG = re.compile(r"(\w+)\s*=\s*([^,]+)")

# arguments each family's schema can express; anything else makes the row NOT_DERIVABLE.
# v2 adds the four BOSL2 spur_gear arguments the corpus actually uses (helical, herringbone,
# pressure_angle, slices) and the two screw() arguments (thread_len, thread).
GEAR_ARGS = {"mod", "teeth", "thickness", "shaft_diam", "helical", "herringbone",
             "pressure_angle", "slices"}
SCREW_ARGS = {"spec", "length", "head", "drive", "thread", "thread_len"}
NUT_ARGS = {"spec", "shape", "thread", "tolerance", "nutwidth", "thickness"}


def _num(text: str) -> float | None:
    try:
        return float(str(text).strip().strip('"'))
    except ValueError:
        return None


def _code_args(code: str) -> tuple[str | None, dict]:
    m = _CALL.search(code)
    if not m:
        return None, {}
    name, body = m.group(1), m.group(2)
    args = {}
    for key, value in _ARG.findall(body):
        args[key] = value.strip()
    return name, args


# a gold program that places the object more than once: one spec cannot describe the arrangement
_INSTANCING = re.compile(r"\bfor\s*\(|\btranslate\s*\(")


def derive_spec(row: dict) -> dict:
    """{'verdict': DERIVABLE|NOT_DERIVABLE, 'spec': {...}|None, 'reason': str}"""
    fam = row["family"]
    params = row.get("params") or {}
    call, args = _code_args(row["code"])
    wanted = {"Gear": "spur_gear", "Screw": "screw", "Nut": "nut"}[fam]
    if call != wanted:
        return {"verdict": NOT_DERIVABLE, "spec": None,
                "reason": f"code calls {call or 'nothing'}, not {wanted}"}
    if _INSTANCING.search(row["code"]):
        return {"verdict": MULTI_INSTANCE, "spec": None,
                "reason": "gold program repeats the object (for/translate): spec derivable, "
                          "gold geometry is an arrangement"}

    if fam == "Gear":
        extra = set(args) - GEAR_ARGS
        if extra:
            return {"verdict": NOT_DERIVABLE, "spec": None,
                    "reason": f"gear argument(s) outside schema v1: {sorted(extra)}"}
        m = _num(args.get("mod", params.get("module")))
        z = _num(args.get("teeth", params.get("teeth")))
        th = _num(args.get("thickness", params.get("thickness")))
        if m is None or z is None or th is None:
            return {"verdict": NOT_DERIVABLE, "spec": None, "reason": "module/teeth/thickness missing"}
        pitch = params.get("pitch_diameter")
        if pitch is not None and abs(float(pitch) - m * z) > 1e-6:
            return {"verdict": NOT_DERIVABLE, "spec": None,
                    "reason": f"params contradict code: pitch_diameter={pitch} != m*z={m * z:g}"}
        spec = {"spec_version": A.SPEC_VERSION, "family": "gear", "module": m,
                "teeth": int(round(z)), "thickness": th}
        if "shaft_diam" in args:
            shaft = _num(args["shaft_diam"])
            if shaft is None:
                return {"verdict": NOT_DERIVABLE, "spec": None,
                        "reason": f"shaft_diam={args['shaft_diam']!r} is not a number"}
            spec["shaft_diam"] = shaft
        for key in ("helical", "pressure_angle"):
            if key in args:
                val = _num(args[key])
                if val is None:
                    return {"verdict": NOT_DERIVABLE, "spec": None,
                            "reason": f"{key}={args[key]!r} is not a number"}
                spec[key] = val
        if "herringbone" in args:
            raw = args["herringbone"].strip().lower()
            if raw not in ("true", "false"):
                return {"verdict": NOT_DERIVABLE, "spec": None,
                        "reason": f"herringbone={args['herringbone']!r} is not boolean"}
            spec["herringbone"] = raw == "true"
        if "slices" in args:
            val = _num(args["slices"])
            if val is None or int(val) != val:
                return {"verdict": NOT_DERIVABLE, "spec": None,
                        "reason": f"slices={args['slices']!r} is not an integer"}
            spec["slices"] = int(val)
        return {"verdict": DERIVABLE, "spec": spec, "reason": ""}

    if fam == "Screw":
        extra = set(args) - SCREW_ARGS
        if extra:
            return {"verdict": NOT_DERIVABLE, "spec": None,
                    "reason": f"screw argument(s) outside schema v1: {sorted(extra)}"}
        spec_name = args.get("spec", "").strip().strip('"') or params.get("spec")
        length = _num(args.get("length", params.get("length")))
        if not spec_name or length is None:
            return {"verdict": NOT_DERIVABLE, "spec": None, "reason": "spec/length missing"}
        spec = {"spec_version": A.SPEC_VERSION, "family": "screw", "spec": str(spec_name),
                "length": length}
        for key in ("head", "drive"):
            val = args.get(key, params.get(key))
            if val:
                spec[key] = str(val).strip().strip('"')
        if "thread_len" in args or "thread_len" in params:
            val = _num(args.get("thread_len", params.get("thread_len")))
            if val is None:
                return {"verdict": NOT_DERIVABLE, "spec": None,
                        "reason": f"thread_len={args.get('thread_len')!r} is not a number"}
            spec["thread_len"] = val
        if "thread" in args:
            raw = args["thread"].strip()
            low = raw.lower()
            if low in ("true", "false"):
                spec["thread"] = low == "true"
            elif raw.startswith('"') or raw.startswith("'"):
                spec["thread"] = raw.strip().strip('"\'')
            else:
                val = _num(raw)
                if val is None:
                    return {"verdict": NOT_DERIVABLE, "spec": None,
                            "reason": f"thread={raw!r} is not a class, a pitch or a boolean"}
                spec["thread"] = val
        return {"verdict": DERIVABLE, "spec": spec, "reason": ""}

    extra = set(args) - NUT_ARGS
    if extra:
        return {"verdict": NOT_DERIVABLE, "spec": None,
                "reason": f"nut argument(s) outside schema v1: {sorted(extra)}"}
    spec_name = args.get("spec", "").strip('"') or params.get("spec")
    if not spec_name:
        return {"verdict": NOT_DERIVABLE, "spec": None, "reason": "spec missing"}
    spec = {"spec_version": A.SPEC_VERSION, "family": "nut", "spec": str(spec_name)}
    for key in ("shape", "thread", "tolerance"):
        val = args.get(key, params.get(key))
        if val:
            spec[key] = str(val).strip().strip('"')
    if "nutwidth" in args:
        val = _num(args["nutwidth"])
        if val is None:
            return {"verdict": NOT_DERIVABLE, "spec": None,
                    "reason": f"nutwidth={args['nutwidth']!r} is not a number"}
        spec["nutwidth"] = val
    if "thickness" in args:
        raw = args["thickness"].strip()
        val = _num(raw)
        spec["thickness"] = val if val is not None else raw.strip('"')
    return {"verdict": DERIVABLE, "spec": spec, "reason": ""}


# ---------------------------------------------------------------------------------------------
# rendering and comparison
# ---------------------------------------------------------------------------------------------
def _spec_key(fam: str, spec: dict) -> str:
    return hashlib.sha256(json.dumps([fam, spec], sort_keys=True).encode()).hexdigest()[:16]


def geometry_probe(stl: Path, attempts: int = 2) -> dict:
    """Measure in a child process: trimesh never gives memory back.

    Two attempts, because the child runs while node/WASM renders are also alive and a 3 GB box can
    kill it.  A probe that failed for lack of memory must not be recorded as "no geometry": that
    would turn an environment fact into a measurement — the exact failure mode this project keeps
    finding.  `probe_error` is carried instead, and `--recompute-geometry` can redo it from the STL.
    """
    import subprocess
    last = ""
    for _ in range(attempts):
        try:
            p = subprocess.run([sys.executable, str(HERE / "geom_probe.py"), str(stl)],
                               capture_output=True, text=True, timeout=300)
            if p.stdout.strip():
                return json.loads(p.stdout.strip().splitlines()[-1])
            last = (p.stderr or "").strip()[-200:]
        except Exception as exc:                          # noqa: BLE001
            last = str(exc)[:200]
    return {"geometry_verdict": "PROBE_FAILED", "closed": False, "probe_error": last}


def load_native_results(path: str | Path) -> dict[str, dict]:
    """Native (owner-side) render results, keyed by program id.  Only usable measurements are kept."""
    out: dict[str, dict] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("verdict") != "COMPILED":
            continue
        if rec.get("bbox_extents") is None or rec.get("volume_mm3") is None:
            continue
        out[rec["id"]] = rec
    return out


def native_geometry(rec: dict) -> dict:
    """A native result in the same shape `geometry_probe` returns, so one comparison judges both."""
    return {"n_faces": rec.get("n_faces"), "closed": bool(rec.get("mesh", {}).get("closed")
                                                          if rec.get("mesh") else False)
            or rec.get("open_edges") == 0,
            "open_edges": rec.get("open_edges"), "watertight": rec.get("watertight"),
            "bbox_extents": rec["bbox_extents"], "volume_mm3": rec["volume_mm3"],
            "n_bodies": rec.get("n_bodies"), "geometry_verdict": rec.get("geometry_verdict"),
            "toolchain": "native"}


def same_program(gold_code: str, asm_code: str) -> bool:
    """True when the assembler's program is the gold program, argument for argument.

    Used only where the local toolchain cannot render at all: if the two programs are the same call
    with the same arguments, a renderer that succeeds on gold succeeds identically on ours.  This is
    an identity argument, not a measurement, and it is reported separately from the matched count.
    """
    g_call, g_args = _code_args(gold_code)
    a_call, a_args = _code_args(asm_code)
    if not g_call or g_call != a_call or set(g_args) != set(a_args):
        return False
    for key in g_args:
        gv, av = g_args[key].strip().strip('"').lower(), a_args[key].strip().strip('"').lower()
        gn, an = _num(gv), _num(av)
        if gn is not None and an is not None:
            if abs(gn - an) > 1e-9:
                return False
        elif gv != av:
            return False
    return True


def stl_for(uid: str) -> Path:
    return R.WORK / "stl" / f"{uid}.stl"


def render_only(uid: str, code: str) -> dict:
    """Render, measure nothing.  Measuring is a separate, sequential phase (see `geometry_for`)."""
    meta = R.run_one(uid, code, "Manifold")
    if not meta.get("ok") or not meta.get("stl"):
        return {"rendered": False, "error_class": meta.get("error_class") or "RENDER_FAIL",
                "stderr": (meta.get("stderr") or "")[-400:], "wall_ms": meta.get("wall_ms")}
    return {"rendered": True, "error_class": None, "wall_ms": meta.get("wall_ms"),
            "stl": meta["stl"]}


_GEOM_MEMO: dict[str, dict] = {}


def geometry_for(stl: str | Path) -> dict:
    """Probe an STL at most once per run, caching the measurement in a sidecar file.

    The probe runs sequentially *after* all renders, and its result is cached next to the STL, so a
    resumed run measures nothing twice.  A `PROBE_FAILED` verdict is never cached and never treated
    as geometry: it is an environment failure, and recording it as 'no geometry' would turn it into
    a measurement.
    """
    key = str(stl)
    if key in _GEOM_MEMO:
        return _GEOM_MEMO[key]
    side = Path(stl).with_suffix(".geom.json")
    geo = None
    if side.exists():
        try:
            geo = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            geo = None
    if geo is None:
        geo = geometry_probe(Path(stl))
        if geo.get("geometry_verdict") != "PROBE_FAILED":
            try:
                side.write_text(json.dumps(geo), encoding="utf-8")
            except OSError:
                pass
    _GEOM_MEMO[key] = geo
    return geo


def render_code(uid: str, code: str) -> dict:
    """Render and measure (used by `calibrate`, where a dozen rows are done one at a time)."""
    out = render_only(uid, code)
    if out["rendered"]:
        out["geometry"] = geometry_for(out["stl"])
    return out


def compare(geo: dict, gold: dict) -> dict:
    """Geometry agreement, in the declared tolerances.  Deltas kept for every row.

    Closure is judged by `open_edges == 0`, not by trimesh's `is_watertight`: the corpus itself
    accepts a `mesh_only` row on closure, because an export welds coincident vertices and makes a
    good solid read as non-watertight (docs/EVALUATION.md §3).  Holding the assembler to a stricter
    standard than the gold rows it is compared with would make the ceiling a measurement of trimesh.
    """
    if geo and geo.get("geometry_verdict") == "PROBE_FAILED":
        return {"match": False, "kind": "PROBE_FAILED", "bbox": None, "volume": None,
                "probe_error": geo.get("probe_error")}
    # `measure_stl` only sets `geometry_verdict` when the mesh is *empty*; a good mesh carries none.
    # Reading its absence as "no geometry" is how a correct solid got recorded as unmeasurable.
    if not geo or geo.get("geometry_verdict") in ("LOAD_FAILED", "EMPTY_OBJECT") \
            or geo.get("n_faces") == 0:
        return {"match": False, "kind": "NO_GEOMETRY", "bbox": None, "volume": None}
    if not geo.get("closed"):
        return {"match": False, "kind": "NOT_CLOSED", "open_edges": geo.get("open_edges"),
                "bbox": None, "volume": None}
    gb = geo.get("bbox_extents") or [0, 0, 0]
    gv = geo.get("volume_mm3") or 0.0
    gb_ref = gold["bbox"]["extents"]
    gv_ref = gold["volume"]["mm3"]
    bbox_deltas = [abs(a - b) / b if b else None for a, b in zip(gb, gb_ref)]
    vol_delta = abs(gv - gv_ref) / gv_ref if gv_ref else None
    closed = bool(geo.get("closed"))
    ok = (closed and all(d is not None and d <= BBOX_TOL for d in bbox_deltas)
          and vol_delta is not None and vol_delta <= VOLUME_TOL)
    return {"match": bool(ok), "kind": "MATCH" if ok else "GEOMETRY_DIFF",
            "bbox": {"assembler": [round(x, 4) for x in gb], "gold": gb_ref,
                     "rel_delta_max": round(max(d for d in bbox_deltas if d is not None), 6)},
            "volume": {"assembler": round(gv, 4), "gold": gv_ref,
                       "rel_delta": round(vol_delta, 6) if vol_delta is not None else None},
            "geometry_verdict": geo.get("geometry_verdict"),
            "open_edges": geo.get("open_edges"), "watertight": geo.get("watertight"),
            "nonmanifold_edges": geo.get("nonmanifold_edges")}


# ---------------------------------------------------------------------------------------------
def wilson(k: int, n: int, z: float = 1.96) -> dict | None:
    if n == 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return {"p": round(p, 4), "lo": round(max(0.0, centre - half), 4),
            "hi": round(min(1.0, centre + half), 4), "k": k, "n": n}


def load_rows() -> list[dict]:
    rows = [json.loads(l) for l in (DATA / "dataset.jsonl").read_text(encoding="utf-8").splitlines()
            if l.strip()]
    return [r for r in rows if r["family"] in FAMILIES]


def derive_all(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        d = derive_spec(r)
        rec = {"id": r["id"], "family": r["family"], "split": r["splits"]["split"],
               "uid": r["groups"]["program_uid"], "language": r["language"],
               "warrant": r["validation"]["geometry_warrant"],
               "gold": {"bbox": r["validation"]["bbox"], "volume": r["validation"]["volume"]}}
        rec["derivation"] = {"verdict": d["verdict"], "reason": d["reason"]}
        if d["verdict"] == DERIVABLE:
            res = A.assemble(d["spec"])
            rec["spec"] = d["spec"]
            rec["spec_key"] = _spec_key(r["family"], d["spec"])
            rec["assembler"] = {"verdict": res["verdict"], "problems": res["problems"],
                                "code": res["code"], "expectations": res["expectations"]}
            rec["assembler"]["code_sha256"] = (hashlib.sha256(res["code"].encode()).hexdigest()[:16]
                                               if res["code"] else None)
        out.append(rec)
    return out


def run_render_pass(records: list[dict], workers: int = 2, reuse: bool = False) -> dict:
    """Render each unique assembler program once.

    With `reuse`, an STL left by an earlier run is kept only if the .scad beside it is byte-identical
    to the code we would emit now -- a stale artefact must never stand in for a re-emission.
    """
    unique: dict[str, dict] = {}
    for rec in records:
        a = rec.get("assembler") or {}
        if a.get("verdict") == A.EMITTED and rec["spec_key"] not in unique:
            unique[rec["spec_key"]] = {"code": a["code"], "family": rec["family"]}
    results: dict[str, dict] = {}
    todo = {}
    for key, payload in unique.items():
        uid = f"asm_{key}"
        if reuse:
            stl, src = stl_for(uid), R.WORK / "code" / f"{uid}.scad"
            if stl.exists() and src.exists() and src.read_text(encoding="utf-8") == payload["code"]:
                results[key] = {"rendered": True, "error_class": None, "stl": str(stl), "reused": True}
                continue
        todo[key] = payload
    if reuse:
        print(f"reusing {len(results)} of {len(unique)} unique programs; rendering {len(todo)}",
              file=sys.stderr)
    print(f"rendering {len(todo)} unique assembler programs ({len(records)} rows) "
          f"with {workers} workers", file=sys.stderr)

    def job(item):
        key, payload = item
        t0 = time.time()
        out = render_only(f"asm_{key}", payload["code"])
        out["seconds"] = round(time.time() - t0, 2)
        return key, out

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (key, out) in enumerate(pool.map(job, todo.items()), 1):
            results[key] = out
            if i % 50 == 0 or i == len(todo):
                ok = sum(1 for v in results.values() if v["rendered"])
                print(f"  {i}/{len(todo)} rendered ok={ok}", file=sys.stderr)
    return results


def summarise(records: list[dict]) -> dict:
    fams = sorted({r["family"] for r in records})
    summary = {"dataset": "v2.0.1", "families": {}, "tolerances": {"bbox_rel": BBOX_TOL,
                                                                    "volume_rel": VOLUME_TOL},
               "assembler": {"spec_version": A.SPEC_VERSION,
                             "emit_decimals": A.EMIT_DECIMALS,
                             "expect_decimals": A.EXPECT_DECIMALS}}
    for fam in fams:
        rs = [r for r in records if r["family"] == fam]
        by_derivation = Counter(r["derivation"]["verdict"] for r in rs)
        asm = Counter((r.get("assembler") or {}).get("verdict", "n/a") for r in rs)
        outcomes = Counter(r.get("outcome", "PENDING") for r in rs)
        judged = [r for r in rs if r.get("outcome") in ("MATCH", "GEOMETRY_DIFF", "RENDER_FAIL")]
        matched = sum(1 for r in rs if r.get("outcome") == "MATCH")
        rendered_ok = sum(1 for r in rs if r.get("outcome") in ("MATCH", "GEOMETRY_DIFF"))
        summary["families"][fam] = {
            "n": len(rs),
            "spec_derivable": by_derivation.get(DERIVABLE, 0),
            "multi_instance": by_derivation.get(MULTI_INSTANCE, 0),
            "derivable_rate": wilson(by_derivation.get(DERIVABLE, 0), len(rs)),
            "not_derivable": by_derivation.get(NOT_DERIVABLE, 0),
            "assembler": dict(asm),
            "render_attempted": len(judged),
            "render_ok": rendered_ok,
            "geometry_match": matched,
            # of the programs the toolchain actually produced: did the geometry agree?
            "match_of_rendered": wilson(matched, rendered_ok),
            "match_of_attempted": wilson(matched, len(judged)),
            # the two ceilings that matter: over every row of the family (what the architecture
            # reaches end-to-end) and over the rows a spec could be derived for (what it reaches
            # once extraction is perfect)
            "ceiling": wilson(matched, len(rs)),
            "ceiling_of_derivable": wilson(matched, by_derivation.get(DERIVABLE, 0)),
            # among the rows a spec was derived for, how many the pipeline could even render --
            # the gap between the two rates is the toolchain, not the architecture
            "render_ok_of_derivable": wilson(rendered_ok, by_derivation.get(DERIVABLE, 0)),
            "outcomes": dict(outcomes),
            # rows the local toolchain cannot render, but whose emitted program is *the gold
            # program* argument for argument: an identity, not a match
            "unrendered_equivalent": sum(1 for r in rs if r.get("equivalence", {}).get("same_program")),
            "ceiling_if_equivalent": wilson(matched + sum(1 for r in rs
                                                         if r.get("equivalence", {}).get("same_program")),
                                            len(rs)),
            "not_derivable_reasons": dict(Counter(
                r["derivation"]["reason"] for r in rs if r["derivation"]["verdict"] == NOT_DERIVABLE
            ).most_common(6)),
            "invalid_reasons": dict(Counter(
                p["code"] for r in rs for p in (r.get("assembler") or {}).get("problems", [])
            ).most_common(6)),
        }
    total = len(records)
    matched_total = sum(1 for r in records if r.get("outcome") == "MATCH")
    summary["total"] = {"n": total, "matched": matched_total,
                        "ceiling": wilson(matched_total, total)}
    return summary


def calibrate(records: list[dict], per_family: int = 6) -> dict:
    """Re-render gold programs and check the corpus's *recorded* geometry reproduces."""
    out = {}
    picks = []
    for fam in ("Gear", "Screw", "Nut"):
        rs = [r for r in records if r["family"] == fam]
        step = max(1, len(rs) // max(1, per_family))
        picks += rs[::step][:per_family]
    rows = {json.loads(l)["id"]: json.loads(l) for l in
            (DATA / "dataset.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    for rec in picks:
        row = rows[rec["id"]]
        t0 = time.time()
        res = render_code(f"gold_{rec['uid']}", row["code"])
        if not res["rendered"]:
            out[rec["id"]] = {"family": rec["family"], "rendered": False,
                              "error_class": res["error_class"]}
            continue
        cmp = compare(res["geometry"], rec["gold"])
        out[rec["id"]] = {"family": rec["family"], "rendered": True,
                          "agrees_with_recorded": bool(cmp["match"]),
                          "bbox_rel_delta_max": (cmp.get("bbox") or {}).get("rel_delta_max"),
                          "volume_rel_delta": (cmp.get("volume") or {}).get("rel_delta"),
                          "seconds": round(time.time() - t0, 1)}
    ok = sum(1 for v in out.values() if v.get("agrees_with_recorded"))
    return {"sampled": len(out), "agreed": ok, "rows": out}


def measure_refused(records: list[dict], workers: int = 2) -> dict:
    """Render the rows the *standards policy* refuses, and say whether they would have matched.

    A hex nut 6 mm wider than ISO 4032 and a gear bored until almost no rim is left are buildable
    solids; the assembler refuses them because the corpus calls itself a corpus of standard
    fasteners.  That is a policy, so it is measured rather than asserted: these rows are emitted
    under `policy="permissive"` and compared exactly like the others, and the result is reported
    separately and never added to the ceiling.
    """
    out: dict[str, dict] = {"policy": A.POLICY_PERMISSIVE, "note":
                            "refused rows measured, not part of the ceiling", "families": {}}
    todo: dict[str, str] = {}
    plans = []
    for rec in records:
        if rec.get("outcome") != A.INVALID:
            continue
        res = A.assemble(rec["spec"], policy=A.POLICY_PERMISSIVE)
        if res["verdict"] != A.EMITTED:
            continue
        uid = f"permissive_{rec['spec_key']}"
        todo[uid] = res["code"]
        plans.append((rec, uid))

    def job(item):
        uid, code = item
        return uid, render_only(uid, code)

    rendered: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for uid, res in pool.map(job, todo.items()):
            rendered[uid] = res

    for rec, uid in plans:
        fam = out["families"].setdefault(rec["family"], {"n": 0, "rendered": 0, "match": 0, "rows": []})
        fam["n"] += 1
        res = rendered.get(uid) or {}
        entry = {"id": rec["id"], "spec": rec["spec"], "policy_note":
                 [p["code"] for p in A.assemble(rec["spec"], policy=A.POLICY_PERMISSIVE)["notes"]]}
        if not res.get("rendered"):
            entry.update(outcome="RENDER_FAIL", error_class=res.get("error_class"))
        else:
            fam["rendered"] += 1
            cmp = compare(geometry_for(res["stl"]), rec["gold"])
            entry.update(outcome=cmp["kind"], comparison=cmp)
            if cmp["match"]:
                fam["match"] += 1
        fam["rows"].append(entry)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="derive and validate only, render nothing")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="cap rows per family (for a quick look)")
    ap.add_argument("--calibrate", type=int, default=0, metavar="N",
                    help="re-render N gold programs per family and check the recorded geometry")
    ap.add_argument("--outdir", default=str(OUT))
    ap.add_argument("--native-results", metavar="JSONL",
                    help="native render results (scripts/native_retest.py --programs ...) to judge the "
                         "programs the local WASM toolchain cannot render")
    ap.add_argument("--measure-refused", action="store_true",
                    help="also render the rows refused by *policy* (non-standard nut widths, "
                         "toothless gear rims) and report whether they would match; never folded "
                         "into the ceiling")
    ap.add_argument("--export-unrendered", metavar="JSONL",
                    help="write the programs whose render failed, for a native run on the owner's machine")
    ap.add_argument("--resume", "--recompute-geometry", action="store_true", dest="resume",
                    help="keep STLs a previous run left on disk (re-rendering only what changed), "
                         "re-measure everything, and re-derive specs from the dataset")
    args = ap.parse_args(argv)

    rows = load_rows()
    if args.limit:
        keep = []
        for fam in FAMILIES:
            keep += [r for r in rows if r["family"] == fam][:args.limit]
        rows = keep
    records = derive_all(rows)

    if args.dry_run:
        summary = summarise(records)
        Path(args.outdir).mkdir(parents=True, exist_ok=True)
        V.write_jsonl(Path(args.outdir) / "cases.jsonl", records)
        V.write_json(Path(args.outdir) / "summary.json", summary)
        for fam, s_ in summary["families"].items():
            print(f"{fam:<6} n={s_['n']:<5} derivable={s_['spec_derivable']:<5} "
                  f"multi_instance={s_['multi_instance']:<3} assembler={s_['assembler']}")
        return 0

    gold_code = {r["id"]: r["code"] for r in rows}
    native = load_native_results(args.native_results) if args.native_results else {}
    if args.native_results:
        print(f"native results: {len(native)} usable measurements from {args.native_results}",
              file=sys.stderr)
    rendered = run_render_pass(records, args.workers, reuse=args.resume)
    for rec in records:
        if rec["derivation"]["verdict"] != DERIVABLE:
            rec["outcome"] = rec["derivation"]["verdict"]
            continue
        a = rec.get("assembler") or {}
        if a.get("verdict") in (A.UNSUPPORTED, A.INVALID):
            rec["outcome"] = a["verdict"]
            continue
        res = rendered.get(rec["spec_key"], {"rendered": False, "error_class": "NOT_RENDERED"})
        rec["render"] = {k: v for k, v in res.items() if k != "geometry"}
        if not res["rendered"]:
            nat = native.get(f"asm_{rec['spec_key']}")
            if not nat:
                rec["outcome"] = "RENDER_FAIL"
                rec["equivalence"] = {"same_program": same_program(gold_code[rec["id"]],
                                                                   a["code"])}
                continue
            rec["render"] = {"rendered": True, "toolchain": "native", "wasm_error": res.get("error_class"),
                             "wall_ms": nat.get("wall_ms"), "openscad_build": nat.get("openscad_build")}
            geo = native_geometry(nat)
        else:
            rec["render"]["toolchain"] = "wasm"
            # measure after every render in the pass has finished, one STL at a time
            geo = geometry_for(res["stl"])
        cmp = compare(geo, rec["gold"])
        if cmp["kind"] == "PROBE_FAILED":
            rec["outcome"] = "PROBE_FAILED"
            rec["comparison"] = cmp
            continue
        rec["comparison"] = cmp
        rec["outcome"] = cmp["kind"]

    refused_report = measure_refused(records) if args.measure_refused else None
    if refused_report:
        V.write_json(Path(args.outdir) / "refused.json", refused_report)
        for fam, r in refused_report["families"].items():
            print(f"refused {fam}: n={r['n']} rendered={r['rendered']} match={r['match']}",
                  file=sys.stderr)

    if args.export_unrendered:
        seen, lines = set(), []
        for rec in records:
            if rec.get("outcome") == "RENDER_FAIL" and rec["spec_key"] not in seen:
                seen.add(rec["spec_key"])
                lines.append({"id": f"asm_{rec['spec_key']}", "id_kind": "uid",
                              "code": rec["assembler"]["code"]})
        path = Path(args.export_unrendered)
        path.parent.mkdir(parents=True, exist_ok=True)
        V.write_jsonl(path, lines)
        print(f"exported {len(lines)} unrendered programs to {path}", file=sys.stderr)

    summary = summarise(records)
    cal = calibrate(records, args.calibrate) if args.calibrate else None
    if cal:
        summary["calibration"] = {k: v for k, v in cal.items() if k != "rows"}
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    V.write_jsonl(outdir / "cases.jsonl", records)
    V.write_json(outdir / "summary.json", summary)
    if cal:
        V.write_json(outdir / "calibration.json", cal)
    print(json.dumps(summary["total"], indent=1))
    for fam, s_ in summary["families"].items():
        p = lambda w: w["p"] if w else None          # noqa: E731
        print(f"{fam:<6} n={s_['n']:<5} derivable={s_['spec_derivable']:<5} "
              f"multi={s_['multi_instance']:<3} emitted={s_['assembler'].get('EMITTED', 0):<5} "
              f"rendered={s_['render_ok']:<4} match={s_['geometry_match']:<4} "
              f"ceiling={p(s_['ceiling'])} of_derivable={p(s_['ceiling_of_derivable'])} "
              f"of_rendered={p(s_['match_of_rendered'])} "
              f"equiv={s_['unrendered_equivalent']} if_equiv={p(s_['ceiling_if_equivalent'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
