"""Evaluation harness v2 -- compile, geometry, degenerate-object detection, param checks, domain lint.

Why this file exists
--------------------
The old harness (`versions/last-versions/v1.3.0-dead/.../evaluate.py`) decided PASS/FAIL by string
matching, which is why `nut_001` scored a pass while being answered with a `screw(...)`
(audit/eval_gaps.md).  String matching survives here only as a *smoke test* (`--smoke`), never as
a verdict.

A generation is accepted only if all of these hold:
  1. it compiles on the pinned toolchain (native or WASM, recorded per verdict);
  2. the resulting solid is non-empty, non-degenerate and watertight under the declared backend;
  3. every analytic parameter check that applies to its family passes (tolerances: EVALUATION.md);
  4. every fastener spec it names exists in the pinned BOSL2 fastener database (domain lint);
  5. it does not trip the "empty object" assertion path that the v1.3 harness could not see.

Modes
  --gold                    evaluate the dataset's own answers (calibration: must be 100 %)
  --generations FILE.jsonl  evaluate {"id": ..., "code": ...} rows (model output)
  --fixtures                evaluate the known-defect programs (must all be REJECTED)

Usage:
  python scripts/eval/harness.py --gold [--limit N]
  python scripts/eval/harness.py --generations out/sample.jsonl
  python scripts/eval/harness.py --fixtures
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/v2"))
sys.path.insert(0, str(REPO / "audit/scripts"))
import v2_lib as V            # noqa: E402
import render as R            # noqa: E402  (single rendering implementation, reused)
import validate as VAL        # noqa: E402  (single set of analytic tolerances, reused)

sys.path.insert(0, str(REPO / "scripts"))
try:                     # one list of candidate paths for every renderer in this repository
    import native_retest as NR

    WINDOWS_CANDIDATES = NR.WINDOWS_CANDIDATES
    POSIX_CANDIDATES = NR.POSIX_CANDIDATES
except Exception:        # noqa: BLE001 - the harness must not depend on the retest runner
    WINDOWS_CANDIDATES = ("C:/Program Files/OpenSCAD (Nightly)/openscad.com",)
    POSIX_CANDIDATES = ("/usr/bin/openscad",)

DATA = V.DATA
BOSL2_DIR = REPO / "third_party/BOSL2"

# --- renderer resolution ---------------------------------------------------------------------
# The harness used to assume a node/WASM renderer that only existed in the Linux audit sandbox, so
# on Windows every render failed and the failure surfaced as COMPILE_ERROR -- a verdict about the
# *model*, awarded to the toolchain's absence.  Renderers are now resolved explicitly, and no
# renderer means UNTESTABLE_TOOLING, never REJECT.
UNTESTABLE = "UNTESTABLE_TOOLING"


def _version_of(path: Path) -> str:
    try:
        p = subprocess.run([str(path), "--version"], capture_output=True, text=True, timeout=60)
        return (p.stdout or "").strip().splitlines()[0] if p.stdout.strip() else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _version_tuple(text: str) -> tuple[int, ...]:
    m = re.search(r"(\d{4})\.(\d{1,2})(?:\.(\d{1,2}))?", text or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else (0, 0, 0)


SELF_TEST_CODE = "cube([10,20,30]);"


def _run_cli(binary: Path, code: str, backend: str, workdir: Path, timeout: int = 180) -> dict:
    """The one CLI contract: `openscad --backend <b> -o <stl> <scad>`."""
    (workdir / "code").mkdir(parents=True, exist_ok=True)
    (workdir / "stl").mkdir(parents=True, exist_ok=True)
    src = workdir / "code" / f"{V.uid_of(code)}.scad"
    stl = workdir / "stl" / f"{V.uid_of(code)}.stl"
    src.write_bytes(code.encode("utf-8"))
    stl.unlink(missing_ok=True)
    t0 = time.time()
    try:
        p = subprocess.run([str(binary), "--backend", backend, "-o", str(stl), str(src)],
                           capture_output=True, text=True, timeout=timeout)
        rc, out = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        rc, out = -1, "subprocess exceeded the render timeout"
    except OSError as exc:
        # PATH can hold a file named `openscad` that is not executable on this OS (WinError 193 is
        # what a non-PE file produces).  It is a rejected candidate, never a crash of resolution.
        return {"returncode": None, "output": f"not executable: {exc}", "facets": 0, "stl": stl,
                "wall_ms": 0, "not_executable": True}
    facets = 0
    if stl.exists():
        try:
            facets = stl.read_text(encoding="utf-8", errors="replace").count("facet normal")
        except OSError:
            facets = 0
    return {"returncode": rc, "output": out[:2000], "facets": facets, "stl": stl,
            "wall_ms": int((time.time() - t0) * 1000)}


def _probe(binary: Path, workdir: Path) -> dict:
    """Version + a one-cube self-test.

    A binary that exists but cannot render `cube()` must not be trusted with verdicts: on Windows the
    GUI `openscad.exe` returns immediately for a console caller and writes no STL, and an older
    install cannot run the pinned BOSL2.  Both would otherwise surface as EMPTY_OBJECT -- a
    judgement about the model, awarded by a broken toolchain.
    """
    version = _version_of(binary)
    r = _run_cli(binary, SELF_TEST_CODE, "Manifold", workdir / "selftest")
    ok = r["facets"] > 0 and not r.get("not_executable")
    if r.get("not_executable"):
        why = "not executable on this OS"
    elif ok:
        why = f"ok ({r['facets']} facets)"
    else:
        why = f"FAILED (no geometry: rc={r['returncode']})"
    return {"path": str(binary), "version": version, "version_tuple": _version_tuple(version),
            "self_test": ok, "stub": "stub" in version.lower(),
            "detail": f"{version or 'unknown version'}, self-test {why}"}


def _candidates(roots: list[Path] | None = None) -> list[Path]:
    """Where to look for an OpenSCAD binary.

    `roots` restricts the search to explicit directories (used by tests: a developer's machine really
    does have OpenSCAD installed, so a test that only manipulates PATH cannot isolate itself).
    """
    if roots is not None:
        out: list[Path] = []
        for d in roots:
            for name in ("openscad", "openscad.exe", "openscad.com"):
                cand = Path(d) / name
                if cand.exists():
                    out.append(cand)
        return out
    out: list[Path] = []
    # every PATH match, not just the first: `which` stops at the oldest install, which is exactly how
    # a 2021 toolchain ended up adjudicating a BOSL2 2.0.791 corpus
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d:
            continue
        for name in ("openscad", "openscad.exe", "openscad.com"):
            cand = Path(d) / name
            if cand.exists():
                out.append(cand)
    pats = ([r"C:\Program Files*\OpenSCAD*\openscad.com", r"C:\Program Files*\OpenSCAD*\openscad.exe"]
            if os.name == "nt" else list(POSIX_CANDIDATES))
    for pat in pats:
        out.extend(sorted(Path(p) for p in glob.glob(pat)))
    for c in (WINDOWS_CANDIDATES if os.name == "nt" else POSIX_CANDIDATES):
        if c and Path(c).exists():
            out.append(Path(c))
    seen, uniq = set(), []
    for p in out:
        key = str(p).lower() if os.name == "nt" else str(p)
        if key not in seen and p.exists():
            seen.add(key)
            uniq.append(p)
    return uniq


def renderer_status(explicit: str | None = None, workdir: Path | None = None, verbose: bool = True,
                    roots: list[Path] | None = None) -> dict:
    """{'kind': 'native'|'wasm'|'none', 'path', 'version', 'stub', 'detail', 'rejected'}

    Picks the **newest working** binary: an old install earlier on disk must not win by being found
    first.  Every choice is logged, because the toolchain is part of the verdict.
    """
    work = workdir or (R.WORK / "_renderer_probe")
    cand = explicit or os.environ.get("OSCAD_BIN")
    if cand:
        p = Path(cand).expanduser()
        if not p.exists():
            raise SystemExit(f"--openscad/OSCAD_BIN {p} does not exist")
        pr = _probe(p, work)
        if verbose:
            print(f"renderer: explicit {pr['path']} -- {pr['detail']}", file=sys.stderr)
        return {"kind": "native", "path": pr["path"], "version": pr["version"],
                "stub": pr["stub"], "detail": pr["detail"], "rejected": [],
                "self_test": pr["self_test"]}
    probes = [_probe(c, work) for c in _candidates(roots)]
    usable = [p for p in probes if p["self_test"]]
    if usable:
        # newest wins; at equal versions prefer openscad.com (the console wrapper -- .exe is the GUI
        # binary and on Windows does not block a console caller)
        best = max(usable, key=lambda p: (p["version_tuple"], p["path"].lower().endswith(".com")))
        if verbose:
            print(f"renderer: {best['path']} -- {best['detail']}", file=sys.stderr)
            for other in probes:
                if other is not best:
                    why = "self-test failed" if not other["self_test"] else "older"
                    print(f"  not used: {other['path']} ({other['version'] or 'unknown'}: {why})", file=sys.stderr)
        return {"kind": "native", "path": best["path"], "version": best["version"], "stub": best["stub"],
                "detail": best["detail"], "self_test": True,
                "rejected": [p for p in probes if p is not best]}
    wasm = Path(os.environ.get("OSCAD_WASM_DIR", "/tmp/oscadwb/package"))
    if shutil.which("node") and wasm.exists():
        return {"kind": "wasm", "path": str(wasm), "version": "wasm", "stub": False, "self_test": True,
                "detail": f"node + WASM build at {wasm}", "rejected": probes}
    detail = "no OpenSCAD found: pass --openscad <path> or set OSCAD_BIN"
    if probes:
        detail = ("no *usable* OpenSCAD: " + "; ".join(f"{p['path']} ({p['detail']})" for p in probes))
    return {"kind": "none", "path": None, "version": None, "stub": False, "self_test": False,
            "detail": detail, "rejected": probes}


RENDERER = renderer_status()
EPS_VOLUME = 1e-6
EPS_EXTENT = 1e-6
MAX_EXTENT = 5000.0


def supported_specs() -> dict[str, dict]:
    """Fastener specs the pinned BOSL2 actually accepts, established by *compiling* a probe.

    Source scanning cannot answer this: BOSL2 builds its metric tables programmatically and
    contains no "M4" literal anywhere in its .scad sources, so a grep-based lint reported M4 as
    unknown (a false positive the gold calibration caught at once).  The probe lives in
    data/v2.0.0/cache/spec_probe.json and is regenerated by scripts/v2/spec_probe.py.
    """
    path = V.cache_file("spec_probe.json")
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


SPECS = supported_specs()


def run_render(uid: str, code: str, backend: str) -> dict:
    """Render through whichever renderer exists; say UNTESTABLE when none does.

    The returned dict always carries `renderer`; when the toolchain is missing it carries
    `tooling_unavailable` and *no verdict about the model*, so nothing downstream can turn an
    environment problem into a rejection.
    """
    kind = RENDERER["kind"]
    if kind == "native" and not RENDERER.get("self_test", True):
        return {"ok": False, "tooling_unavailable": True, "error_class": UNTESTABLE,
                "stderr": f"resolved binary failed its self-test: {RENDERER['detail']}",
                "stl": None, "wall_ms": 0, "renderer": "native", "backend_requested": backend}
    if kind == "none":
        return {"ok": False, "tooling_unavailable": True, "error_class": UNTESTABLE,
                "stderr": RENDERER["detail"], "stl": None, "wall_ms": 0,
                "renderer": "none", "backend_requested": backend}
    if kind == "wasm":
        meta = R.run_one(uid, code, backend)
        meta["renderer"] = "wasm"
        if not meta.get("ok") and (meta.get("error_class") in ("NO_OUTPUT", "ENOENT")
                                   or "cannot find module" in (meta.get("stderr") or "").lower()):
            meta["tooling_unavailable"] = True
        return meta
    meta = _render_native(uid, code, backend)
    meta["renderer"] = "native"
    return meta


def _render_native(uid: str, code: str, backend: str) -> dict:
    """Render one program with the resolved binary (see _run_cli for the contract)."""
    r = _run_cli(Path(RENDERER["path"]), code, backend, R.WORK,
                 timeout=int(os.environ.get("RENDER_TIMEOUT", "180")))
    rc, stderr, facets, stl = r["returncode"], r["output"], r["facets"], r["stl"]
    meta: dict = {"backend_requested": backend, "wall_ms": r["wall_ms"],
                  "stderr": stderr[:2000], "returncode": rc}
    low = stderr.lower()
    empty = ("top level object is empty" in low) or facets == 0
    meta["facets"] = facets
    if empty:
        meta.update({"ok": False, "empty_object": True, "error_class": "EMPTY_OBJECT", "stl": None})
    elif rc != 0:
        meta.update({"ok": False, "error_class": "COMPILE_ERROR", "stl": None})
    else:
        meta.update({"ok": True, "error_class": None, "stl": str(stl)})
    if rc != 0 and ("can't open include file" in low or "can't open library" in low):
        meta["error_class"] = "includes_missing"      # named cause, not a broken model
    return meta


def lint_domain(code: str) -> list[dict]:
    out = []
    for m in re.finditer(r'spec\s*=\s*"([^"]+)"', code):
        spec = m.group(1)
        base = spec.split("x")[0]
        probe = SPECS.get(base)
        if probe is None:
            out.append({"check": "bosl2_spec_exists", "status": "SKIP", "expected": "probe exists",
                        "actual": spec, "tolerance": None,
                        "note": "spec never probed; run scripts/v2/spec_probe.py"})
        elif probe["screw"]["ok"] or probe["nut"]["ok"]:
            out.append({"check": "bosl2_spec_exists", "status": "PASS", "expected": "BOSL2 accepts it",
                        "actual": spec, "tolerance": None, "note": "verified by compiling a probe"})
        else:
            out.append({"check": "bosl2_spec_exists", "status": "FAIL", "expected": "BOSL2 accepts it",
                        "actual": spec, "tolerance": None, "note": "probe failed to produce geometry"})
    return out


def classify(meta: dict, geo: dict, checks: list[dict]) -> tuple[str, str]:
    """(verdict, reason).  Order matters: the first failure wins."""
    if meta.get("tooling_unavailable"):
        # a part that was never rendered has no verdict; blaming the model for a missing binary is
        # how the Windows run reported seven good programs as COMPILE_ERROR
        return "UNTESTABLE", UNTESTABLE
    if not meta.get("ok"):
        err = (meta.get("error_class") or "")
        stderr = (meta.get("stderr") or "").lower()
        # OpenSCAD treats an unresolvable include as a warning while compiling; the failure only
        # shows up when the missing module is used, and then the object is usually empty too.
        # The *cause* is the missing library, so it is named first -- otherwise every pulley row
        # would be reported as a broken model.
        if ("includes_missing" in err.lower() or "can't open include file" in stderr
                or "can't open library" in stderr
                or ("unknown module" in stderr and not stderr.strip().endswith("no geometry"))):
            return "REJECT", "MISSING_LIBRARY"
        if err in ("WASM_CRASH", "TOOLING_CRASH"):
            return "REJECT", "TOOLCHAIN_CRASH"
        if "top level object is empty" in stderr or meta.get("empty_object"):
            return "REJECT", "EMPTY_OBJECT"
        return "REJECT", "COMPILE_ERROR"
    if not geo or geo.get("geometry_verdict") in (None, "LOAD_FAILED"):
        return "REJECT", "NO_GEOMETRY"
    ext = geo.get("bbox_extents") or [0, 0, 0]
    if geo.get("geometry_verdict") == "EMPTY" or not geo.get("n_vertices"):
        return "REJECT", "EMPTY_OBJECT"
    if geo.get("volume_mm3", 0) <= EPS_VOLUME:
        return "REJECT", "ZERO_VOLUME"
    if min(ext) <= EPS_EXTENT:
        return "REJECT", "DEGENERATE_BBOX"
    if max(ext) > MAX_EXTENT:
        return "REJECT", "OUT_OF_SCALE"
    if geo.get("geometry_verdict") != "VALID":
        return "REJECT", geo.get("geometry_verdict") or "INVALID_GEOMETRY"
    if any(c["status"] == "FAIL" for c in checks):
        return "REJECT", "CHECK_FAILED"
    return "PASS", "OK"


def evaluate_one(row_id: str, code: str, backend: str = "Manifold", family: str | None = None,
                 params: dict | None = None) -> dict:
    meta = run_render(V.uid_of(code), code, backend)
    stl = Path(meta["stl"]) if meta.get("stl") else None
    geo = R.geometry_proc(stl) if stl and stl.exists() else {}
    checks = lint_domain(code)
    if family and params is not None and geo:
        pseudo = {"family": family, "params": params, "code": code,
                  "validation": {"bbox": {"extents": geo.get("bbox_extents") or [0, 0, 0]},
                                 "volume": {"mm3": geo.get("volume_mm3") or 0}}}
        checks += VAL.param_checks(pseudo)
    verdict, reason = classify(meta, geo, checks)
    return {"id": row_id, "verdict": verdict, "reason": reason, "backend": backend,
            "renderer": meta.get("renderer"),
            "compile_ok": bool(meta.get("ok")), "geometry": geo.get("geometry_verdict"),
            "volume_mm3": geo.get("volume_mm3"), "bbox": geo.get("bbox_extents"),
            "checks": checks,
            # wall-clock time and the render-time line inside stderr are the only non-deterministic
            # parts of a verdict.  They are dropped here so that a committed report is a *fact*
            # about the corpus (re-running `make eval` reproduces it byte for byte) instead of a
            # fact about this machine on this afternoon.
            "stderr_tail": _canonical_stderr((meta.get("stderr") or "")[-300:])}


def _canonical_stderr(tail: str) -> str:
    tail = re.sub(r"Total rendering time: \d+:\d+:\d+\.\d+", "Total rendering time: <elapsed>", tail)
    return re.sub(r"\d+ ms", "<ms>", tail)


def smoke_string_match(prompt: str, code: str) -> dict:
    """The v1.3 approach, kept as a *smoke test only*: does the code contain the tokens the prompt
    names?  Diagnostic signal, never a verdict -- `nut_001` passes this and is still wrong."""
    tokens = set(re.findall(r"[A-Za-z_]{3,}", prompt.lower())) | set(re.findall(r"M\d+", code))
    code_l = code.lower()
    hit = sum(1 for t in tokens if t in code_l)
    return {"tokens": len(tokens), "hit": hit, "agreement": round(hit / len(tokens), 3) if tokens else None}


def summarize(results: list[dict], label: str) -> dict:
    n = len(results)
    passed = sum(1 for r in results if r["verdict"] == "PASS")
    untestable = sum(1 for r in results if r["verdict"] == "UNTESTABLE")
    reasons = Counter(r["reason"] for r in results if r["verdict"] not in ("PASS", "UNTESTABLE"))
    testable = n - untestable
    return {"label": label, "n": n, "pass": passed,
            "untestable": untestable,
            # the rate is over what was actually rendered: a rate computed over parts that were
            # never rendered is the vacuous pass this project keeps having to remove
            "rate": round(passed / testable, 4) if testable else None,
            "renderer": dict(RENDERER),
            "reject_reasons": dict(reasons.most_common()),
            "by_backend": dict(Counter(r["backend"] for r in results)),
            "failures": [{"id": r["id"], "reason": r["reason"]} for r in results if r["verdict"] != "PASS"][:20]}


def main() -> None:
    global RENDERER
    args = sys.argv[1:]
    if "--renderer" in args:
        if "--openscad" in args:
            RENDERER = renderer_status(args[args.index("--openscad") + 1])
        print(json.dumps(RENDERER, indent=2, ensure_ascii=False))
        sys.exit(0 if RENDERER["kind"] != "none" else 3)
    if "--openscad" in args:
        RENDERER = renderer_status(args[args.index("--openscad") + 1])
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 0
    backend = "CGAL" if "--cgal" in args else "Manifold"
    rows = V.load_jsonl(DATA / "dataset.jsonl")
    results: list[dict] = []
    label = "unknown"

    if "--smoke" in args:
        label = "smoke_string_match"
        for r in rows[: limit or len(rows)]:
            sm = smoke_string_match(r["prompt"], r["code"])
            results.append({"id": r["id"], "verdict": "SMOKE", "reason": "ok" if (sm["agreement"] or 0) >= 0.5 else "low_overlap",
                            "backend": "-", "checks": [], **sm})
        summary = summarize(results, label)
        summary["note"] = "diagnostic only: token overlap between prompt and code, no compile, no verdict"
        summary["median_agreement"] = sorted(r["agreement"] for r in results)[len(results) // 2] if results else None
    elif "--fixtures" in args:
        label = "negative_fixtures"
        q = [r for r in V.load_jsonl(DATA / "quarantine.jsonl")
             if r["exclusion"]["reason"] == "DEFECT_UNSUPPORTED_SPEC"]
        rows = q[:limit or len(q)]
        for r in rows:
            res = evaluate_one(r["id"], r["code"], backend, r["family"], None)
            results.append(res)
            print(f"  fixture {r['id']:14} -> {res['verdict']}/{res['reason']}", flush=True)
        summary = summarize(results, label)
        summary["expected"] = "all REJECTED (these programs are the v2.0.0 defect fixtures)"
        summary["all_rejected"] = summary["pass"] == 0
    elif "--generations" in args:
        path = Path(args[args.index("--generations") + 1])
        gens = V.load_jsonl(path)[: limit or None]
        label = f"generations:{path.name}"
        meta_by_id = {r["id"]: r for r in rows}
        for g in gens:
            ref = meta_by_id.get(g["id"], {})
            res = evaluate_one(g["id"], g["code"], backend, ref.get("family"), ref.get("params"))
            results.append(res)
            print(f"  {g['id']:14} -> {res['verdict']}/{res['reason']}", flush=True)
        summary = summarize(results, label)
    else:
        label = "gold_calibration"
        rows = rows[: limit or None]
        for r in rows:
            res = evaluate_one(r["id"], r["code"],
                               "CGAL" if r["validation"]["backend"] == "cgal" else "Manifold",
                               r["family"], r["params"])
            results.append(res)
            if len(results) % 25 == 0:
                print(f"  {len(results)}/{len(rows)} evaluated", flush=True)
        summary = summarize(results, label)
        summary["expected"] = "100 % PASS -- the gold answers are, by construction, the corpus"

    summary["backend_policy"] = ("verdicts recorded per row; CGAL is used when the row's declared "
                                 "backend is cgal, otherwise Manifold")
    # reports are committed artifacts, and a frozen version may not be rewritten: when the version
    # carries a committed manifest the reports go to build/eval/v<VER>/ instead (same bytes, no
    # dirty tree).  Publishing them again is a version bump, not an edit.
    frozen = V.is_frozen()
    out_dir = (REPO / "build" / "eval" / f"v{V.VERSION}") if frozen else DATA
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"eval_report_{label.split(':')[0]}.json"
    V.write_json(out, {"summary": summary, "results": results}, indent=2)
    idx_path = (DATA / "eval_summary.json") if not frozen else (out_dir / "eval_summary.json")
    idx = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {}
    idx[label.split(":")[0]] = {k: summary.get(k) for k in ("label", "n", "pass", "rate", "untestable",
                                                            "reject_reasons", "all_rejected", "expected")}
    idx[label.split(":")[0]]["renderer"] = summary.get("renderer")
    V.write_json(idx_path, idx, indent=2)
    print(f"renderer: {RENDERER['kind']} -- {RENDERER['detail']}")
    if RENDERER["kind"] == "none" and "--smoke" not in args:
        print("RENDERER UNAVAILABLE: every result is UNTESTABLE_TOOLING.  Pass "
              "--openscad <path to openscad.exe> or set OSCAD_BIN.", file=sys.stderr)
        sys.exit(2)
    print(f"report -> {out.relative_to(REPO)}")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    ok = (summary.get("all_rejected") if label == "negative_fixtures"
          else summary["pass"] == summary["n"])
    if not ok:
        print("\nHARNESS CALIBRATION FAILED", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
