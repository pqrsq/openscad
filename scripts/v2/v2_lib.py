"""Shared definitions for the v2.0.0 build (Task 2/3).

Everything the build and the gates use is defined here once: paths, the compile-cache key,
parameter extraction, and the verdict lookups into the Task-1 audit artefacts.

Determinism rules
-----------------
* No wall-clock, no randomness, no dict-order dependence that is not explicitly sorted.
* Every hash is sha256 over UTF-8 bytes of a canonical string.
* The compile cache key changes if *any* input to a verdict changes (normalisation method,
  BOSL2 commit, OpenSCAD build, backend, render flags).  A verdict whose key no longer
  matches the current environment is treated as absent, never as valid.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "audit/scripts"))
import lib_data as L  # noqa: E402  (shared parser/normaliser from Task 1)

# --- versioning -------------------------------------------------------------------------
# Every published version is immutable.  `make v2` refuses to write into a directory whose
# manifest is already committed (see guard_frozen); a change means a new version directory.
#   VERSION=2.0.1 make v2        -> writes data/v2.0.1/
#   V2_SCRATCH=1 make v2         -> writes build/v<ver>-repro/ and compares (gate G9(i))
VERSION = os.environ.get("VERSION", "2.0.0")
SCRATCH = os.environ.get("V2_SCRATCH") == "1"
# owner sign-off switch: promote torx rows whose native verdict is COMPILED+valid (never automatic)
ACCEPT_NATIVE = os.environ.get("V2_ACCEPT_NATIVE") == "1"
DATA = (REPO / "build" / f"v{VERSION}-repro") if SCRATCH else (REPO / "data" / f"v{VERSION}")
# SELF = the directory this version owns (whether or not it exists yet).  PUBLISHED = the newest
# directory that actually carries a manifest, i.e. the only place inputs may be read from: for
# VERSION=2.0.0 that is itself, for VERSION=2.0.1 it is data/v2.0.0.  Keeping them apart is what
# lets a bump inherit the frozen schema/cache/native verdicts without ever writing to them.
SELF = REPO / "data" / f"v{VERSION}"
def manifest_status(manifest: Path) -> str:
    """'absent' | 'scratch' | 'published'.

    *published* means the manifest is **committed in git** -- that is what freezing is about: the
    bytes someone can check out.  A manifest that merely exists on disk is a *scratch* build: it was
    never published, so it may be rebuilt.  The distinction matters because a failed local build
    writes its manifest before anyone looks at the gates; treating that file as a publication
    deadlocks the pipeline (verdicts cannot be ingested into it, and nobody dares delete it).
    """
    if not manifest.exists():
        return "absent"
    try:
        rel = manifest.relative_to(REPO)
    except ValueError:                     # outside this checkout: cannot be published here
        return "scratch"
    try:
        # in the *committed tree*, not the index: a staged-but-uncommitted build is still scratch
        tracked = subprocess.run(["git", "cat-file", "-e", f"HEAD:{rel.as_posix()}"],
                                 cwd=REPO, capture_output=True, text=True)
        return "published" if tracked.returncode == 0 else "scratch"
    except Exception:  # noqa: BLE001 - git absent: be conservative, and say which way
        return "published"


def _version_key(path: Path) -> tuple[int, ...]:
    """`v2.0.10` sorts after `v2.0.9` (string order would not)."""
    return tuple(int(x) for x in path.name.lstrip("v").split(".") if x.isdigit())


def _published_versions() -> list[Path]:
    """Every published version directory, newest first.  `manifest_status` decides: committed == published."""
    data = REPO / "data"
    if not data.exists():
        return []
    pubs = [p.parent for p in data.glob("v*/manifest.sha256") if manifest_status(p) == "published"]
    return sorted(pubs, key=_version_key, reverse=True)


def _published_dir() -> Path:
    """The version this one inherits from.

    - If *this* version is published, it is its own parent: a reproduction must rebuild from its own
      committed inputs, never from a newer sibling that happens to exist.
    - Otherwise the newest published version strictly older than this one (an uncommitted, half-built
      draft is never published, so it can never become another version's source).

    Publishing v2.0.1 is what exposed this: with a plain "newest published" rule, reproducing v2.0.0
    silently inherits v2.0.1's schema, cache and native inputs — a green gate built on another
    version's evidence."""
    data = REPO / "data"
    # `git ls-files` reports the index: a staged-but-uncommitted draft would count as published and
    # could then be read as another version's parent.  Committed at HEAD is the only authority.
    published = [p.parent for p in data.glob("v*/manifest.sha256")
                 if manifest_status(p) == "published"] if data.exists() else []
    me = data / f"v{VERSION}"          # from REPO, not the SELF global: tests relocate REPO
    if me in published:
        return me
    older = [p for p in published if _version_key(p) < _version_key(me)]
    # no published parent: this version is the root, and inherits nothing (SELF == me outside tests)
    return max(older, key=_version_key) if older else SELF


PUBLISHED = _published_dir()
CACHE = DATA / "cache"

# older version directories whose cache may be reused as *input* (never written)
def _published_caches() -> list[Path]:
    """Caches of *published* versions only: a draft must not feed a published version's build."""
    if not (REPO / "data").exists():
        return []
    out = [p for p in sorted({q for q in (REPO / "data").glob("v*/cache")})
           if manifest_status(p.parent / "manifest.sha256") == "published"]
    return out


CACHE_FALLBACK = _published_caches()

NATIVE_RESULTS_KEYS = ("id", "openscad_version", "openscad_build", "openscad_build_sha256",
                       "bosl2_commit", "backend", "flags", "wasm_reference", "verdict",
                       "geometry_verdict", "stderr_tail")

# --- environment pins -------------------------------------------------------------------
# Any change here invalidates every cached verdict, by construction (see cache_key()).
NORM_VERSION = "norm-v1"                     # lib_data.strip_comments + whitespace collapse
BOSL2_COMMIT = "8158a70535ac09fd6d84235a168610f941e10217"
BOSL2_VERSION = "2.0.791"
OPENSCAD_BUILD = "2025.01.19-wasm-openscad-wasm-prebuilt-1.2.0"
RENDER_FLAGS = "keep_stl=false;timeout=180;fn=default;fa=default;fs=default"
BACKENDS = ("manifold", "cgal")

SOURCES = {
    "main": REPO / "versions/Current/V.1.5.0/data/dataset-shuffled.json",
    "helical": REPO / "versions/Current/V.1.5.0/data/helical-dataset.json",
    "newnut": REPO / "versions/Current/V.1.5.0/data/new-nut-dataset.json",
}

FAMILY_TASK = {
    "Screw": "fastener", "Nut": "fastener", "Screw+Nut": "fastener",
    "Gear": "gear", "Pulley": "pulley", "Boolean/Hole": "boolean",
    "Prim-Cube": "primitive", "Prim-Cylinder": "primitive", "Prim-Sphere": "primitive",
    "Extrude": "profile",
}

EXCLUSION_REASONS = (
    "LICENSE_UNVERIFIED",     # (a) pulley family depends on an unlicensed library
    "PENDING_NATIVE",         # (d) torx: WASM crashes, native verdict not yet available
    "DEFECT_UNSUPPORTED_SPEC",  # prompt asks for a part BOSL2 cannot build (empty object)
    "DEFECT_DUPLICATE",       # redundant re-instantiation of a program already in the corpus
    "DEFECT_GEOMETRY",        # invalid geometry under every backend
    "DEFECT_SEMANTIC",        # valid geometry that does not answer the prompt (per-record evidence)
)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def uid_of(code: str) -> str:
    """Program id: identical to the Task-1 render uid, so verdicts join without translation."""
    return L.sha256(L.normalize_code(code))[:16]


def cache_key(code: str, backend: str, build: str | None = None) -> str:
    """Compile-cache key.  Includes everything that can change a verdict.

    `build` lets a native-CLI verdict carry its own toolchain identity instead of the WASM one;
    a native verdict keyed to the WASM build would be a lie about what produced it.
    """
    parts = [L.sha256(L.normalize_code(code)), NORM_VERSION, BOSL2_COMMIT, build or OPENSCAD_BUILD,
             backend, RENDER_FLAGS]
    return sha256("|".join(parts))[:32]


def is_frozen() -> bool:
    """True when this version is published (its manifest is committed in git)."""
    return manifest_status(SELF / "manifest.sha256") == "published"


def guard_frozen() -> None:
    """Refuse to overwrite a published version.  Enforced in code, not in prose."""
    manifest = SELF / "manifest.sha256"
    status = manifest_status(manifest)
    if SCRATCH or status == "absent":
        return
    if status == "scratch":
        print(f"WARNING: data/v{VERSION}/manifest.sha256 exists but is NOT committed -- this is an "
              f"unpublished scratch build, so it will be rebuilt (the manifest is regenerated).\n"
              f"         Nothing published is touched; a committed manifest still refuses.", file=sys.stderr)
        return
    if True:
        sys.exit(
            f"REFUSING TO WRITE: data/v{VERSION}/ is frozen (manifest.sha256 is committed).\n"
            f"\n"
            f"  A change to the corpus means a NEW version:\n"
            f"      make v2 VERSION=2.0.1        (writes data/v2.0.1/, leaves v{VERSION} untouched)\n"
            f"\n"
            f"  To prove reproducibility without mutating anything:\n"
            f"      make v2-reproduce            (builds into build/v{VERSION}-repro/ and diffs the hashes)\n"
            f"\n"
            f"  Then: bump VERSION in scripts/v2/v2_lib.py defaults only when you publish v2.0.1,\n"
            f"        and add a docs/DATASET_CHANGELOG.md entry with the exact deltas."
        )


# ==============================================================================================
# manifest -- the list of files a version *owns*, derived from the files that exist
# ==============================================================================================
# v2.0.1 shipped a manifest with two entries (`cache/cgal_retest.jsonl`, `cache/spec_probe.json`)
# whose files were never committed.  The cause was structural: the manifest was a hand-written list
# in validate.py, and when a file was missing it hashed *another version's* copy instead of failing --
# so the manifest could name a file the version did not contain, and did.  Worse, on Windows those
# copies were hashed as CRLF images, which is why v2.0.1's two entries match neither the LF bytes
# nor any committed file at all.
#
# The rule now: a manifest entry exists if and only if a file exists in *this* directory.  Inputs the
# build reads but does not produce (the two caches) are staged into the version first, with their
# provenance recorded, so the version is self-contained and its manifest describes it.
MANIFEST_WRITTEN = ("split_train.jsonl", "split_val.jsonl", "split_test_in_domain.jsonl",
                    "split_test_ood.jsonl", "dataset.jsonl", "quarantine.jsonl",
                    "pending_native.jsonl")
# Files this version *reads* and does not generate: they are content of the version, so they are
# staged byte-for-byte from the published version that owns them and hashed in the manifest.
#
# The input set is a property of the *version*, not of the tool, because a published manifest is a
# promise about its own bytes: v2.0.2 added `native_results.jsonl` (without it gate G10 finds no
# verdicts, the 236 torx rows silently fall out of the corpus, and nothing explains the difference),
# and a reproduction of v2.0.0 must still produce v2.0.0's nine entries.  Staging it into an older
# version would also hand that version another release's evidence -- the exact defect that made a
# v2.0.0 reproduction inherit v2.0.1's verdicts.
MANIFEST_INPUTS_V1 = ("cache/cgal_retest.jsonl", "cache/spec_probe.json")
MANIFEST_INPUTS_V2 = MANIFEST_INPUTS_V1 + ("native_results.jsonl",)
NATIVE_INPUT_SINCE = (2, 0, 2)


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in str(text).lstrip("v").split(".") if x.isdigit())


def manifest_inputs_for(version: str | None = None) -> tuple[str, ...]:
    return MANIFEST_INPUTS_V2 if _version_tuple(version or VERSION) >= NATIVE_INPUT_SINCE \
        else MANIFEST_INPUTS_V1


MANIFEST_INPUTS = manifest_inputs_for()
MANIFEST_ENTRIES = MANIFEST_WRITTEN + MANIFEST_INPUTS


class ManifestError(RuntimeError):
    pass


def _sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage_manifest_inputs(data: Path | None = None) -> list[dict]:
    """Copy every declared *input* into the version, byte for byte, and say where it came from.

    Resolution order: already in this directory -> newest **published** version that owns it ->
    error.  Never a scratch build, never a half-written sibling, and never a silent fallback to
    another directory's bytes (that fallback is what produced v2.0.1's phantom entries).
    """
    target_dir = data or DATA
    if manifest_status(target_dir / "manifest.sha256") == "published" and not SCRATCH:
        # a published version is immutable: staging into it would be a write to frozen content, and
        # an unpublished manifest entry is exactly the defect this function exists to prevent
        raise ManifestError(
            f"{target_dir} is published; its manifest cannot gain files.\n"
            f"  A manifest that names files the version does not contain is a *publication defect*:\n"
            f"  fix the generator and publish the next version, do not edit the frozen one.")
    staged: list[dict] = []
    for rel in MANIFEST_INPUTS:
        dst = target_dir / rel
        if dst.exists():
            staged.append({"path": rel, "source": "already in this version",
                           "sha256": _sha256_path(dst)})
            continue
        # CACHE_FALLBACK holds *cache* directories; PUBLISHED is a version directory.  Normalise to
        # version directories so `rel` ("cache/x") resolves once, not twice.
        # PUBLISHED first, then any other published version newest-first (an input may have entered
        # the corpus at a version that is not this one's direct parent -- `native_results.jsonl`
        # arrived in v2.0.1), then the cache directories.  Only *published* bytes are ever borrowed,
        # they are always copied into the version, and the source path is recorded.
        candidates = [PUBLISHED, *_published_versions(), *[d.parent for d in CACHE_FALLBACK]]
        for src_dir in candidates:
            src = src_dir / rel
            if src.exists() and src.resolve() != dst.resolve():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())          # bytes, never text mode: CRLF was the bug
                staged.append({"path": rel,
                               "source": str(src.relative_to(REPO)).replace("\\", "/"),
                               "sha256": _sha256_path(dst)})
                break
        else:
            raise ManifestError(
                f"{rel} is an input this version must own, and no published version has it.\n"
                f"  looked in: {[str(d.relative_to(REPO)) for d in candidates]}\n"
                f"  Regenerate it (scripts/v2/cgal_retest.py / scripts/v2/spec_probe.py) and stage it,\n"
                f"  or drop it from MANIFEST_INPUTS *and* from whatever reads it.")
    return staged


def manifest_entries(data: Path | None = None, stage: bool = True) -> list[dict]:
    """The manifest, derived: one entry per file this version owns, each verified to exist."""
    target = data or DATA
    staged = stage_manifest_inputs(target) if stage else []
    missing = [rel for rel in MANIFEST_ENTRIES if not (target / rel).exists()]
    if missing:
        raise ManifestError(f"manifest would name files that do not exist in {target}: {missing}")
    return [{"name": rel, "sha256": _sha256_path(target / rel)} for rel in MANIFEST_ENTRIES]


def write_manifest(data: Path | None = None) -> dict:
    target = data or DATA
    entries = manifest_entries(target)
    text = "\n".join(f"{e['sha256']}  {e['name']}" for e in entries) + "\n"
    write_text_exact(target / "manifest.sha256", text)
    return {"entries": len(entries), "files": [e["name"] for e in entries],
            "manifest": str(target / "manifest.sha256"), "dir": str(target)}


def committed(rel_path: str) -> bool:
    """Is this repository-relative path in HEAD?  Bytes on disk are not evidence; the commit is."""
    return subprocess.run(["git", "cat-file", "-e", f"HEAD:{rel_path}"], cwd=REPO,
                          capture_output=True).returncode == 0


def audit_published_manifests(data_root: Path | None = None) -> dict:
    """Every entry of every *published* manifest must exist in the commit.

    This is the check that v2.0.1 would have failed and its build could not have known: it looks at
    git, not at the working tree, so an uncommitted file cannot vouch for a published manifest.
    """
    root = data_root or (REPO / "data")
    report = {"versions": {}, "problems": []}
    for manifest in sorted(root.glob("v*/manifest.sha256")):
        version_dir = manifest.parent
        rel_dir = version_dir.relative_to(REPO).as_posix()
        entries = [line.split(None, 1) for line in
                   manifest.read_text(encoding="utf-8").splitlines() if line.strip()]
        status = manifest_status(manifest)
        info = {"status": status, "entries": len(entries), "absent_from_commit": [],
                "hash_mismatch": [], "explained": {}}
        if status == "published":
            for digest, name in entries:
                rel = f"{rel_dir}/{name}"
                if not committed(rel):
                    info["absent_from_commit"].append(name)
                    for other in sorted(root.glob("v*/")):
                        if other == version_dir or not (other / name).exists():
                            continue
                        raw = (other / name).read_bytes()
                        as_crlf = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                        if hashlib.sha256(as_crlf).hexdigest() == digest:
                            info["explained"][name] = {
                                "kind": "crlf_image_of_committed_file",
                                "source": f"{other.name}/{name}",
                                "lf_sha256": hashlib.sha256(raw).hexdigest(),
                                "crlf_sha256": digest,
                                "bytes_added": len(as_crlf) - len(raw)}
                            break
                    continue
                blob = subprocess.run(["git", "cat-file", "blob", f"HEAD:{rel}"], cwd=REPO,
                                      capture_output=True).stdout
                if hashlib.sha256(blob).hexdigest() != digest:
                    info["hash_mismatch"].append(
                        {"name": name, "manifest": digest,
                         "committed": hashlib.sha256(blob).hexdigest()})
        if info["absent_from_commit"] or info["hash_mismatch"]:
            report["problems"].append({"version": version_dir.name, **info})
        report["versions"][version_dir.name] = info
    report["ok"] = not report["problems"]
    return report


def cache_parts(backend: str, build: str | None = None) -> dict:
    return {"normalization": NORM_VERSION, "bosl2_commit": BOSL2_COMMIT,
            "openscad_build": build or OPENSCAD_BUILD, "backend": backend, "render_flags": RENDER_FLAGS}


# --- verdict artefacts produced by Task 1 (and by the Task-2 CGAL retest) ----------------
def committed_bytes(path: Path) -> bytes | None:
    """The bytes git has at HEAD for a path, or None when untracked/git absent.

    The working tree is not an authority: with `core.autocrlf=true` a checkout rewrites every text
    file to CRLF, so `read_bytes()` on `data/v2.0.0/cache/cgal_retest.jsonl` returns a file whose hash
    matches nothing in the manifest.  Reproduction compares bytes, so it must read the committed ones.
    """
    try:
        rel = path.relative_to(REPO).as_posix()
    except ValueError:
        return None
    try:
        p = subprocess.run(["git", "cat-file", "blob", f"HEAD:{rel}"], cwd=REPO, capture_output=True)
        return p.stdout if p.returncode == 0 else None
    except Exception:  # noqa: BLE001 - no git: fall back to the working tree
        return None


def working_tree_is_mangled(paths: list[Path]) -> list[str]:
    """Files whose working-tree bytes differ from the committed bytes (i.e. a CRLF checkout)."""
    out = []
    for p in paths:
        if not p.exists():
            continue
        head = committed_bytes(p)
        if head is not None and p.read_bytes() != head:
            out.append(p.relative_to(REPO).as_posix() if p.is_relative_to(REPO) else str(p))
    return out


def seed_cache_from_published(cache: Path | None = None, published: Path | None = None,
                              scratch: bool | None = None) -> list[str]:
    """Make a reproduction's cache *be* the published cache, byte for byte.

    A reproduction reads its caches; it does not regenerate them (they are the CGAL retest and the
    spec probe, produced by their own scripts).  So whatever sits in build/vX-repro/cache is an input,
    and a leftover from an earlier -- possibly pre-fix -- local run is an input nobody chose.  That is
    exactly how two cache files kept their old CRLF bytes and moved a dataset row 850 lines in.

    Copies every published cache file, deletes anything else, and returns what it changed.
    """
    cache = CACHE if cache is None else cache
    published = PUBLISHED if published is None else published
    scratch = SCRATCH if scratch is None else scratch
    if not scratch:
        return []
    changes: list[str] = []
    src_dir = published / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    expected: set[str] = set()
    for src in sorted(src_dir.iterdir()) if src_dir.exists() else []:
        if not src.is_file():
            continue
        expected.add(src.name)
        dst = cache / src.name
        # the committed bytes, not the checkout: autocrlf turns every "\n" into "\r\n" on Windows
        want = committed_bytes(src)
        note = "byte-exact copy of the committed blob"
        if want is None:
            want = src.read_bytes()
            note = "byte-exact copy of the working tree (not tracked)"
        elif want != src.read_bytes():
            note = "committed blob (the working tree is CRLF: git autocrlf)"
        if not dst.exists() or dst.read_bytes() != want:
            dst.write_bytes(want)
            changes.append(f"cache/{src.name} <- {published.name}/cache, {note}")
    for dst in sorted(cache.iterdir()) if cache.exists() else []:
        if dst.is_file() and dst.name not in expected:
            dst.unlink()
            changes.append(f"cache/{dst.name} removed (not part of {published.name})")
    return changes


def cache_file(name: str) -> Path:
    """Cache artefact for this version, falling back to an earlier version's copy (read-only)."""
    p = CACHE / name
    if p.exists():
        return p
    for d in CACHE_FALLBACK:
        q = d / name
        if q.exists():
            return q
    return p


def posix(path) -> str:
    """Repository-relative path with '/' separators, on every OS.

    Dataset artefacts must be byte-identical whether they were built on Linux or on Windows: a
    provenance field written as `versions\\Current\\x.json` fails the schema's
    `^versions/.*\\.json$` pattern, and it would make two builds of the same corpus differ.  On POSIX
    this is a no-op, so a rebuild here reproduces the published bytes exactly.
    """
    return str(path).replace("\\", "/")


# Every file the pipeline reads goes through the loaders below, so the loaders can say what was
# read.  Five separate defects in this project have been "the build reads a file it never declared",
# the last one silently costing 236 rows from a published corpus; a list of inputs that a human
# maintains is a list that will be wrong.  This one is measured.
READS: set[Path] = set()


def track_read(path: Path) -> None:
    try:
        READS.add(Path(path).resolve())
    except OSError:
        pass


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    track_read(path)
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    track_read(path)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# Artefacts the build writes into its own version and may read back (the schema, the gate table,
# the summary).  They are outputs, not inputs, so they are legitimately absent from the manifest.
DERIVED_IN_VERSION = ("build_summary.json", "gates.json", "geometry_triage.json", "manifest.sha256",
                      "native_divergent.jsonl", "schema.json", "split_summary.json",
                      "transform_log.jsonl")


def undeclared_inputs(data: Path | None = None) -> list[dict]:
    """Files read from a version directory that the version's manifest does not name.

    Version-relative comparison, so a cache seeded from an older version is fine (its name IS in
    the manifest) while a native-verdict file read out of a sibling version is not.
    """
    declared = set(MANIFEST_ENTRIES) | set(DERIVED_IN_VERSION)
    out = []
    for path in sorted(READS):
        try:
            rel = path.relative_to((REPO / "data").resolve())
        except ValueError:
            continue                      # outside data/: pinned repo content, not version content
        if len(rel.parts) < 2:
            continue
        name = "/".join(rel.parts[1:])
        if name not in declared:
            out.append({"path": str(path), "version": rel.parts[0], "relative": name})
    return out


def verdicts() -> dict[str, dict]:
    """uid -> {compile:…, geometry:…, cgal:…} merged from the committed artefacts."""
    out: dict[str, dict] = {}
    for row in load_jsonl(REPO / "audit/compile_results.jsonl"):
        out.setdefault(row["uid"], {})["compile"] = row
    for row in load_jsonl(REPO / "audit/geometry_results.jsonl"):
        out.setdefault(row["uid"], {})["geometry"] = row
    for row in load_jsonl(cache_file("cgal_retest.jsonl")):
        out.setdefault(row["uid"], {})["cgal"] = row
    return out


# --- parameter extraction ----------------------------------------------------------------
_NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _num(v: str):
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() else f


def extract_params(code: str) -> dict:
    """Pull the modelling parameters a human would name.  Regex-based, deliberately shallow:
    the authoritative check of a parameter is the compiler (see EVALUATION.md)."""
    p: dict = {}
    pats = {
        "spec": r'spec\s*=\s*"([^"]+)"',
        "head": r'head\s*=\s*"([^"]+)"',
        "drive": r'drive\s*=\s*"([^"]+)"',
        "shape": r'shape\s*=\s*"([^"]+)"',
        "thread": r'thread\s*=\s*"([^"]+)"',
        "tolerance": r'tolerance\s*=\s*"([^"]+)"',
    }
    for k, rx in pats.items():
        m = re.search(rx, code)
        if m:
            p[k] = m.group(1)
    for k in ("length", "thickness", "teeth", "shaft", "nutwidth", "pitch", "thread_len", "width"):
        m = re.search(rf"\b{k}\s*=\s*({_NUM.pattern})", code)
        if m:
            p[k] = _num(m.group(1))
    for k in ("mod", "module", "height", "h", "d", "r", "diameter"):
        m = re.search(rf"\b{k}\s*=\s*({_NUM.pattern})", code)
        if m:
            p["module" if k in ("mod", "module") else k] = _num(m.group(1))
    m = re.search(r"cube\(\s*(?:size\s*=\s*)?\[([^\]]+)\]", code)
    if m:
        p["size"] = [_num(x) for x in _NUM.findall(m.group(1))]
    m = re.search(r"cylinder\(([^)]*)\)", code)
    if m:
        args = m.group(1)
        if "d" in p and "r" not in p:
            p["r"] = round(float(p["d"]) / 2, 6)
    # gear parameters: the two arguments appear in either order, often across lines
    t = re.search(r"\bteeth\s*=\s*(\d+)", code)
    mo = re.search(r"\b(?:mod|module)\s*=\s*([\d.]+)", code)
    if t and mo:
        p["teeth"], p["module"] = int(t.group(1)), float(mo.group(1))
        p["pitch_diameter"] = round(p["teeth"] * p["module"], 6)
    m = re.search(r"pulley3DP\(\s*([^)]*)\)", code)
    if m:
        p["pulley_args"] = [x.strip() for x in m.group(1).split(",")]
    return p


def provenance(rec, index: int, transforms: list | None = None) -> dict:
    src = SOURCES[rec.source]
    return {
        "source_file": posix(src.relative_to(REPO)),
        "source_index": index,
        "source_record_id": rec.record_id,
        "source_sha256": sha256(rec.prompt + "\x00" + rec.code),
        "transforms": transforms or [{"op": "identity", "detail": "copied unchanged from source"}],
    }


def write_text_exact(path: Path, text: str) -> None:
    """Write UTF-8 bytes, never a platform-dependent newline translation.

    Text mode maps "\n" to os.linesep, so the same corpus written on Windows produced files that
    differed from the published ones in every line -- nine of nine manifest entries -- while every
    count and gate matched.  Bytes are the only representation that means the same thing everywhere.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def write_json(path: Path, obj, indent: int | None = 2, sort_keys: bool = False) -> None:
    write_text_exact(path, json.dumps(obj, indent=indent, sort_keys=sort_keys, ensure_ascii=False)
                     + ("\n" if indent is not None else ""))


def write_jsonl(path: Path, rows) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines, n = [], 0
    for r in rows:
        lines.append(json.dumps(r, ensure_ascii=False, sort_keys=False) + "\n")
        n += 1
    write_text_exact(path, "".join(lines))        # one write, byte-exact, on every platform
    return n


def load_v2(name: str) -> list[dict]:
    return load_jsonl(DATA / name)
