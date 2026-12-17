"""Build data/v<VER>/dataset.jsonl from the three sources, with per-record dispositions.

VERSIONING POLICY -- ENFORCED HERE, NOT JUST DOCUMENTED
    A published version is immutable: once data/v<X.Y.Z>/manifest.sha256 is committed, nothing may
    rewrite that directory.  guard_frozen() (v2_lib) raises before this script touches the
    filesystem, so `make v2` on a frozen version fails with instructions instead of silently
    regenerating a dataset that other people already hold hashes for.  Any change -- torx
    reintegration, a corrected verdict, a new split -- is `make v2 VERSION=<next>`: a new directory,
    a new manifest, an entry in docs/DATASET_CHANGELOG.md.  Reproducibility is checked without
    publishing: `make v2-reproduce` builds into build/v<VER>-repro/ and diffs the manifest.

    The schema is inherited from the newest published version (bootstrap_version) so a bump cannot
    silently fork the schema; if a bump needs new schema fields, edit the inherited copy and log it.

This step *selects and annotates*; it does not rewrite code or prompts.  Task 1 found no
defensible repair that would not change the task itself (an M2 cheese-head with a phillips drive
cannot be built by the pinned BOSL2 with any honest edit; a square M12 nut 2 mm thick has no
entry in the standard tables).  Those rows are quarantined with a reason, never deleted and never
silently dropped -- see transform_log.jsonl for the per-record justification of every outcome.

Every row is classified into exactly one of:
  include          -> dataset.jsonl
  quarantine       -> quarantine.jsonl   (reason from EXCLUSION_REASONS)
  pending_native   -> pending_native.jsonl (torx rows awaiting a native-CLI verdict)

Usage: python scripts/v2/build.py
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402
import lib_data as L  # noqa: E402
import mesh_verdict as MV  # noqa: E402

DATA = V.DATA

# Records whose geometry is *valid* but which do not answer their own prompt.  Each one is
# justified individually -- this is not a bucket for "the checks were inconvenient":
#   main:2014  `difference(){ cube([60,40,20]); translate([30,-5,10]) rotate([0,-30,0])
#               cylinder(h=50, d=8); }` -- the measured volume equals the bbox volume exactly
#               (48,000 mm3), i.e. the tilted hole misses the plate and the boolean removes
#               nothing.  Found by the G4 `material_removed` check in v2.0.0.
SEMANTIC_DEFECTS = {
    "main:2014": "boolean removes no material: measured volume == bbox volume (48000 mm3); the "
                 "tilted hole misses the plate",
}


def disposition(rec, verd: dict, source: str, dup_of: str | None) -> tuple[str, str, str, list]:
    """(bucket, reason, detail, transforms) for one source row."""
    uid = V.uid_of(rec.code)
    comp = verd.get("compile", {})
    geo = verd.get("geometry", {})
    cgal = verd.get("cgal", {})
    transforms: list = []

    if rec.external_deps:
        return ("quarantine", "LICENSE_UNVERIFIED",
                f"depends on {', '.join(sorted(rec.external_deps))}: not in the repo, not in BOSL2, "
                f"no licence declared by any known upstream (audit decision (a))", transforms)
    if comp.get("status") == "TOOLING_CRASH":
        return ("pending_native", "PENDING_NATIVE",
                "WASM evaluator crashes deterministically (torx drive); native CLI verdict pending "
                "(audit decision (d))", transforms)
    if comp.get("status") != "COMPILED":
        return ("quarantine", "DEFECT_UNSUPPORTED_SPEC",
                f"prompt requests a part the pinned BOSL2 cannot build: "
                f"{comp.get('error_class')} -> empty object ({comp.get('stderr_tail', '')[-160:].strip()})",
                transforms)
    if rec.record_id in SEMANTIC_DEFECTS:
        return ("quarantine", "DEFECT_SEMANTIC", SEMANTIC_DEFECTS[rec.record_id], transforms)
    if dup_of:
        return ("quarantine", "DEFECT_DUPLICATE",
                f"identical normalised program already present as {dup_of}; "
                f"kept in quarantine so nothing is lost", transforms)

    if geo.get("geometry_verdict") == "VALID":
        backend = "manifold"
    elif cgal.get("geometry_verdict") == "VALID":
        backend = "cgal"
        transforms.append({"op": "backend_fallback",
                           "detail": "manifold mesh not watertight; CGAL mesh watertight (verdict recorded per row)"})
    else:
        return ("quarantine", "DEFECT_GEOMETRY",
                f"invalid under both backends: manifold={geo.get('geometry_verdict')} "
                f"cgal={cgal.get('geometry_verdict')}", transforms)
    return ("include", backend, f"compiled and geometry-valid under {backend}", transforms)


UID_RE = re.compile(r"^[0-9a-f]{16}$")
# A native verdict that says nothing new about solidity.  Everything else is evidence *against* the
# row and gets escalated rather than quietly recorded.
NEUTRAL_NATIVE_GEOMETRY = {"VALID", "POLYSET_UNVERIFIED"}


def native_program_index() -> dict[str, dict]:
    """uid -> native verdict for *programs* (the PolySet gap), not pending records.

    These rows answer a different question from `native_index()`: a program that rendered without a
    kernel verdict under WASM (`top level object is a 3D object (PolySet)`, CGAL cache empty) can be
    re-rendered natively to find out whether it is a solid.  Keyed by uid because a kernel verdict is
    a property of the program, while one program can back several records (the FA/EN twins).
    """
    rows = _native_rows()
    if not rows:
        return {}
    out: dict[str, dict] = {}
    for row in rows:
        rid = row.get("id") or ""
        if not UID_RE.match(rid):
            continue
        if not all(row.get(k) for k in ("openscad_version", "openscad_build", "bosl2_commit", "backend")):
            continue
        if row.get("bosl2_commit") != V.BOSL2_COMMIT:
            continue
        out[rid] = row
    return out


def geometry_warrant(comp: dict, nv_prog: dict | None,
                     nv_record: dict | None = None) -> tuple[str, str, dict | None]:
    """How a row's geometry verdict was warranted, in the order the evidence improves.

        kernel        the WASM render itself printed a kernel verdict (manifold / Nef polyhedron)
        kernel_native WASM printed only a PolySet census; the native sweep produced the verdict
        mesh_only     neither did -- still a PolySet -- so the row rests on STL closure alone

    A row that only ever had `mesh_only` evidence keeps that label for its whole life: it is not
    upgraded by a later measurement of *some other* program, and it is never silently counted as
    kernel-verified.
    """
    wasm = MV.parse_kernel(comp.get("stderr_tail") or "")
    if wasm["kernel"] in (MV.KERNEL_MANIFOLD, MV.KERNEL_CGAL) and wasm["valid"]:
        return "kernel", wasm.get("raw_verdict") or "KERNEL_OK", None
    source = nv_record if (nv_record and nv_record.get("verdict") == "COMPILED") else nv_prog
    if source and source.get("verdict") == "COMPILED":
        nv_prog = source
        block = {
            "id": nv_prog.get("id"),
            "kernel_verdict": nv_prog.get("kernel_verdict"),
            "mesh_verdict": nv_prog.get("mesh_verdict"),
            "geometry_verdict": nv_prog.get("geometry_verdict"),
            "open_edges": nv_prog.get("open_edges"),
            "nonmanifold_edges": nv_prog.get("nonmanifold_edges"),
            "openscad_version": nv_prog.get("openscad_version"),
            "openscad_build": nv_prog.get("openscad_build"),
            "openscad_build_sha256": nv_prog.get("openscad_build_sha256"),
            "bosl2_commit": nv_prog.get("bosl2_commit"),
            "backend": nv_prog.get("backend"),
            # POLYSET_UNVERIFIED is *neutral*: the program stayed a PolySet, which is exactly what
            # the WASM render already said.  Only a negative verdict contradicts the admission.
            "evidence": ("neutral" if nv_prog.get("geometry_verdict") in NEUTRAL_NATIVE_GEOMETRY
                         else "against"),
            "agrees_with_mesh_admission": nv_prog.get("geometry_verdict") in NEUTRAL_NATIVE_GEOMETRY,
        }
        if nv_prog.get("kernel_probe"):
            # a forced-wrap probe is a measurement of a *verification copy*: it may disprove a row,
            # never promote it.  The warrant stays mesh_only and the row records how it was probed.
            block["kernel_probe"] = nv_prog.get("kernel_probe")
            block["probe_transform"] = (nv_prog.get("transform") or {}).get("detail")
            return "mesh_only", nv_prog.get("kernel_verdict") or "POLYSET_UNVERIFIED", block
        if nv_prog.get("geometry_verdict") == "VALID":
            return "kernel_native", nv_prog.get("kernel_verdict") or "KERNEL_OK", block
        return "mesh_only", nv_prog.get("kernel_verdict") or "POLYSET_UNVERIFIED", block
    return "mesh_only", wasm.get("raw_verdict") or "POLYSET_UNVERIFIED", None


def emits_warrant(native: dict, native_prog: dict) -> bool:
    """Are the warrant fields written into the dataset?

    Yes as soon as ANY native evidence exists -- including record-keyed verdicts with no program
    sweep.  No for a version built without native evidence at all (v2.0.0), so that its
    reproduction stays byte-identical to the published bytes.
    """
    return bool(native or native_prog)


def native_input_files() -> list[Path]:
    """Where native verdicts may come from, in order.

    A reproduction reads the version being reproduced, never whatever draft happens to sit next to
    it: `PUBLISHED` used to resolve to a staged v2.0.1 draft whose 1,399 verdicts then stamped
    warrant fields into a reproduction of v2.0.0.  Ambient state must not change reproduced bytes.
    """
    paths = [V.DATA / "native_results.jsonl", V.SELF / "native_results.jsonl"]
    if not V.SCRATCH:
        paths.append(V.PUBLISHED / "native_results.jsonl")
    out: list[Path] = []
    for p in paths:
        if p not in out:
            out.append(p)
    return out


def _native_rows() -> list[dict]:
    for p in native_input_files():
        if p.exists():
            return V.load_jsonl(p)
    return []


def native_index() -> dict[str, dict]:
    """Native-CLI verdicts for the torx rows, if the owner has run native_retest.sh.

    Each row must carry its own toolchain identity (OpenSCAD version + build hash, BOSL2 commit,
    backend flag, WASM reference).  A native verdict without that metadata is ignored: an
    unpinned verdict cannot be compared with a pinned one.
    """
    rows = _native_rows()
    if not rows:
        return {}
    out, rejected = {}, 0
    for row in rows:
        if UID_RE.match(row.get("id") or ""):
            continue                      # a program verdict, not a pending record: see native_program_index
        missing = [k for k in ("id", "openscad_version", "openscad_build", "bosl2_commit", "backend")
                   if not row.get(k)]
        if missing or row.get("bosl2_commit") != V.BOSL2_COMMIT:
            rejected += 1
            continue
        out[row["id"]] = row
    if rejected:
        print(f"native_results: {rejected} rows ignored (missing metadata or BOSL2 pin mismatch)")
    return out


def native_disposition(rec, comp: dict, nv: dict) -> tuple[str, str, str]:
    """WASM crashed; what does the native build say?  Never auto-quarantine a disagreement."""
    wasm = {"verdict": "TOOLCHAIN_CRASH", "error_class": comp.get("error_class"),
            "openscad_build": V.OPENSCAD_BUILD}
    native = {"verdict": nv.get("verdict"), "geometry": nv.get("geometry_verdict"),
              "openscad_version": nv.get("openscad_version"), "openscad_build": nv.get("openscad_build"),
              "backend": nv.get("backend"), "flags": nv.get("flags"),
              "stderr_tail": (nv.get("stderr_tail") or "")[-200:]}
    native_ok = nv.get("verdict") == "COMPILED" and nv.get("geometry_verdict") == "VALID"
    if native_ok and not nv.get("bbox_extents"):
        # no STL measurement -> the analytic parameter gate (G4) cannot run -> not admissible
        return ("divergent", "DIVERGENT_BACKEND",
                f"native compiles it but emitted no geometry measurements, so the prompt cannot be "
                f"checked (re-run scripts/native_retest.sh with trimesh installed); escalated to owner")
    if native_ok and V.ACCEPT_NATIVE:
        return ("include_native", "native",
                f"native {nv.get('openscad_version')} compiles it; WASM crashed (owner-accepted)")
    if native_ok:
        return ("divergent", "DIVERGENT_BACKEND",
                f"toolchains disagree: {wasm['verdict']} under {V.OPENSCAD_BUILD}, "
                f"{native['verdict']} under native {nv.get('openscad_version')}; escalated to owner")
    if V.ACCEPT_NATIVE:
        return ("quarantine", "DEFECT_UNSUPPORTED_SPEC",
                f"native and WASM both fail: native verdict {nv.get('verdict')} "
                f"({(nv.get('stderr_tail') or '')[-120:].strip()})")
    return ("divergent", "DIVERGENT_BACKEND",
            f"toolchains disagree in mechanism: WASM crashed, native failed with "
            f"{nv.get('verdict')}; escalated to owner")


NATIVE_KERNEL_PROPS = {
    "id": {"type": "string"},
    "kernel_verdict": {"type": ["string", "null"]},
    "mesh_verdict": {"type": ["string", "null"]},
    "geometry_verdict": {"type": ["string", "null"]},
    "open_edges": {"type": ["integer", "null"]},
    "nonmanifold_edges": {"type": ["integer", "null"]},
    "openscad_version": {"type": "string"},
    "openscad_build": {"type": "string"},
    "openscad_build_sha256": {"type": "string"},
    "bosl2_commit": {"type": "string"},
    "backend": {"type": "string"},
    "agrees_with_mesh_admission": {"type": "boolean"},
    "evidence": {"enum": ["neutral", "against"],
                 "description": "neutral = says nothing new about solidity (e.g. still a PolySet); "
                                "against = contradicts the mesh-only admission and is escalated"},
    "kernel_probe": {"type": "string",
                     "description": "set when the verdict came from a forced kernel probe on a "
                                    "verification copy; such a verdict can only ever disprove a row"},
    "probe_transform": {"type": ["string", "null"]},
}


def extend_schema_for_native(schema: dict) -> list[str]:
    """Add exactly the fields a native-admitted build writes.  Idempotent; returns what changed.

    `additionalProperties: false` stays -- relaxing it to `true` would let any future field drift in
    unnoticed, which is the whole point of validating the corpus against a schema at all.
    """
    changes: list[str] = []
    validation = schema["properties"]["validation"]
    vprops = validation["properties"]

    st = vprops["compile"]["properties"]["status"]
    if "TOOLING_CRASH" not in st.get("enum", []):
        # A native-admitted row keeps the truthful WASM status: the WASM build crashed.  The general
        # rule "every row COMPILED" is re-imposed for every non-native backend by the allOf below, so
        # the gate gains a second branch instead of losing teeth.
        st.setdefault("enum", []).append("TOOLING_CRASH")
        st["description"] = ("WASM compile status; TOOLING_CRASH only on a row admitted on a native "
                             "verdict (backend=native), where the crash is why a native verdict was "
                             "needed at all")
        schema.setdefault("allOf", []).append({
            "if": {"properties": {"validation": {"properties": {"backend": {"not": {"const": "native"}}}}},
                   "required": ["validation"]},
            "then": {"properties": {"validation": {"properties": {"compile": {"properties": {
                "status": {"const": "COMPILED"}}}}}}},
        })
        changes.append("validation.compile.status += TOOLING_CRASH (COMPILED re-imposed for every "
                       "non-native backend by an allOf branch)")

    def allow_native(node) -> bool:
        found = False
        if isinstance(node, dict):
            if isinstance(node.get("enum"), list) and "manifold" in node["enum"] \
                    and "native" not in node["enum"]:
                node["enum"].append("native")
                node.setdefault("description",
                                "manifold (primary) | cgal (Manifold mesh not watertight, CGAL is a "
                                "valid solid) | native (WASM crashed, admitted on the native STL probe)")
                found = True
            for value in node.values():
                found = allow_native(value) or found
        elif isinstance(node, list):
            for value in node:
                found = allow_native(value) or found
        return found

    # `backend` appears twice -- as the declared backend and inside compile.cache_parts (the cache
    # key's identity).  Both must learn the third value, or the key cannot describe its own row.
    if allow_native(validation):
        changes.append('backend enum += "native" (declared backend and compile.cache_parts)')

    if "geometry_warrant" not in vprops:
        vprops["geometry_warrant"] = {
            "enum": ["kernel", "kernel_native", "mesh_only"],
            "description": "how the geometry verdict was earned: kernel = the WASM render printed a "
                           "verdict; kernel_native = WASM printed only a PolySet census and the "
                           "native sweep supplied it; mesh_only = still a PolySet, admitted on STL "
                           "closure alone and never described as kernel-verified",
        }
        vprops["kernel_verdict"] = {"type": ["string", "null"]}
        vprops["native_kernel"] = {
            "type": ["object", "null"],
            "description": "native-CLI program verdict attached to an included row (PolySet gap)",
            "properties": NATIVE_KERNEL_PROPS,
            "required": ["id", "geometry_verdict", "bosl2_commit"],
            "additionalProperties": True,
        }
        changes.append("validation.geometry_warrant (enum) / kernel_verdict / native_kernel")

    if "native" not in vprops:
        # Rows admitted on a native verdict must carry it, or the dataset cannot say which toolchain
        # acquitted them.
        vprops["native"] = {
            "type": "object",
            "description": "native-CLI verdict for a row whose WASM compile crashed (torx)",
            "properties": {
                "verdict": {"type": "string"},
                "openscad_version": {"type": "string"},
                "openscad_build": {"type": "string"},
                "openscad_build_sha256": {"type": "string"},
                "bosl2_commit": {"type": "string"},
                "backend": {"type": "string"},
                "geometry_verdict": {"type": ["string", "null"]},
            },
            "required": ["verdict", "openscad_version", "openscad_build", "bosl2_commit", "backend"],
            "additionalProperties": True,
        }
        changes.append("validation.native (the native-CLI verdict a row was admitted on)")

    return changes


NATIVE_SCHEMA_FIELDS = ("geometry_warrant", "kernel_verdict", "native_kernel", "native")


def _shown(path: Path) -> str:
    try:
        return str(Path(path).relative_to(V.REPO))
    except ValueError:                 # a scratch data root (tests, alternate checkouts)
        return str(path)


def bootstrap_version(has_native: bool = False) -> None:
    """A new version inherits the newest published schema, then extends it if this build is native.

    The schema is versioned content, so it is copied rather than imported: a bump may legitimately
    add fields, and that edit has to be visible in the diff instead of happening silently in code.
    Extension is *convergent*: a draft left behind by a failed build is repaired rather than trusted,
    because that is exactly how the first v2.0.1 attempt produced a corpus the schema rejected.
    """
    DATA.mkdir(parents=True, exist_ok=True)
    target = DATA / "schema.json"
    if not target.exists():
        candidates = sorted((V.REPO / "data").glob("v*/schema.json"))
        if not candidates:
            raise SystemExit(f"no schema to inherit for v{V.VERSION} and none published; "
                             f"create {target} first")
        # Inherit from the newest *published* schema: a draft left behind by a failed build must not
        # become the parent of the next version's schema.
        published = [c for c in candidates
                     if V.manifest_status(c.parent / "manifest.sha256") == "published"]
        src = (published or candidates)[-1]
        target.write_bytes(src.read_bytes())
        print(f"schema inherited from {_shown(src)} -> {_shown(target)} "
              f"(review it: schema changes belong in the changelog)")

    schema = json.loads(target.read_text(encoding="utf-8"))
    changes = extend_schema_for_native(schema) if has_native else []
    if changes:
        V.write_json(target, schema, indent=2)
        print("schema extended for native verdicts:")
        for c in changes:
            print(f"  + {c}")
        print("  -> log this in docs/DATASET_CHANGELOG.md and docs/DATASET_SCHEMA.md")
    elif has_native:
        print(f"schema {_shown(target)} already declares the native fields (no change)")

    if has_native:
        # Catch schema drift here, before the corpus is written, instead of at G1 afterwards.
        vprops = schema["properties"]["validation"]["properties"]
        missing = [f for f in NATIVE_SCHEMA_FIELDS if f not in vprops]
        if missing or "native" not in vprops.get("backend", {}).get("enum", []):
            raise SystemExit(
                f"schema at {_shown(target)} does not allow what this build writes "
                f"(missing {missing or []}, backend enum {vprops.get('backend', {}).get('enum')}): "
                f"G1 would fail only after the whole corpus was built")
        if schema["properties"]["validation"].get("additionalProperties") is not False:
            raise SystemExit("validation.additionalProperties must stay false: relaxing it would hide "
                             "exactly the schema drift this check exists to catch")


def main() -> None:
    V.guard_frozen()
    # the two cache inputs are *content of this version*, not a private shortcut: stage them now,
    # with provenance, so the manifest can describe files the version actually owns
    staged_inputs = V.stage_manifest_inputs(V.DATA)
    seeded = V.seed_cache_from_published()
    if seeded:
        print("reproduction cache re-seeded from the published version:")
        for line in seeded:
            print(f"  {line}")
    native = native_index()
    native_prog = native_program_index()
    bootstrap_version(has_native=bool(native) or bool(native_prog))
    verd = V.verdicts()
    included, quarantine, pending, divergent, log = [], [], [], [], []
    warrants: Counter = Counter()
    disputes: list[dict] = []
    pending_all: set[str] = set()      # rows that needed a native verdict, before adoption moves them
    seen_program: dict[str, str] = {}
    counts: dict[str, Counter] = defaultdict(Counter)

    for source in ("main", "helical", "newnut"):
        recs = L.load_source(source)
        for index, rec in enumerate(recs):
            uid = V.uid_of(rec.code)
            comp = verd.get(uid, {}).get("compile", {})
            geo = verd.get(uid, {}).get("geometry", {})
            cgal = verd.get(uid, {}).get("cgal", {})

            dup_of = None
            if source == "newnut" and uid in seen_program:
                # new-nut ships 22 groups / 49 rows of the same program with re-worded prompts
                # (one group even repeats the prompt skeleton).  Resolved by collapsing to one
                # row per program; main/helical are left alone because there the code sharing is
                # the *designed* FA/EN twin structure (audit §2), not accidental repetition.
                dup_of = seen_program[uid]
            elif uid not in seen_program:
                seen_program[uid] = rec.record_id

            bucket, reason, detail, transforms = disposition(rec, verd.get(uid, {}), source, dup_of)
            native_block = None
            if bucket == "pending_native":
                pending_all.add(rec.record_id)
            if bucket == "pending_native" and rec.record_id in native:
                bucket, reason, detail = native_disposition(rec, comp, native[rec.record_id])
                native_block = native[rec.record_id]
            counts[source][bucket] += 1

            base = {
                "id": rec.record_id,
                "provenance": V.provenance(rec, index, transforms or None),
                "language": rec.language,
                "family": rec.family,
                "task_type": V.FAMILY_TASK.get(rec.family, "other"),
                "prompt": rec.prompt,
                "code": rec.code,
            }
            if bucket in ("include", "include_native"):
                backend = reason  # for includes, `reason` carries the declared backend name
                row = dict(base)
                nv_prog = native_prog.get(uid)
                warrant, kernel_verdict, native_kernel = geometry_warrant(comp, nv_prog, native_block)
                warrants[warrant] += 1
                if native_kernel is not None and native_kernel.get("evidence") == "against":
                    disputes.append({"uid": uid, "id": rec.record_id, **native_kernel})
                row.update({
                    "params": V.extract_params(rec.code),
                    "deps": {
                        "includes": sorted(rec.includes),
                        "external": sorted(rec.external_deps),
                        "bosl2": {"version": V.BOSL2_VERSION, "commit": V.BOSL2_COMMIT},
                        "openscad": (
                            {"version": "native", "build": native_block.get("openscad_build")}
                            if bucket == "include_native" else
                            {"version": "2025.01.19", "build": V.OPENSCAD_BUILD}),
                    },
                    "validation": {
                        "compile": {"status": comp.get("status"), "error_class": comp.get("error_class"),
                                    "warnings": comp.get("warnings", 0), "wall_ms": comp.get("wall_ms"),
                                    "cache_key": V.cache_key(rec.code, backend, native_block.get("openscad_build") if bucket == "include_native" else None),
                                    "cache_parts": V.cache_parts(backend, native_block.get("openscad_build") if bucket == "include_native" else None)},
                        "manifold": (
                            {"watertight": native_block.get("watertight"),
                             "n_bodies": native_block.get("n_bodies"),
                             "verdict": native_block.get("geometry_verdict")}
                            if bucket == "include_native" else
                            {"watertight": geo.get("watertight"), "n_bodies": geo.get("n_bodies"),
                             "verdict": geo.get("geometry_verdict")}),
                        # bbox/volume always belong to the declared backend (manifold, or CGAL when
                        # the Manifold mesh was not watertight but the CGAL one is; for a row
                        # admitted on a native verdict they come from the native STL)
                        "bbox": {"extents": (native_block.get("bbox_extents")
                                             if bucket == "include_native" else
                                             (cgal.get("bbox_extents") if backend == "cgal"
                                              else geo.get("bbox_extents")))},
                        "volume": {"mm3": (native_block.get("volume_mm3")
                                           if bucket == "include_native" else
                                           (cgal.get("volume_mm3") if backend == "cgal"
                                            else geo.get("volume_mm3")))},
                        "param_checks": [],           # filled by validate.py (G4)
                        "backend": backend,
                        **({"native": native_block} if bucket == "include_native" else {}),
                        # emitted once ANY native evidence exists, so a v2.0.0 reproduction is
                        # byte-identical to the published one (and the frozen schema still applies).
                        # Keyed on `native or native_prog`, not on the program sweep: the 236 torx
                        # verdicts are record-keyed, and gating on the program sweep left every one
                        # of them labelled mesh_only by G3's fallback despite being kernel_native.
                        **({"geometry_warrant": warrant, "kernel_verdict": kernel_verdict,
                            "native_kernel": native_kernel} if emits_warrant(native, native_prog) else {}),
                    },
                    "groups": {"program_uid": uid, "skeleton_id": L.skeleton_id(rec.prompt),
                               "twin_group": None},   # filled below (needs every row of the program)
                    "splits": {"split": None, "group_id": None},
                    "synthetic": False,
                })
                included.append(row)
                log.append({"id": rec.record_id, "outcome": "included", "reason": None,
                            "detail": f"backend={backend}",
                            "before": {"code_sha256": V.sha256(L.normalize_code(rec.code))},
                            "after": {"code_sha256": V.sha256(L.normalize_code(rec.code))},
                            "transforms": row["provenance"]["transforms"]})
            else:
                row = dict(base)
                row.update({"exclusion": {"reason": reason, "detail": detail,
                                          "program_uid": uid,
                                          "compile_status": comp.get("status"),
                                          "geometry_manifold": geo.get("geometry_verdict"),
                                          "geometry_cgal": cgal.get("geometry_verdict")}})
                if native_block:
                    row["native_verdict"] = native_block
                    row["exclusion"]["wasm_verdict"] = {"verdict": "TOOLCHAIN_CRASH",
                                                        "error_class": comp.get("error_class"),
                                                        "openscad_build": V.OPENSCAD_BUILD}
                if bucket == "quarantine":
                    quarantine.append(row)
                elif bucket == "divergent":
                    divergent.append(row)
                else:
                    pending.append(row)
                log.append({"id": rec.record_id, "outcome": bucket, "reason": reason, "detail": detail,
                            "before": {"code_sha256": V.sha256(L.normalize_code(rec.code))},
                            "after": None, "transforms": []})

    # twin group = a program shared by rows in more than one language (the designed FA/EN pair).
    # Computed over the included set so the id is stable for a given corpus.
    langs: dict[str, set] = defaultdict(set)
    for row in included:
        langs[row["groups"]["program_uid"]].add(row["language"])
    for row in included:
        uid_ = row["groups"]["program_uid"]
        if len(langs[uid_]) > 1:
            row["groups"]["twin_group"] = f"tw_{uid_[:12]}"

    # Signing off on native admission while holding no native evidence is the exact silent no-op that
    # produced a green "v2.0.1" identical to v2.0.0.  Refuse it here, not in prose.
    if V.ACCEPT_NATIVE and pending_all and not native:
        raise SystemExit(
            f"refusing to build with --accept-native: {len(pending_all)} rows need a native verdict and "
            f"{DATA.name}/native_results.jsonl holds none.\n"
            f"\n"
            f"  The native sweeps are on disk but were never ingested (or ingestion failed):\n"
            f"      python scripts/tasks.py native-ingest --version {V.VERSION}\n"
            f"      python scripts/tasks.py status          # must show the row count\n"
            f"\n"
            f"  A build without them is a legitimate corpus, but it is not a native-admitted one: drop\n"
            f"  --accept-native if that is what you meant.")

    V.write_jsonl(DATA / "dataset.jsonl", included)
    V.write_jsonl(DATA / "quarantine.jsonl", quarantine)
    V.write_jsonl(DATA / "pending_native.jsonl", pending)
    V.write_jsonl(DATA / "native_divergent.jsonl", divergent)

    # Coverage of the native sweep, so a partial run is visible in the build summary instead of
    # looking like ordinary pending rows.  v2.0.0 has no native verdicts at all -> zeros.
    covered = pending_all & set(native)
    native_coverage = {
        "pending_rows": len(pending_all),
        "native_verdicts": len(native),
        "covered": len(covered),
        "missing": sorted(pending_all - set(native)),
        "pending_ids": sorted(pending_all),
        "program_verdicts": len(native_prog),
        "accept_native": V.ACCEPT_NATIVE,
        "note": ("no native sweep in this version: these rows stay PENDING_NATIVE" if not native
                 else "every row that needed a native verdict has one" if pending_all and not (pending_all - set(native))
                 else "no rows needed a native verdict in this build" if not pending_all
                 else "INCOMPLETE: some pending rows have no native verdict"),
    }
    V.write_jsonl(DATA / "transform_log.jsonl", log)

    # ---- geometry triage (owner request: categorise before fixing) ------------------------
    triage = []
    for row in included + quarantine:
        uid_ = row["provenance"] and (V.uid_of(row["code"]))
        comp = verd.get(uid_, {}).get("compile", {})
        geo = verd.get(uid_, {}).get("geometry", {})
        cgal = verd.get(uid_, {}).get("cgal", {})
        if geo.get("geometry_verdict") in (None, "VALID"):
            continue      # not a geometry-suspect row
        if cgal.get("geometry_verdict") == "VALID":
            cat, action = "ENVIRONMENT_LIMITATION", "include with backend=cgal"
        elif cgal.get("geometry_verdict") in (None,):
            cat, action = "UNTESTED", "CGAL retest not finished"
        else:
            cat, action = "DEFECT_GEOMETRY", "quarantine (DEFECT_GEOMETRY)"
        triage.append({"id": row["id"], "family": row["family"], "program_uid": uid_,
                       "category": cat, "action": action,
                       "manifold": {"verdict": geo.get("geometry_verdict"), "watertight": geo.get("watertight"),
                                    "n_bodies": geo.get("n_bodies")},
                       "cgal": {"verdict": cgal.get("geometry_verdict"), "watertight": cgal.get("watertight"),
                                "n_bodies": cgal.get("n_bodies")}})
    triage_counts = dict(Counter(t["category"] for t in triage))
    V.write_json(DATA / "geometry_triage.json", {
        "question": "the 180 GEOMETRY_SUSPECT rows from audit §3, categorised before any fix",
        "categories": {
            "ENVIRONMENT_LIMITATION": "Manifold mesh not watertight, CGAL mesh is a valid solid -> "
                                      "kept, backend recorded per row",
            "DEFECT_GEOMETRY": "invalid under both backends -> quarantined, never deleted",
            "FIXABLE_DIMENSION_ERROR": "geometry valid but a dimension check fails; would need a code edit",
            "FIXABLE_PARAM_MISMATCH": "code and prompt disagree on a parameter; would need an edit",
        },
        "counts": triage_counts,
        "fixes_applied": 0,
        "fixable_found": 0,
        "rows": triage,
    })

    # Fail closed on any file this build read out of a version directory without the manifest naming
    # it.  Five defects in this project were exactly that, the last one silently dropping 236 rows
    # from a published corpus; a hand-kept list of inputs is a list that goes stale.
    undeclared = V.undeclared_inputs(DATA)
    if undeclared:
        published = V.manifest_status(DATA / "manifest.sha256") == "published"
        detail = "\n".join(f"  {u['path']}  (version-relative: {u['relative']})" for u in undeclared)
        if published:
            # a published version is immutable: its bytes cannot be fixed, so the finding is stated
            # in the summary and on stdout rather than turned into a failure of a reproduction
            print(f"UNDECLARED INPUTS in published {DATA.name} (cannot be fixed without a new version):\n{detail}")
        else:
            raise SystemExit(
                f"UNDECLARED INPUT(S): this build read files that {DATA.name}/manifest.sha256 does not "
                f"name, so their bytes are not pinned and the corpus could change under it:\n{detail}\n"
                f"  Fix: add each to V.MANIFEST_INPUTS (version-scoped) so it is staged byte-exact and "
                f"hashed, or stop reading it.")

    summary = {
        "version": V.VERSION,
        # Which machine produced these bytes.  Analytic expectations are computed with the platform's
        # libm, and glibc and MSVCRT can disagree by one ULP on sin/cos/sqrt; a corpus is therefore
        # reproducible to the bit *on the platform that built it*, and to within ~1 ULP across
        # platforms.  Recording the platform makes that a fact about the version instead of folklore.
        "cache_sources": staged_inputs,
        "build_host": {"system": platform.system(), "release": platform.release(),
                       "machine": platform.machine(), "python": platform.python_version(),
                       "libc": platform.libc_ver()[0] + " " + platform.libc_ver()[1]
                       if platform.libc_ver()[0] else ("msvcrt (Windows)" if os.name == "nt" else "unknown")},
        "geometry_triage": triage_counts,
        "sources": {s: dict(c) for s, c in counts.items()},
        "included": len(included),
        "quarantine": len(quarantine),
        "pending_native": len(pending),
        "native_divergent": len(divergent),
        "native_coverage": native_coverage,
        "geometry_warrant": dict(warrants),
        "forced_kernel_probes": sum(1 for r in native_prog.values() if r.get("kernel_probe")),
        "geometry_disputes": {"n": len(disputes), "examples": disputes[:5],
                              "note": ("native kernel verdicts that contradict the mesh-only "
                                       "admission; the row stays included on the evidence it was "
                                       "admitted on, and the dispute is escalated, not hidden")
                              if disputes else "none"},
        "quarantine_by_reason": dict(Counter(r["exclusion"]["reason"] for r in quarantine)),
        "pending_by_reason": dict(Counter(r["exclusion"]["reason"] for r in pending)),
        "divergent_by_reason": dict(Counter(r["exclusion"]["reason"] for r in divergent)),
        "included_by_family": dict(Counter(r["family"] for r in included).most_common()),
        "included_by_language": dict(Counter(r["language"] for r in included).most_common()),
        "included_by_backend": dict(Counter(r["validation"]["backend"] for r in included)),
        "unique_programs_included": len({r["groups"]["program_uid"] for r in included}),
        "fixes_applied": 0,
        "undeclared_inputs": undeclared,
    }
    V.write_json(DATA / "build_summary.json", summary, indent=2)
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
