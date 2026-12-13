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
# Where published versions live.  Overridable so the ingest path can be tested without writing into
# the real data/ directory; the default is the repository's own data/.
DATA_ROOT = Path(os.environ.get("V2_DATA_ROOT", str(REPO / "data")))
DEFAULT_OUT = SCRATCH / "native_results.jsonl"          # torx (pending rows, keyed by record id)
DEFAULT_PROGRAM_OUT = SCRATCH / "program_results.jsonl"  # any other program sweep (keyed by uid)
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


# --------------------------------------------------------------- program lists (uid space) ---
UID = re.compile(r"^[0-9a-f]{16}$")


def code_by_uid() -> dict[str, dict]:
    """uid -> {code, record_ids, families}, read from the audit sources; no rendering involved."""
    sys.path.insert(0, str(REPO / "audit" / "scripts"))
    import lib_data as L  # noqa: E402

    out: dict[str, dict] = {}
    for rec in L.load_all(("main", "helical", "newnut")):
        uid = L.sha256(L.normalize_code(rec.code))[:16]
        row = out.setdefault(uid, {"id": uid, "id_kind": "uid", "code": rec.code,
                                   "record_ids": [], "families": []})
        row["record_ids"].append(rec.record_id)
        if rec.family not in row["families"]:
            row["families"].append(rec.family)
    return out


def polyset_uids() -> list[str]:
    """The programs whose WASM render produced a raw PolySet, i.e. no kernel verdict (§3.3)."""
    rows = load_jsonl(REPO / "audit" / "compile_results.jsonl")
    return sorted(r["uid"] for r in rows
                  if r.get("status") == "COMPILED"
                  and "Top level object is a 3D object (PolySet)" in (r.get("stderr_tail") or ""))


def resolve_programs(args) -> list[dict] | None:
    """Build the work list for a non-pending sweep: --programs | --poly-set-gap | --from-report.

    Rows are keyed by program uid, because one program can back several records (the FA/EN twins)
    and a kernel verdict is a property of the program, not of the prompt.  `code` may be supplied
    inline ({"id": ..., "code": ...}) or resolved from the audit sources by uid.
    """
    if not (args.programs or args.poly_set_gap or args.from_report):
        return None
    need_lookup = False
    wanted: list[dict] = []
    if args.programs:
        for r in load_jsonl(Path(args.programs)):
            rid = r.get("id") or r.get("uid")
            if not rid:
                raise SystemExit(f"{args.programs}: every row needs 'id' or 'uid'")
            wanted.append({"id": rid, "id_kind": "uid" if UID.match(rid) else "record",
                           "code": r.get("code"), "record_ids": r.get("record_ids") or []})
            need_lookup = need_lookup or not r.get("code")
    elif args.poly_set_gap:
        wanted = [{"id": u, "id_kind": "uid", "code": None, "record_ids": []} for u in polyset_uids()]
        need_lookup = True
    else:
        report = json.loads(Path(args.from_report).read_text(encoding="utf-8"))
        progs = report.get("programs") or []
        wanted = [{"id": p["uid"], "id_kind": "uid", "code": p.get("code"),
                   "record_ids": p.get("record_ids") or []} for p in progs]
        need_lookup = any(not r["code"] for r in wanted)

    if need_lookup:
        table = code_by_uid()
        missing = []
        for r in wanted:
            if r["code"]:
                continue
            src = table.get(r["id"])
            if not src:
                missing.append(r["id"])
                continue
            r["code"] = src["code"]
            r["record_ids"] = r["record_ids"] or src["record_ids"]
        if missing:
            raise SystemExit(f"{len(missing)} ids could not be resolved to code: {missing[:8]}")
    return wanted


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
KERNEL_PROBE = "forced_kernel_wrap"


def wrap_for_kernel(code: str) -> str:
    """A *verification copy* that forces the geometry kernel to evaluate the model.

    A model whose top-level object is a raw PolySet (BOSL2 VNF output, `polyhedron()`, an
    `import()`) never reaches CGAL or Manifold, so OpenSCAD prints a vertex/facet census and no
    topology verdict -- natively as well as under WASM.  `render()` forces evaluation and yields a
    real kernel verdict.

    This is NOT the dataset's program.  The wrapped source is hashed separately, the row carries
    `kernel_probe: "forced_kernel_wrap"`, and `build.py` will only ever use such a verdict as
    evidence *against* a row (a probe that says the solid is invalid or open), never to upgrade its
    warrant from `mesh_only` to `kernel_native`.  The dataset code stays byte-identical.
    """
    return ("/* verification copy -- forces kernel evaluation; NOT the dataset program */\n"
            "render() {\n" + code + "\n}\n")


def safe_name(record_id: str) -> str:
    """Windows-safe file stem: a record id like `main:0009` must not become an NTFS stream."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", record_id)


def run_row(row: dict, openscad: Path, tc: dict, backend: str, timeout: int, keep_stl: bool,
            isolation: dict, force_kernel: bool = False) -> dict:
    rid = row["id"]
    src = SCRATCH / "src" / f"{safe_name(rid)}.scad"
    stl = SCRATCH / "stl" / f"{safe_name(rid)}.stl"
    src.parent.mkdir(parents=True, exist_ok=True)
    stl.parent.mkdir(parents=True, exist_ok=True)
    code = row["code"]
    probe = None
    if force_kernel and not row.get("kernel_probe"):
        import hashlib

        code = wrap_for_kernel(code)
        probe = {"kernel_probe": KERNEL_PROBE,
                 "program_sha256": hashlib.sha256(row["code"].encode("utf-8")).hexdigest(),
                 "transform": {"op": "render_wrapper",
                               "detail": "verification copy: original program wrapped in render() to "
                                         "force kernel evaluation; the dataset program is unchanged"},
                 "note": "admissible only as evidence against a row, never as an upgrade of its warrant"}
    src.write_text(code, encoding="utf-8")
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
        **({"kernel_probe": probe["kernel_probe"], "program_sha256": probe["program_sha256"],
            "transform": probe["transform"], "probe_note": probe["note"]} if probe else {}),
        "id_kind": row.get("id_kind", "record"),
        "record_ids": row.get("record_ids") or [],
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


# -------------------------------------------------------------------------------- summarise ---
def _hist(rows: list[dict], key: str) -> dict:
    counts: dict[str, int] = {}
    for r in rows:
        v = r.get(key)
        k = "None" if v is None else (v if isinstance(v, str) else json.dumps(v))
        counts[k] = counts.get(k, 0) + 1
    return dict(sorted(counts.items()))


def summarise(results_path: Path, expected: list[dict]) -> dict:
    """Audit a finished sweep *before* it is allowed to become a dataset version.

    A sweep that covers 235 of 236 rows must not silently become v2.0.1: the missing row would look
    like a legitimate `PENDING_NATIVE` and nobody would notice.  So coverage, duplicates, the BOSL2
    pin and the presence of measured geometry are checked here, and `--ingest` refuses to publish a
    partial or unpinned sweep.
    """
    rows = load_jsonl(results_path)
    pending = expected
    want = [r["id"] for r in pending]
    want_set = set(want)
    got = [r.get("id") for r in rows]
    dupes = sorted({rid for rid in got if got.count(rid) > 1})
    missing = sorted(want_set - set(got))
    extra = sorted(set(got) - want_set)
    pin = bosl2_pin()
    bad_pin = [r.get("id") for r in rows if pin["commit"] and r.get("bosl2_commit") != pin["commit"]]
    unpinned = [r.get("id") for r in rows
                if not all(r.get(k) for k in ("openscad_version", "openscad_build", "bosl2_commit", "backend"))]
    no_geometry = [r.get("id") for r in rows
                   if r.get("verdict") == "COMPILED" and not (r.get("bbox_extents") and r.get("volume_mm3"))]
    covered = len(want_set & set(got))
    walls = sorted(r.get("wall_ms") or 0 for r in rows)
    report = {
        "results": str(results_path),
        "rows": len(rows),
        "pending_rows": len(pending),
        "covered": covered,
        "complete": not missing and not dupes and not extra,
        "missing_ids": missing,
        "duplicate_ids": dupes or [],
        "unexpected_ids": extra,
        "bad_bosl2_pin": bad_pin,
        "missing_toolchain_identity": unpinned,
        "compiled_without_measured_geometry": no_geometry,
        "verdicts": _hist(rows, "verdict"),
        "kernel": _hist(rows, "kernel_verdict"),
        "geometry": _hist(rows, "geometry_verdict"),
        "mesh": _hist(rows, "mesh_verdict"),
        "welded_seam": sum(1 for r in rows if r.get("mesh_verdict") == "WELDED_SEAM"),
        "forced_kernel_probes": sum(1 for r in rows if r.get("kernel_probe")),
        "admissible": sum(1 for r in rows if r.get("verdict") == "COMPILED" and _is_pass(r)),
        "wall_ms": {"min": walls[0] if walls else None, "median": walls[len(walls) // 2] if walls else None,
                    "max": walls[-1] if walls else None, "total": sum(walls)},
        "toolchain": {k: (rows[0].get(k) if rows else None) for k in
                      ("openscad_version", "openscad_build_sha256", "openscad_path", "bosl2_commit",
                       "bosl2_version", "backend", "flags")},
        "isolation": (rows[0].get("isolation") if rows else None),
        "host": (rows[0].get("host") if rows else None),
    }
    report["problems"] = [p for p in (
        f"{len(missing)} expected rows have no verdict: {missing[:8]}" if missing else "",
        f"{len(dupes)} ids appear more than once: {dupes[:8]}" if dupes else "",
        f"{len(extra)} ids are not in the pending list: {extra[:8]}" if extra else "",
        f"{len(bad_pin)} rows carry a different BOSL2 pin than the vendored one" if bad_pin else "",
        f"{len(unpinned)} rows lack toolchain identity (build.py would ignore them)" if unpinned else "",
        f"{len(no_geometry)} rows compiled without measured geometry (unadmittable)" if no_geometry else "",
    ) if p]
    for r in report["problems"]:
        print(f"PROBLEM: {r}", file=sys.stderr)
    return report


def manifest_status(manifest: Path) -> str:
    """'absent' | 'scratch' | 'published' -- see v2_lib.manifest_status (single definition)."""
    sys.path.insert(0, str(REPO / "scripts" / "v2"))
    import v2_lib

    return v2_lib.manifest_status(manifest)


def ingest(out: Path, version: str, expected: list[dict], allow_partial: bool) -> Path:
    """Publish a finished sweep into a new version directory.  The only door into data/.

    Merges into an existing `native_results.jsonl` (latest row wins per id), so the torx sweep and a
    later PolySet sweep land in ONE file for ONE version bump instead of two versions.
    """
    report = summarise(out, expected)
    print(json.dumps({k: report[k] for k in ("rows", "pending_rows", "covered", "complete",
                                             "verdicts", "geometry", "mesh", "admissible")}, indent=1))
    if report["problems"] and not allow_partial:
        raise SystemExit(
            "refusing to ingest: the sweep has problems (above).  A partial sweep must not become "
            "a dataset version -- finish the run, or pass --allow-partial if you really mean it.")
    target_dir = DATA_ROOT / f"v{version}"
    # Frozen means *committed in git*, not "a manifest exists": a build that failed halfway leaves a
    # manifest behind, and refusing to write there would deadlock the only path that can repair it.
    status = manifest_status(target_dir / "manifest.sha256")
    if status == "published":
        raise SystemExit(f"data/v{version}/ is published (manifest.sha256 is committed): bump the "
                         f"version instead of writing verdicts into it")
    if status == "scratch":
        print(f"note: data/v{version}/ has an uncommitted manifest from an earlier local build; this "
              f"is a scratch build and ingest will repair it (the next build regenerates the manifest).",
              file=sys.stderr)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "native_results.jsonl"
    merged: dict[str, dict] = {}
    if target.exists():                   # a previous sweep of a different kind: torx, then PolySet
        for r in load_jsonl(target):
            merged[r.get("id")] = r
    before = len(merged)
    incoming = load_jsonl(out)
    for r in incoming:
        merged[r.get("id")] = r
    if not merged:
        raise SystemExit(f"ingest produced no rows: {out} is empty -- nothing was published")
    target.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged.values()),
                      encoding="utf-8")

    # read the destination back: a silent no-op here costs a whole version, so verify, don't assume
    back = load_jsonl(target)
    if len(back) != len(merged):
        raise SystemExit(f"ingest verification failed: wrote {len(merged)} rows, read back {len(back)}")
    kinds = {}
    for r in back:
        kinds[r.get("id_kind", "record")] = kinds.get(r.get("id_kind", "record"), 0) + 1
    try:
        shown = target.relative_to(REPO)
    except ValueError:            # tests point DATA_ROOT elsewhere
        shown = target
    print(f"ingested -> {shown}  ({len(incoming)} rows this sweep, "
          f"{before} previously, {len(back)} total; {kinds})")

    return target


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
    ap.add_argument("--programs", metavar="JSONL",
                    help="sweep an arbitrary program list instead of the pending rows: each line needs "
                         "'id' (or 'uid') and optionally 'code'")
    ap.add_argument("--poly-set-gap", action="store_true",
                    help="sweep exactly the programs whose rendered top-level object was a PolySet, "
                         "i.e. those with no kernel verdict in audit/compile_results.jsonl")
    ap.add_argument("--from-report", metavar="JSON",
                    help="sweep the uids listed in a report (e.g. reports/watertight_recheck.json)")
    ap.add_argument("--out", default=None,
                    help=f"results file (default: {DEFAULT_OUT.name} for pending rows, "
                         f"{DEFAULT_PROGRAM_OUT.name} for a program sweep)")
    ap.add_argument("--jobs", type=int, default=1, help="parallel renders (default 1: timings stay comparable)")
    ap.add_argument("--timeout", type=int, default=300, help="per-program wall-clock timeout, seconds")
    ap.add_argument("--backend", default="Manifold", choices=["Manifold", "CGAL"])
    ap.add_argument("--smoke", action="store_true", help="render one row and stop (toolchain check)")
    ap.add_argument("--only", action="append", default=[], help="restrict to these record ids")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true", default=True, help="skip ids already in --out")
    ap.add_argument("--fresh", action="store_true", help="ignore existing --out (do not resume)")
    ap.add_argument("--keep-stl", action="store_true")
    ap.add_argument("--force-kernel-wrap", action="store_true",
                    help="render a verification copy wrapped in render() so a PolySet model yields a "
                         "real kernel verdict; tagged, and only ever usable as evidence against a row")
    ap.add_argument("--allow-user-libraries", action="store_true",
                    help="continue even though a user library directory is on the search path")
    ap.add_argument("--summarise", metavar="RESULTS",
                    help="audit a finished sweep (coverage, pins, geometry) without rendering anything; "
                         "exit code 1 if anything is missing")
    ap.add_argument("--allow-partial", action="store_true",
                    help="with --ingest: publish a sweep that does not cover every pending row")
    ap.add_argument("--ingest", metavar="VERSION",
                    help="after the run, copy the results into data/v<VERSION>/native_results.jsonl "
                         "(refused when that version is frozen)")
    args = ap.parse_args()

    programs = resolve_programs(args)
    if args.out:
        out = Path(args.out).expanduser().resolve()
    elif programs is not None:
        out = (SCRATCH / DEFAULT_PROGRAM_OUT.name).resolve()
    else:
        out = DEFAULT_OUT.resolve()
    refuse_frozen_target(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH.mkdir(parents=True, exist_ok=True)

    # `expected` is the full list the sweep is accountable for; `work` is what this invocation runs.
    expected = programs if programs is not None else load_jsonl(Path(args.pending))
    pending = list(expected)
    if args.only:
        want = set(args.only)
        pending = [r for r in pending if r["id"] in want]
        missing = want - {r["id"] for r in pending}
        if missing:
            raise SystemExit(f"not in the work list: {sorted(missing)}")
    if args.limit:
        pending = pending[: args.limit]
    if args.smoke:
        pending = pending[:1]

    if args.summarise:
        report = summarise(Path(args.summarise), expected)
        Path(args.summarise).with_suffix(".summary.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({k: report[k] for k in ("rows", "pending_rows", "covered", "complete",
                                                 "verdicts", "geometry", "mesh", "admissible", "problems")},
                         indent=1))
        sys.exit(0 if not report["problems"] else 1)

    # --ingest on its own is a *publish* step: it must run whether or not anything is left to
    # render, and it must not need OpenSCAD.  (It used to sit after the `nothing to do` return,
    # so a finished sweep could never be published -- the results simply never reached data/.)
    if args.ingest and out.exists() and not args.fresh \
            and not (args.smoke or args.only or args.limit):
        ingest(out, args.ingest, expected, args.allow_partial)
        return

    done: set[str] = set()
    if args.resume and not args.fresh and out.exists():
        for row in load_jsonl(out):
            if row.get("verdict") != "TIMEOUT":       # a timeout is worth retrying with more time
                done.add(row["id"])
    todo = [r for r in pending if r["id"] not in done]
    if not todo:
        print(f"nothing to do: {len(pending)} selected, {len(done)} already have a verdict in {out.name}")
        return

    if args.ingest and out.exists() and not args.fresh:
        # --ingest alone publishes what is already on disk; it must not need OpenSCAD on PATH
        ingest(out, args.ingest, expected, args.allow_partial)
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
    with open(out, mode, encoding="utf-8", newline="\n") as fh:   # never "\r\n": see docs/...
        with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            futs = {ex.submit(run_row, r, openscad, tc, args.backend, args.timeout, args.keep_stl,
                              isolation, args.force_kernel_wrap): r["id"] for r in todo}
            for i, fut in enumerate(as_completed(futs), 1):
                rec = fut.result()
                results.append(rec)
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                flag = "PASS" if (rec["verdict"] == "COMPILED" and _is_pass(rec)) else "    "
                geo = f"{rec['geometry_verdict']}/{rec['mesh_verdict']}" if rec["mesh_verdict"] else rec["geometry_verdict"]
                print(f"  [{i}/{len(todo)}] {flag} {rec['id']:<14} {rec['verdict']:<13} "
                      f"{str(geo):<30} {rec['wall_ms']:>7} ms", flush=True)

    passed = [r for r in results if r["verdict"] == "COMPILED" and _is_pass(r)]
    hist = {
        "verdicts": _hist(results, "verdict"),
        "kernel": _hist(results, "kernel_verdict"),
        "geometry": _hist(results, "geometry_verdict"),
        "mesh": _hist(results, "mesh_verdict"),
    }
    print()
    for label, counts in hist.items():
        print(f"{label + ':':<14} {counts}")
    if hist["mesh"].get("WELDED_SEAM"):
        print(f"               note: {hist['mesh']['WELDED_SEAM']} rows are closed but not 2-manifold "
              f"(welded coincident vertices on export) -- admissible, kernel verdict governs")
    print(f"admissible     : {len(passed)}/{len(results)}  ({int(time.time() - t0)}s total)")
    print(f"results        : {out}")
    print("next           : build.py consumes this via data/v<VER>/native_results.jsonl; publish with "
          f"--ingest <version> once a version is not frozen.")

    if args.ingest:
        ingest(out, args.ingest, expected, args.allow_partial)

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
