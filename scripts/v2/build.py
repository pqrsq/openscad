"""Build data/v2.0.0/dataset.jsonl from the three sources, with per-record dispositions.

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
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import v2_lib as V  # noqa: E402
import lib_data as L  # noqa: E402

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


def main() -> None:
    verd = V.verdicts()
    included, quarantine, pending, log = [], [], [], []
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
            if bucket == "include":
                backend = reason  # for includes, `reason` carries the declared backend name
                row = dict(base)
                row.update({
                    "params": V.extract_params(rec.code),
                    "deps": {
                        "includes": sorted(rec.includes),
                        "external": sorted(rec.external_deps),
                        "bosl2": {"version": V.BOSL2_VERSION, "commit": V.BOSL2_COMMIT},
                        "openscad": {"version": "2025.01.19", "build": V.OPENSCAD_BUILD},
                    },
                    "validation": {
                        "compile": {"status": comp.get("status"), "error_class": comp.get("error_class"),
                                    "warnings": comp.get("warnings", 0), "wall_ms": comp.get("wall_ms"),
                                    "cache_key": V.cache_key(rec.code, backend),
                                    "cache_parts": V.cache_parts(backend)},
                        "manifold": {"watertight": geo.get("watertight"), "n_bodies": geo.get("n_bodies"),
                                     "verdict": geo.get("geometry_verdict")},
                        # bbox/volume always belong to the declared backend (manifold, or CGAL when
                        # the Manifold mesh was not watertight but the CGAL one is)
                        "bbox": {"extents": (cgal.get("bbox_extents") if backend == "cgal"
                                             else geo.get("bbox_extents"))},
                        "volume": {"mm3": (cgal.get("volume_mm3") if backend == "cgal"
                                           else geo.get("volume_mm3"))},
                        "param_checks": [],           # filled by validate.py (G4)
                        "backend": backend,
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
                if bucket == "quarantine":
                    quarantine.append(row)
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

    V.write_jsonl(DATA / "dataset.jsonl", included)
    V.write_jsonl(DATA / "quarantine.jsonl", quarantine)
    V.write_jsonl(DATA / "pending_native.jsonl", pending)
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
    (DATA / "geometry_triage.json").write_text(json.dumps({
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
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = {
        "version": V.VERSION,
        "geometry_triage": triage_counts,
        "sources": {s: dict(c) for s, c in counts.items()},
        "included": len(included),
        "quarantine": len(quarantine),
        "pending_native": len(pending),
        "quarantine_by_reason": dict(Counter(r["exclusion"]["reason"] for r in quarantine)),
        "pending_by_reason": dict(Counter(r["exclusion"]["reason"] for r in pending)),
        "included_by_family": dict(Counter(r["family"] for r in included).most_common()),
        "included_by_language": dict(Counter(r["language"] for r in included).most_common()),
        "included_by_backend": dict(Counter(r["validation"]["backend"] for r in included)),
        "unique_programs_included": len({r["groups"]["program_uid"] for r in included}),
        "fixes_applied": 0,
    }
    (DATA / "build_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
