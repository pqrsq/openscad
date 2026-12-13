"""Native-CLI retest of the pending torx rows, on any OS, with the owner's own OpenSCAD.

WHY THIS EXISTS

    The WASM build of OpenSCAD crashes on all 354 torx attempts (audit/torx_probe.json).  A crash
    is not a verdict, so those rows sit in `pending_native.jsonl` instead of being called broken.
    The owner's smoke test (2026-12-12, Windows 11, OpenSCAD nightly 2026.12.12) then rendered
    main:0009 natively in 0.076 s: `manifold / NoError / Genus 0 / Vertices 1085 / Facets 2166`.
    Torx is not broken; the WASM build was.

    So the sweep has to run on a native binary, and it has to run on the machine that has one --
    a Windows box with OpenSCAD installed.  No WSL, no AppImage, no apt: `--openscad` may point at
    `C:\\Program Files\\OpenSCAD\\openscad.exe` and the script works.

WHAT A ROW MUST CARRY

    * its own toolchain identity: OpenSCAD version string, executable name, sha256 of the
      executable itself, BOSL2 commit and version, backend and render flags, host OS/python.
      A verdict without that cannot be compared with a pinned one, and `build.py` ignores it.
    * a kernel verdict **and** a mesh verdict.  `is_watertight` alone false-fails valid solids
      whose coincident vertices are welded on export (main:0009: closed, 24 non-manifold edges),
      and a PolySet top-level object yields no kernel verdict at all.  See scripts/v2/mesh_verdict.py.
    * a timeout that is a *different* verdict from a crash: TIMEOUT, CRASHED, COMPILE_ERROR,
      NO_OUTPUT and COMPILED are five distinct outcomes, and only COMPILED + a valid geometry can
      ever be a pass.

WHERE IT WRITES

    `build/native/` only (`--out`, default `build/native/native_results.jsonl`).  It refuses to
    write anywhere under `data/`: a published version is frozen, and feeding verdicts to a new
    version is an explicit step (`--ingest 2.0.1`, which refuses while that version is frozen).

USAGE

    # one row, to prove the toolchain works at all (this is what the owner already did by hand)
    python scripts/native_retest.py --smoke

    # the full 236-row sweep, 4 at a time
    python scripts/native_retest.py --jobs 4

    # explicit binary on Windows, and a longer per-program timeout
    python scripts/native_retest.py --openscad "C:/Program Files/OpenSCAD/openscad.exe" --timeout 600

    # once the sweep is done: write it into a new, unfrozen version directory for build.py
    python scripts/native_retest.py --ingest 2.0.1
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts" / "v2"))
import mesh_verdict as MV  # noqa: E402

SCRATCH = REPO / "build" / "native"
DEFAULT_OUT = SCRATCH / "native_results.jsonl"
DEFAULT_PENDING = REPO / "data" / "v2.0.0" / "pending_native.jsonl"
WASM_REFERENCE = {
    "openscad_version": "2025.01.19",
    "build": "openscad-wasm-prebuilt 1.2.0",
    "backend": "Manifold",
    "note": "the build that crashes on every torx program (audit/torx_probe.json); this is the "
            "reason a native verdict is needed at all",
}
# What a Windows OpenSCAD install looks like; checked in order, after PATH.
WINDOWS_CANDIDATES = (
    r"C:\Program Files\OpenSCAD\openscad.exe",
    r"C:\Program Files (x86)\OpenSCAD\openscad.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\OpenSCAD\openscad.exe"),
    os.path.expandvars(r"%PROGRAMFILES%\OpenSCAD\openscad.exe"),
)
POSIX_CANDIDATES = ("/usr/bin/openscad", "/usr/local/bin/openscad", "/Applications/OpenSCAD.app/Contents/MacOS/OpenSCAD")

CRASH_MARKERS = (
    "segmentation fault", "segfault", "assertion", "terminate called", "stack overflow",
    "aborted", "fatal error", "access violation", "stack smashing", "out of memory", "bad_alloc",
)


# ---------------------------------------------------------------------------------- toolchain --
def find_openscad(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).expanduser()
        if not p.exists():
            raise SystemExit(f"--openscad {p} does not exist")
        return p
    for name in ("openscad", "openscad.exe", "openscad.com"):
        found = shutil.which(name)
        if found:
            return Path(found)
    for cand in (WINDOWS_CANDIDATES if os.name == "nt" else POSIX_CANDIDATES):
        if cand and Path(cand).exists():
            return Path(cand)
    raise SystemExit(
        "no native OpenSCAD found.  Pass --openscad <path to openscad.exe>, or install OpenSCAD.\n"
        f"  looked on PATH, then: {', '.join(c for c in (WINDOWS_CANDIDATES if os.name == 'nt' else POSIX_CANDIDATES) if c)}"
    )


def sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def bosl2_pin() -> dict:
    """The BOSL2 pin the corpus was built against, read from the vendored copy (not from memory)."""
    out = {"version": None, "commit": None}
    ver = REPO / "third_party" / "BOSL2" / "version.scad"
    if ver.exists():
        m = re.search(r"BOSL_VERSION\s*=\s*\[(\d+),\s*(\d+),\s*(\d+)\]", ver.read_text(encoding="utf-8", errors="replace"))
        if m:
            out["version"] = ".".join(m.groups())
    pin = REPO / "scripts" / "v2" / "v2_lib.py"
    if pin.exists():
        m = re.search(r'BOSL2_COMMIT\s*=\s*"([0-9a-f]{40})"', pin.read_text(encoding="utf-8"))
        if m:
            out["commit"] = m.group(1)
    return out


def toolchain(openscad: Path, backend: str) -> dict:
    try:
        p = subprocess.run([str(openscad), "--version"], capture_output=True, text=True, timeout=60,
                           errors="replace")
        version = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()
        version = version[0].strip() if version else "unknown"
    except Exception as e:  # noqa: BLE001 - a broken --version is recorded, not fatal
        version = f"unknown ({type(e).__name__})"
    pin = bosl2_pin()
    digest = sha256_file(openscad)
    return {
        "openscad_version": version,
        "openscad_build": f"native-{version.replace(' ', '_')}+sha256:{digest[:12]}",
        "openscad_build_sha256": digest,
        "openscad_path": str(openscad),
        "openscad_kind": "native",
        "bosl2_commit": pin["commit"],
        "bosl2_version": pin["version"],
        "backend": backend,
        "flags": f"--backend {backend} -o <stl>; OPENSCADPATH=<repo>/third_party",
        "wasm_reference": WASM_REFERENCE,
        "host": {"os": platform.platform(), "python": platform.python_version()},
    }


# ------------------------------------------------------------------------------- isolation ----
def library_isolation(openscad: Path, tc: dict, timeout: int) -> dict:
    """Is a *user library directory* on the search path?  If yes, a verdict may depend on a file
    that is not in this repository -- e.g. the owner's pulley-generator.scad."""
    canary = SCRATCH / "canary" / "isolation_probe.scad"
    canary.parent.mkdir(parents=True, exist_ok=True)
    canary.write_text('include <pulley-generator.scad>\npulley3DP("MXL", 80, 10, 6);\n', encoding="utf-8")
    stl = canary.with_suffix(".stl")
    if stl.exists():
        stl.unlink()
    env = dict(os.environ, OPENSCADPATH=str(REPO / "third_party"))
    try:
        p = subprocess.run([str(openscad), "-o", str(stl), str(canary)], capture_output=True,
                           text=True, timeout=timeout, env=env, errors="replace")
        text = (p.stdout or "") + (p.stderr or "")
        leaked = stl.exists() and stl.stat().st_size > 0
        return {
            "openscadpath": env["OPENSCADPATH"],
            "user_library_leak": bool(leaked),
            "development_library_dir": "third_party (BOSL2 only)" if not leaked else "user libraries reachable",
            "canary_rc": p.returncode,
            "canary_detail": ("a library that is NOT in this repository resolved: verdicts are not "
                              "reproducible from the repo alone" if leaked else
                              "pulley-generator.scad did not resolve, so no user library was searched"),
            "canary_stderr_tail": text[-300:],
        }
    except subprocess.TimeoutExpired:
        return {"openscadpath": env["OPENSCADPATH"], "user_library_leak": None,
                "canary_detail": f"canary exceeded {timeout}s", "canary_rc": None}
    finally:
        for p_ in (canary, stl):
            try:
                p_.unlink()
            except OSError:
                pass


ABS_PATH = re.compile(r"(?:[A-Za-z]:[\\/][^\"'\n\r\t]*|/(?:home|Users|opt|usr/local|Applications)/[^\"'\n\r\t]*)")


def external_paths(text: str, limit: int = 5) -> list[str]:
    """Absolute paths mentioned by OpenSCAD that do not live inside this repository."""
    seen: list[str] = []
    for m in ABS_PATH.finditer(text or ""):
        p = m.group(0).strip().rstrip(".,;)")
        if str(REPO) in p or p.startswith(str(SCRATCH)):
            continue
        if p not in seen:
            seen.append(p)
        if len(seen) >= limit:
            break
    return seen


# ----------------------------------------------------------------------------------- render ---
def safe_name(record_id: str) -> str:
    """Windows-safe file stem: a record id like `main:0009` must not become an NTFS stream."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", record_id)


def run_row(row: dict, openscad: Path, tc: dict, backend: str, timeout: int, keep_stl: bool,
            isolation: dict) -> dict:
    rid = row["id"]
    src = SCRATCH / "src" / f"{safe_name(rid)}.scad"
    stl = SCRATCH / "stl" / f"{safe_name(rid)}.stl"
    src.parent.mkdir(parents=True, exist_ok=True)
    stl.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(row["code"], encoding="utf-8")
    if stl.exists():
        stl.unlink()

    env = dict(os.environ, OPENSCADPATH=str(REPO / "third_party"), LIBGL_ALWAYS_SOFTWARE="1")
    cmd = [str(openscad), "--backend", backend, "-o", str(stl), str(src)]
    t0 = time.time()
    verdict, error_class, timed_out, detail = None, None, False, ""
    rc = None
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                           errors="replace")
        rc = p.returncode
        wall = int((time.time() - t0) * 1000)
        text = (p.stdout or "") + "\n" + (p.stderr or "")
        low = text.lower()
        produced = stl.exists() and stl.stat().st_size > 0
        if p.returncode == 0 and produced:
            verdict, error_class = "COMPILED", None
        elif p.returncode == 0 and not produced:
            verdict, error_class, detail = "NO_OUTPUT", "NO_OUTPUT", "rc=0 but no STL was written"
        elif any(m in low for m in CRASH_MARKERS) or p.returncode < 0 or p.returncode >= 0xC0000000:
            verdict, error_class = "CRASHED", "TOOLCHAIN_CRASH"
            detail = f"rc={p.returncode}"
        else:
            verdict, error_class = "COMPILE_ERROR", "COMPILE_ERROR"
            detail = next((ln for ln in text.splitlines() if ln.startswith("ERROR")), "")[:300]
    except subprocess.TimeoutExpired:
        wall = int((time.time() - t0) * 1000)
        verdict, error_class, timed_out = "TIMEOUT", "TIMEOUT", True
        text = ""
        produced = False
        detail = f"exceeded {timeout}s (a timeout is not a crash and not a defect)"
    except OSError as e:
        wall = int((time.time() - t0) * 1000)
        verdict, error_class = "CRASHED", "LAUNCH_FAILED"
        text, produced, detail = "", False, f"{type(e).__name__}: {e}"

    kernel = MV.parse_kernel(text)
    mesh = MV.measure_stl(stl) if produced else {"geometry_verdict": "EMPTY_OBJECT", "n_faces": 0,
                                                 "open_edges": 0, "nonmanifold_edges": 0,
                                                 "watertight": False, "closed": False}
    classified = MV.classify(kernel, mesh) if verdict == "COMPILED" else {
        "geometry_verdict": None, "mesh_verdict": None, "kernel_verdict": kernel.get("raw_verdict"),
        "reason": detail}

    rec = {
        "id": rid,
        "verdict": verdict,
        "error_class": error_class,
        "detail": detail,
        "timeout_s": timeout,
        "timeout_hit": timed_out,
        "geometry_verdict": classified["geometry_verdict"],
        "mesh_verdict": classified["mesh_verdict"],
        "kernel_verdict": classified["kernel_verdict"],
        "geometry_reason": classified["reason"],
        **{k: tc[k] for k in ("openscad_version", "openscad_build", "openscad_build_sha256",
                              "openscad_path", "openscad_kind", "bosl2_commit", "bosl2_version",
                              "backend", "flags", "wasm_reference")},
        "rc": rc,
        "wall_ms": wall,
        "stl_bytes": stl.stat().st_size if produced else 0,
        "kernel": kernel,
        "mesh": mesh,
        "watertight": mesh.get("watertight"),
        "open_edges": mesh.get("open_edges"),
        "nonmanifold_edges": mesh.get("nonmanifold_edges"),
        "euler_number": mesh.get("euler_number"),
        "n_vertices": mesh.get("n_vertices"),
        "n_faces": mesh.get("n_faces"),
        "n_bodies": mesh.get("n_bodies"),
        "bbox_extents": mesh.get("bbox_extents"),
        "volume_mm3": mesh.get("volume_mm3"),
        "stderr_tail": (text or "")[-800:],
        "host": tc["host"],
        "isolation": {"user_library_leak": isolation.get("user_library_leak"),
                      "external_paths": external_paths(text)},
    }
    if not keep_stl and stl.exists():
        stl.unlink()
    return rec


# ------------------------------------------------------------------------------------- main ---
def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def refuse_frozen_target(path: Path) -> None:
    """Never write into data/: a published version is frozen, and `--ingest` is the only door."""
    try:
        path.relative_to(REPO / "data")
    except ValueError:
        return
    raise SystemExit(f"refusing to write {path}: data/ holds published versions. Write to "
                     f"build/native/ and use --ingest <version> instead.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--openscad", help="path to the native openscad binary (Windows: openscad.exe)")
    ap.add_argument("--pending", default=str(DEFAULT_PENDING), help="rows awaiting a native verdict")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--jobs", type=int, default=1, help="parallel renders (default 1: timings stay comparable)")
    ap.add_argument("--timeout", type=int, default=300, help="per-program wall-clock timeout, seconds")
    ap.add_argument("--backend", default="Manifold", choices=["Manifold", "CGAL"])
    ap.add_argument("--smoke", action="store_true", help="render one row and stop (toolchain check)")
    ap.add_argument("--only", action="append", default=[], help="restrict to these record ids")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true", default=True, help="skip ids already in --out")
    ap.add_argument("--fresh", action="store_true", help="ignore existing --out (do not resume)")
    ap.add_argument("--keep-stl", action="store_true")
    ap.add_argument("--allow-user-libraries", action="store_true",
                    help="continue even though a user library directory is on the search path")
    ap.add_argument("--ingest", metavar="VERSION",
                    help="after the run, copy the results into data/v<VERSION>/native_results.jsonl "
                         "(refused when that version is frozen)")
    args = ap.parse_args()

    out = Path(args.out).expanduser().resolve()
    refuse_frozen_target(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH.mkdir(parents=True, exist_ok=True)

    pending = load_jsonl(Path(args.pending))
    if args.only:
        want = set(args.only)
        pending = [r for r in pending if r["id"] in want]
        missing = want - {r["id"] for r in pending}
        if missing:
            raise SystemExit(f"not in {args.pending}: {sorted(missing)}")
    if args.limit:
        pending = pending[: args.limit]
    if args.smoke:
        pending = pending[:1]

    done: set[str] = set()
    if args.resume and not args.fresh and out.exists():
        for row in load_jsonl(out):
            if row.get("verdict") != "TIMEOUT":       # a timeout is worth retrying with more time
                done.add(row["id"])
    todo = [r for r in pending if r["id"] not in done]
    if not todo:
        print(f"nothing to do: {len(pending)} selected, {len(done)} already have a verdict in {out.name}")
        return

    openscad = find_openscad(args.openscad)
    tc = toolchain(openscad, args.backend)
    print(f"openscad : {tc['openscad_version']}")
    print(f"binary   : {tc['openscad_path']}  sha256 {tc['openscad_build_sha256'][:16]}…")
    print(f"bosl2    : {tc['bosl2_commit']} ({tc['bosl2_version']})")
    print(f"backend  : {args.backend}   timeout {args.timeout}s   jobs {args.jobs}")
    print(f"pending  : {len(todo)}/{len(pending)} rows   ->  {out}")

    isolation = library_isolation(openscad, tc, min(args.timeout, 120))
    print(f"isolation: OPENSCADPATH={isolation['openscadpath']}")
    if isolation.get("user_library_leak"):
        print("!! a USER LIBRARY DIRECTORY is on the search path: a model that includes a library "
              "not vendored here can compile on this machine and not on yours.\n"
              "   The pulley rows are quarantined for exactly this reason; findings are recorded in "
              "every row under `isolation`.\n"
              "   Re-run with --allow-user-libraries to continue anyway.", file=sys.stderr)
        if not args.allow_user_libraries:
            raise SystemExit("refusing to sweep with user libraries reachable (see above)")
    print(f"           {isolation['canary_detail']}")

    results: list[dict] = []
    t0 = time.time()
    mode = "a" if (args.resume and out.exists()) else "w"
    with open(out, mode, encoding="utf-8") as fh:
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            futs = {ex.submit(run_row, r, openscad, tc, args.backend, args.timeout, args.keep_stl,
                              isolation): r["id"] for r in todo}
            for i, fut in enumerate(as_completed(futs), 1):
                rec = fut.result()
                results.append(rec)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                flag = "PASS" if (rec["verdict"] == "COMPILED" and _is_pass(rec)) else "    "
                print(f"  [{i}/{len(todo)}] {flag} {rec['id']:<14} {rec['verdict']:<13} "
                      f"{str(rec['geometry_verdict']):<20} {rec['wall_ms']:>7} ms", flush=True)

    passed = [r for r in results if r["verdict"] == "COMPILED" and _is_pass(r)]
    counts: dict[str, int] = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    by_geo: dict[str, int] = {}
    for r in results:
        by_geo[str(r["geometry_verdict"])] = by_geo.get(str(r["geometry_verdict"]), 0) + 1
    print()
    print(f"verdicts       : {counts}")
    print(f"geometry       : {by_geo}")
    print(f"admissible     : {len(passed)}/{len(results)}  ({int(time.time() - t0)}s total)")
    print(f"results        : {out}")
    print("next           : build.py consumes this via data/v<VER>/native_results.jsonl; publish with "
          f"--ingest <version> once a version is not frozen.")

    if args.ingest:
        target_dir = REPO / "data" / f"v{args.ingest}"
        manifest = target_dir / "manifest.sha256"
        if manifest.exists():
            raise SystemExit(f"data/v{args.ingest}/ is frozen (manifest.sha256 exists): bump the "
                             f"version instead of writing verdicts into it")
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / "native_results.jsonl"
        shutil.copyfile(out, target)
        print(f"ingested -> {target.relative_to(REPO)}  ({len(results)} rows this run)")

    if args.smoke:
        r = results[0]
        ok = r["verdict"] == "COMPILED" and _is_pass(r)
        print(f"\nSMOKE {'PASS' if ok else 'FAIL'}: {r['id']} "
              f"kernel={r['kernel'].get('kernel')} status={r['kernel'].get('status')} "
              f"genus={r['kernel'].get('genus')} vertices={r['kernel'].get('vertices')} "
              f"facets={r['kernel'].get('facets')} open_edges={r.get('open_edges')} "
              f"nonmanifold_edges={r.get('nonmanifold_edges')} watertight={r.get('watertight')}")
        sys.exit(0 if ok else 1)


def _is_pass(rec: dict) -> bool:
    return rec.get("geometry_verdict") == "VALID"


if __name__ == "__main__":
    main()
