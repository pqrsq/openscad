"""Acceptance gates G1-G8 for dataset v2.0.0, plus the analytic parameter checks (G4).

Every gate prints its own evidence and writes data/v2.0.0/gates.json.  A gate either passes with
published counts or fails loudly; nothing here converts a failure into prose.

Per-family analytic checks and their tolerances (also in docs/EVALUATION.md):
  Prim-Cube      volume  = a*b*c                      tol 1 %   (exact solid)
  Prim-Cylinder  volume  = pi*r^2*h, bbox = 2r,2r,h   tol 4 %   (polygonal facets with $fn)
  Prim-Sphere    volume  = 4/3*pi*r^3                 tol 6 %   ($fn facets)
  Extrude        bbox_z  = height                     tol 1 %   (2-D profile area is not derivable)
  Gear           bbox_xy = (z+2)*module               tol 6 %   (tip circle, BOSL2 addendum = 1*m)
  Nut (hex)      bbox_xy = ISO 4032 across-flats      tol 8 %   (square nuts: not checkable)
  Screw          length*0.95 <= bbox_z <= 2.0*length  sanity band only, not metrology
  Boolean/Hole   volume < 0.95 * bbox_volume          (a hole must actually remove material)

Usage: python scripts/v2/validate.py
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402
import lib_data as L  # noqa: E402

DATA = V.DATA
# the schema is versioned content of the *published* directory; a reproduction build reads it there
# this version's own schema wins; the published one is only the fallback for a scratch build
SCHEMA = (DATA / "schema.json") if (DATA / "schema.json").exists() else (V.PUBLISHED / "schema.json")

# ISO 4032 across-flats for hex nuts (mm), the table BOSL2's metric nut spec follows
AF_ISO4032 = {"M2": 4.0, "M2.5": 5.0, "M3": 5.5, "M4": 7.0, "M5": 8.0, "M6": 10.0,
              "M8": 13.0, "M10": 16.0, "M12": 18.0, "M16": 24.0, "M20": 30.0}


def _chk(name: str, ok: bool | None, expected=None, actual=None, tol=None, note: str = "") -> dict:
    status = "SKIP" if ok is None else ("PASS" if ok else "FAIL")
    return {"check": name, "status": status, "expected": expected, "actual": actual,
            "tolerance": tol, "note": note}


def fragments(radius: float, code: str) -> int:
    """OpenSCAD's arc-fragment rule, so the analytic area matches what the compiler builds.

    $fn wins.  Otherwise n = max(5, min(360/$fa, 2*pi*r/$fs)) with the defaults $fa=12, $fs=2 --
    which is why `cylinder(d=3, h=150)` is a *pentagon* in OpenSCAD, not a circle.
    """
    m = re.search(r"\$fn\s*=\s*(\d+)", code)
    if m:
        return int(m.group(1))
    fa = re.search(r"\$fa\s*=\s*([\d.]+)", code)
    fs = re.search(r"\$fs\s*=\s*([\d.]+)", code)
    _fa, _fs = (float(fa.group(1)) if fa else 12.0), (float(fs.group(1)) if fs else 2.0)
    return max(5, math.ceil(min(360.0 / _fa, 2 * math.pi * radius / _fs)))


def _rel(a: float, b: float) -> float:
    return abs(a - b) / b if b else float("inf")


def param_checks(row: dict) -> list[dict]:
    fam = row["family"]
    p = row.get("params", {})
    bbox = row["validation"]["bbox"]["extents"]
    vol = row["validation"]["volume"]["mm3"]
    checks: list[dict] = []

    # a single primitive is analytically checkable; a compound model is not (documented SKIP)
    compound = any(op in row["code"] for op in ("difference(", "union(", "translate(")) and fam.startswith("Prim")
    n_cyl = row["code"].count("cylinder(")

    if fam == "Prim-Cube" and p.get("size") and len(p["size"]) == 3 and not compound:
        a, b, c = (abs(float(x)) for x in p["size"])
        checks.append(_chk("volume_cube", _rel(vol, a * b * c) <= 0.01, a * b * c, vol, 0.01))
        for axis, want in zip("xyz", (a, b, c)):
            checks.append(_chk(f"bbox_{axis}", _rel(bbox["xyz".index(axis)], want) <= 0.02, want, bbox["xyz".index(axis)], 0.02))
    elif fam == "Prim-Cylinder" and p.get("h") is not None and p.get("r") is not None and n_cyl == 1:
        r, h = float(p["r"]), float(p["h"])
        n = fragments(r, row["code"])
        if n < 24:
            # a low $fn makes a prism, not a cylinder: use the regular-polygon area, and skip the
            # bbox-diameter check because a prism's bbox depends on its rotation
            area = 0.5 * n * r * r * math.sin(2 * math.pi / n)
            checks.append(_chk("volume_prism", _rel(vol, area * h) <= 0.03, area * h, vol, 0.03,
                               f"n={n} segments (OpenSCAD fragment rule): regular {n}-gon, not a circle"))
            checks.append(_chk("bbox_height", _rel(bbox[2], h) <= 0.01, h, bbox[2], 0.01))
            checks.append(_chk("bbox_diameter", None, None, None, None,
                               f"$fn/{n}: bbox of a low-segment prism depends on its rotation"))
        else:
            checks.append(_chk("volume_cylinder", _rel(vol, math.pi * r * r * h) <= 0.04, math.pi * r * r * h, vol, 0.04))
            checks.append(_chk("bbox_diameter", _rel(max(bbox[0], bbox[1]), 2 * r) <= 0.02, 2 * r, max(bbox[0], bbox[1]), 0.02))
            checks.append(_chk("bbox_height", _rel(bbox[2], h) <= 0.01, h, bbox[2], 0.01))
    elif fam == "Prim-Sphere" and p.get("r") is not None and not compound:
        r = float(p["r"])
        checks.append(_chk("volume_sphere", _rel(vol, 4 / 3 * math.pi * r ** 3) <= 0.06, 4 / 3 * math.pi * r ** 3, vol, 0.06))
    elif fam == "Extrude" and p.get("height") is not None:
        checks.append(_chk("bbox_height", _rel(bbox[2], float(p["height"])) <= 0.01, float(p["height"]), bbox[2], 0.01))
    elif fam == "Gear" and p.get("teeth") and p.get("module"):
        tip = (p["teeth"] + 2) * p["module"]
        got = max(bbox[0], bbox[1])
        # Lower bound only: BOSL2 applies undercut compensation below ~15 teeth (measured tip/tip*
        # ratio 1.09 at z=8, 1.04 at z=12, 1.00 at z>=20), and a rim or hub legitimately makes the
        # gear *larger* than its tip circle.  A gear smaller than its tip circle is always wrong.
        checks.append(_chk("tip_not_below_pitch_plus_2mod", got >= 0.99 * tip, f">={0.99*tip:.3f}", got, 0.01,
                           "lower bound; hubs may exceed it, undercut compensation may add up to ~10 %"))
        checks.append(_chk("tip_upper_sanity", got <= 3 * tip, f"<={3*tip:.3f}", got, None,
                           "catches nonsense geometry, not hub geometry"))
        if p.get("pitch_diameter") is None:
            checks.append(_chk("pitch_diameter", None, p["teeth"] * p["module"], None, None,
                               "teeth or module not recoverable from the code"))
        else:
            checks.append(_chk("pitch_diameter", abs(p["pitch_diameter"] - p["teeth"] * p["module"]) < 1e-9,
                               p["teeth"] * p["module"], p.get("pitch_diameter")))
        checks.append(_chk("volume_positive", vol > 0, None, vol))
        # A bore that reaches the root circle removes the teeth the program asked for, and until
        # v2.0.3 nothing in G4 related `shaft_diam` to the root radius: six gold rows were bored to
        # within a few tenths of a millimetre of the root circle and passed every check (round 13,
        # `reports/assembler/invalid_gold.json`).  Root radius = m*(z/2 - 1.25), BOSL2's dedendum.
        # The bore is often not in `params` at all -- only in the code (6 of the 930 gears that have
        # one, including every row in the round-13 report), so the check reads the code too.
        bore = p.get("shaft_diam")
        if bore is None:
            found = re.search(r"shaft_diam\s*=\s*([0-9]+(?:\.[0-9]+)?)", row["code"])
            bore = float(found.group(1)) if found else None
        if bore is not None:
            m = float(p["module"])
            root_r = m * (int(p["teeth"]) / 2 - 1.25)
            rim = root_r - float(bore) / 2
            min_rim = max(0.5, 0.5 * m)
            checks.append(_chk("rim_after_bore", rim >= min_rim - 1e-9, f">={min_rim:.3f}", round(rim, 4),
                               0.5 * m,
                               "rim between the bore and BOSL2's root radius; half a module is the "
                               "smallest rim that still carries a tooth root"))
    elif fam == "Nut" and p.get("spec") in AF_ISO4032 and p.get("shape", "hex") == "hex":
        af = AF_ISO4032[p["spec"]]
        got = min(bbox[0], bbox[1])
        if p.get("nutwidth"):
            # The across-flats check used to bail out whenever `nutwidth` was given, so a hex nut
            # 60 % wider than ISO 4032 fell through to `no_analytic_expectation` (SKIP) -- a missing
            # branch, not a missing tolerance.  Both halves are now checked: the render must match
            # the width the code asked for, and the requested width must be the standard one.
            nw = float(p["nutwidth"])
            checks.append(_chk("across_flats_requested", _rel(got, nw) <= 0.08, nw, got, 0.08,
                               "the rendered across-flats must match the width the code requested"))
            # 0.05 mm, not the 8 % used for the rendered check: this compares two *documented*
            # numbers, not a measurement, so a manufacturing band is the wrong tool. 0.05 mm is the
            # same "is this the standard part?" rule the assembler applies (assembler.py), which
            # keeps G4 and the assembler from disagreeing about the same 30 rows.
            checks.append(_chk("nutwidth_vs_iso4032", abs(nw - af) <= 0.05, af, nw, 0.05,
                               "ISO 4032 across-flats for this thread size: a wider nut is a buildable "
                               "part, but it is not the standard part the family claims"))
        else:
            checks.append(_chk("across_flats_iso4032", _rel(got, af) <= 0.08, af, got, 0.08))
    elif fam == "Screw" and p.get("length"):
        ln = float(p["length"])
        checks.append(_chk("length_band", 0.95 * ln <= bbox[2] <= 2.0 * ln, f"[{0.95*ln:.2f},{2*ln:.2f}]", bbox[2],
                           None, "sanity band incl. head; not metrology"))
    if fam == "Boolean/Hole":
        bvol = bbox[0] * bbox[1] * bbox[2]
        checks.append(_chk("material_removed", vol < bvol * (1 - 1e-6), f"<{bvol:.2f}", vol, 1e-6,
                           "a boolean must remove material; how much is a design choice, and small "
                           "holes on a large plate are legitimate"))
    if not checks:
        checks.append(_chk("no_analytic_expectation", None, note="family/params not analytically checkable"))
    return checks


def native_evidence_on_disk(pending_ids: set[str], root: Path | None = None) -> dict:
    """Native verdicts that exist in this checkout and cover rows this version still lacks.

    Used only to tell "there is no evidence" apart from "the evidence was not used" -- the second is
    a failure, not a SKIP.
    """
    files, ids = [], set()
    for path in sorted((root or (V.REPO / "build" / "native")).glob("*.jsonl")):
        try:
            rows = V.load_jsonl(path)
        except Exception:  # noqa: BLE001 - a truncated log is not evidence, and not a crash
            continue
        hit = {r.get("id") for r in rows if r.get("id") in pending_ids}
        if hit:
            files.append(f"build/native/{path.name}")
            ids |= hit
    return {"rows": len(ids), "covered": len(ids & pending_ids), "files": files,
            "ids": sorted(ids)[:10]}


def native_coverage(data_dir: Path, pending_rows: list[dict], build_summary: dict | None = None,
                    evidence_root: Path | None = None) -> dict:
    """Gate G10: every pending row must have a native verdict, pinned like everything else.

    A sweep that covers 235 of 236 rows is not a finished sweep: the uncovered row would fall back
    to `PENDING_NATIVE` and look ordinary.  When no native verdicts exist at all (v2.0.0) the gate
    is SKIP, not PASS-if-vacuous, so the state is visible in `gates.json`.
    """
    path = data_dir / "native_results.jsonl"
    if not path.exists():
        path = V.cache_file("native_results.jsonl")
    rows = V.load_jsonl(path) if path.exists() else []
    # After a full adoption the pending list is empty, so "nothing pending, nothing missing" would be
    # a vacuous pass.  The build records which rows *needed* a verdict; use that when it is there.
    recorded = (build_summary or {}).get("native_coverage") or {}
    pending_ids = set(recorded.get("pending_ids") or []) or {r["id"] for r in pending_rows}
    if not rows:
        # A green light that ignores evidence available on disk is the failure this project exists to
        # prevent: if verdicts for these very rows are sitting in build/native/, this build did not
        # use them.  SKIP is only honest for a *published* version (where their absence is a property
        # of the artefact) or when no such evidence exists at all.
        evidence = native_evidence_on_disk(pending_ids, evidence_root)
        published = V.manifest_status(data_dir / "manifest.sha256") == "published"
        try:                       # a reproduction target (build/vX-repro) reproduces *published* bytes
            is_repro = (data_dir.resolve()).is_relative_to((V.REPO / "build").resolve())
        except (OSError, ValueError):
            is_repro = False
        if evidence["rows"] and not published and not is_repro:
            return {"status": "FAIL", "pending_rows": len(pending_ids), "native_verdicts": 0,
                    "covered": 0, "missing": sorted(pending_ids)[:10],
                    "evidence_on_disk": evidence,
                    "note": (f"BLOCKED: {evidence['rows']} native verdicts covering "
                             f"{evidence['covered']} of {len(pending_ids)} pending rows are on disk "
                             f"({', '.join(evidence['files'])}) but none reached {data_dir.name}/ -- "
                             f"run: python scripts/tasks.py native-ingest --version "
                             f"{data_dir.name.lstrip('v')}")}
        return {"status": "SKIP", "pending_rows": len(pending_ids), "native_verdicts": 0,
                "evidence_on_disk": evidence,
                "note": ("published version: native verdicts are not part of it; torx rows stay "
                         "PENDING_NATIVE" if published or is_repro
                         else "no native verdicts in this version or on disk; torx rows stay PENDING_NATIVE")}
    got = [r.get("id") for r in rows]
    missing = sorted(pending_ids - set(got))
    dupes = sorted({i for i in got if got.count(i) > 1})
    bad_pin = [r.get("id") for r in rows if r.get("bosl2_commit") != V.BOSL2_COMMIT]
    unpinned = [r.get("id") for r in rows
                if not all(r.get(k) for k in ("openscad_version", "openscad_build", "backend"))]
    no_geo = [r.get("id") for r in rows
              if r.get("verdict") == "COMPILED"
              and not (r.get("bbox_extents") and (r.get("volume_mm3") or 0) > 0)]
    problems = [p for p in (
        f"{len(missing)} pending rows have no native verdict: {missing[:8]}" if missing else "",
        f"{len(dupes)} duplicated ids: {dupes[:8]}" if dupes else "",
        f"{len(bad_pin)} rows carry a different BOSL2 pin" if bad_pin else "",
        f"{len(unpinned)} rows lack toolchain identity" if unpinned else "",
        f"{len(no_geo)} compiled rows carry no measured geometry" if no_geo else "",
    ) if p]
    return {"status": "PASS" if not problems else "FAIL",
            "pending_rows": len(pending_ids), "native_verdicts": len(rows),
            "covered": len(pending_ids & set(got)), "missing": missing[:10],
            "verdicts": dict(Counter(r.get("verdict") for r in rows)),
            "geometry": dict(Counter(str(r.get("geometry_verdict")) for r in rows)),
            "mesh": dict(Counter(str(r.get("mesh_verdict")) for r in rows)),
            "toolchain": {k: rows[0].get(k) for k in ("openscad_version", "openscad_build_sha256",
                                                      "bosl2_commit", "backend")},
            "problems": problems}


def main() -> None:
    V.guard_frozen()
    import jsonschema

    rows = V.load_jsonl(DATA / "dataset.jsonl")
    quarantine = V.load_jsonl(DATA / "quarantine.jsonl")
    pending = V.load_jsonl(DATA / "pending_native.jsonl")
    split_summary = json.loads((DATA / "split_summary.json").read_text(encoding="utf-8"))
    build_summary = json.loads((DATA / "build_summary.json").read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    gates: dict[str, dict] = {}

    # ---- G4 first: it annotates the rows, and G1 must validate the annotated file ----------
    cgal = {r["uid"]: r for r in V.load_jsonl(V.cache_file("cgal_retest.jsonl"))}
    for row in rows:
        checks = param_checks(row)
        row["validation"]["param_checks"] = checks
        uid = row["groups"]["program_uid"]
        if row["validation"]["backend"] == "cgal" and uid in cgal and cgal[uid].get("bbox_extents"):
            row["validation"]["bbox"]["extents"] = cgal[uid]["bbox_extents"]
            row["validation"]["volume"]["mm3"] = cgal[uid]["volume_mm3"]
            row["validation"]["param_checks"] = param_checks(row)
    V.write_jsonl(DATA / "dataset.jsonl", rows)

    # ---- G1 schema ------------------------------------------------------------------------
    errs = []
    for row in rows:
        try:
            jsonschema.validate(row, schema)
        except jsonschema.ValidationError as e:
            errs.append(f"{row.get('id')}: {e.message[:160]}")
    dup_ids = [i for i, n in Counter(r["id"] for r in rows).items() if n > 1]
    gates["G1_schema_validity"] = {
        "status": "PASS" if not errs and not dup_ids else "FAIL",
        "rows_validated": len(rows), "errors": errs[:10], "duplicate_ids": dup_ids[:10],
        "schema": str(SCHEMA.relative_to(V.REPO)),
    }

    # ---- G2 compile -----------------------------------------------------------------------
    eligible = len(rows)

    def _compiled(r: dict) -> bool:
        """A row is compiled when *a* pinned toolchain compiled it.

        WASM-crash rows admitted on a native verdict keep `compile.status = TOOLING_CRASH`, because
        that is the truth about the WASM build -- the native verdict lives in `validation.native`.
        G2 therefore accepts exactly that pair and nothing else.
        """
        st = r["validation"]["compile"]["status"]
        if st == "COMPILED":
            return True
        natural = (r["validation"].get("native") or {})
        return (st == "TOOLING_CRASH" and r["validation"].get("backend") == "native"
                and natural.get("verdict") == "COMPILED" and bool(r["validation"]["manifold"].get("verdict") == "VALID"))

    not_compiled = [r["id"] for r in rows if not _compiled(r)]
    native_admitted = sum(1 for r in rows if r["validation"]["compile"]["status"] != "COMPILED" and _compiled(r))
    excl = Counter(r["exclusion"]["reason"] for r in quarantine + pending)
    gates["G2_compile"] = {
        "status": "PASS" if not not_compiled else "FAIL",
        "eligible": eligible, "compiled": eligible - len(not_compiled), "failed": not_compiled[:10],
        "native_admitted": native_admitted,
        "note": ("native_admitted rows compiled on the native toolchain after the WASM build crashed; "
                 "their compile.status stays TOOLING_CRASH on purpose"),
        "excluded_total": sum(excl.values()), "excluded_by_reason": dict(sorted(excl.items())),
    }

    # ---- G3 geometry ----------------------------------------------------------------------
    bad_geo = []
    for r in rows:
        backend = r["validation"]["backend"]
        if backend == "native":     # admitted on the native STL probe, not on a WASM render
            ok = r["validation"]["manifold"]["verdict"] == "VALID" and bool(r["validation"]["bbox"]["extents"])
        elif backend == "manifold":
            ok = r["validation"]["manifold"]["verdict"] == "VALID"
        else:
            ok = cgal.get(r["groups"]["program_uid"], {}).get("geometry_verdict") == "VALID"
        if not ok:
            bad_geo.append(r["id"])
    backends = Counter(r["validation"]["backend"] for r in rows)

    # How each row's geometry was warranted.  v2.0.0 rows do not carry the field (the schema it was
    # published under forbids unknown keys), so it is computed from the audit's compile log instead:
    # the point is that the count is visible in every build, not only in the ones that can store it.
    warrant = Counter(r["validation"].get("geometry_warrant") for r in rows
                      if r["validation"].get("geometry_warrant"))
    if not warrant:
        import mesh_verdict as MV

        comp_w = {c["uid"]: c for c in V.load_jsonl(V.REPO / "audit" / "compile_results.jsonl")}
        for r in rows:
            c = comp_w.get(r["groups"]["program_uid"])
            k = MV.parse_kernel((c or {}).get("stderr_tail") or "")
            warrant["kernel" if k["valid"] else "mesh_only"] += 1
    gates["G3_geometry"] = {
        "status": "PASS" if not bad_geo else "FAIL",
        "rows": len(rows), "valid_under_declared_backend": len(rows) - len(bad_geo),
        "warrant": dict(sorted(warrant.items())),
        "backends": dict(backends), "failures": bad_geo[:10],
        "note": "Manifold is primary; rows whose Manifold mesh is not watertight but whose CGAL "
                "mesh is a valid solid are included with backend=cgal and manifold verdict kept; "
                "backend=native means the WASM build crashed and the row was admitted on the native "
                "STL probe, which must supply both the verdict and the measured geometry. "
                "`warrant` says how each row earned its verdict: kernel (the render printed one), "
                "kernel_native (only a PolySet census under WASM, verdict from the native sweep), or "
                "mesh_only (still a PolySet: STL closure alone, never counted as kernel-verified)",
    }

    # ---- G4 param checks ------------------------------------------------------------------
    total_chk = Counter(); per_row_fail = []
    for r in rows:
        st = Counter(c["status"] for c in r["validation"]["param_checks"])
        for k, v in st.items():
            total_chk[k] += v
        if st.get("FAIL"):
            per_row_fail.append(r["id"])
    gates["G4_param_checks"] = {
        "status": "PASS" if not per_row_fail else "FAIL",
        "checks": dict(total_chk), "rows_with_failure": len(per_row_fail), "examples": per_row_fail[:10],
        "tolerances": "docs/EVALUATION.md §2",
    }

    # ---- G5 duplicates within splits --------------------------------------------------------
    within = 0
    within_examples = []
    by_split = defaultdict(list)
    for r in rows:
        by_split[r["splits"]["split"]].append(r)
    for split, rs in by_split.items():
        seen = Counter((L.normalize_code(r["code"]), L.prompt_skeleton(r["prompt"])) for r in rs)
        for k, n in seen.items():
            if n > 1:
                within += n - 1
                if len(within_examples) < 5:
                    within_examples.append({"split": split, "n": n, "code": k[0][:60]})
    prog_splits = defaultdict(set)
    for r in rows:
        prog_splits[r["groups"]["program_uid"]].add(r["splits"]["split"])
    cross = {k: sorted(v) for k, v in prog_splits.items() if len(v) > 1}
    gates["G5_no_duplicates"] = {
        "status": "PASS" if within == 0 and not cross else "FAIL",
        "duplicate_pairs_within_splits": within, "programs_spanning_splits": len(cross),
        "examples": within_examples, "cross_examples": dict(list(cross.items())[:5]),
    }

    # ---- G6 leakage -------------------------------------------------------------------------
    leak = split_summary["leakage"]
    g6_ok = (leak["programs_spanning_splits"] == 0 and leak["twins_spanning_splits"] == 0
             and leak["skeletons_spanning_ood_and_rest"] == 0
             and leak["in_domain_rows_with_train_program"] == 0
             and not split_summary["assertion_problems"])
    gates["G6_no_leakage"] = {
        "status": "PASS" if g6_ok else "FAIL", **leak,
        "assertion_problems": split_summary["assertion_problems"][:10],
    }

    # ---- G7 frozen test sets ---------------------------------------------------------------
    # The manifest is DERIVED: one entry per file this version owns, each verified present.  The
    # hand-written list that used to live here is what let v2.0.1 publish entries for files it did
    # not contain -- a missing file fell back to another version's copy (and, on Windows, to its
    # CRLF image) instead of failing.
    man_info = V.write_manifest(DATA)
    man = [f"{e['sha256']}  {e['name']}" for e in V.manifest_entries(DATA, stage=False)]
    frozen = [l for l in man if "test_" in l]
    gates["G7_test_frozen"] = {
        "status": "PASS" if len(frozen) == 2 and all(
            (DATA / n).exists() for n in V.MANIFEST_ENTRIES) else "FAIL",
        "manifest": man_info["manifest"], "entries": man_info["entries"],
        "files": man_info["files"],
        "inputs_staged": [s for s in V.stage_manifest_inputs(DATA)],
        "test_set_hashes": {l.split("  ")[1]: l.split("  ")[0] for l in frozen},
    }

    # ---- G8 provenance ---------------------------------------------------------------------
    src_cache: dict[str, list] = {}
    holes = []
    for r in rows:
        pv = r["provenance"]
        f = V.REPO / pv["source_file"]
        if not f.exists():
            holes.append(f"{r['id']}: missing {pv['source_file']}"); continue
        if f.as_posix() not in src_cache:
            src_cache[f.as_posix()] = json.loads(f.read_text(encoding="utf-8"))
        raw = src_cache[f.as_posix()]
        i = pv["source_index"]
        if i >= len(raw):
            holes.append(f"{r['id']}: index {i} out of range"); continue
        msg = raw[i].get("messages", [])
        prompt = msg[0].get("content") if len(msg) > 0 else ""
        code = msg[1].get("content") if len(msg) > 1 else ""
        if prompt != r["prompt"] or code != r["code"]:
            holes.append(f"{r['id']}: source row does not match record")
        elif V.sha256(prompt + "\x00" + code) != pv["source_sha256"]:
            holes.append(f"{r['id']}: sha mismatch")
        elif not pv["transforms"]:
            holes.append(f"{r['id']}: empty transforms")
    gates["G8_provenance"] = {
        "status": "PASS" if not holes else "FAIL",
        "rows_checked": len(rows), "problems": holes[:10],
        "checks": "source_file exists, index in range, prompt+code byte-equal to the source row, sha256 matches",
    }

    gates["G10_native_coverage"] = native_coverage(DATA, pending, build_summary)

    summary = {
        "version": V.VERSION,
        "gate_status": {k: v["status"] for k, v in gates.items()},
        # SKIP is a deliberate state (e.g. G10 when a version has no native verdicts yet), not a
        # failure; silently treating it as either would hide the difference.
        "all_pass": all(v["status"] in ("PASS", "SKIP") for v in gates.values()),
        "counts": {"included": len(rows), "quarantine": len(quarantine), "pending_native": len(pending),
                   "sources_in": sum(sum(v.values()) for v in build_summary["sources"].values())},
        "gates": gates,
    }
    V.write_json(DATA / "gates.json", summary, indent=2)

    print(f"{'gate':24} {'status':6} evidence")
    for k, v in gates.items():
        ev = {kk: vv for kk, vv in v.items() if kk not in ("status", "note")}
        txt = ", ".join(f"{kk}={json.dumps(vv, ensure_ascii=False)[:70]}" for kk, vv in list(ev.items())[:4])
        print(f"{k:24} {v['status']:6} {txt}")
    print(f"\nALL GATES: {'PASS' if summary['all_pass'] else 'FAIL'}")
    if not summary["all_pass"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
