"""Two verdicts per render: what the kernel says, and what the STL says.

WHY THIS MODULE EXISTS (owner smoke test, 2026-12-12, Windows 11 / OpenSCAD nightly)

    main:0009 rendered natively in 0.076 s: `manifold / NoError / Genus 0 / Vertices 1085 /
    Facets 2166`.  The STL it wrote -- and the OFF export too -- loads in trimesh as
    1061 vertices / 2166 faces, `is_watertight = False`, euler 26, **open_edges = 0**,
    nonmanifold_edges = 24.  OpenSCAD's CGAL keeps 1085 vertices and calls it manifold.

    The cause is not a hole.  Twenty-four coincident-but-topologically-distinct vertices get
    welded on export, so 24 edges end up shared by more than two faces.  A mesh with
    `open_edges == 0` is **closed**: every edge belongs to a surface.  `is_watertight` in
    trimesh additionally requires that every edge belongs to exactly *two* faces, so it
    reports `False` for a perfectly good solid that touches itself tangentially.

    So `is_watertight` is not a safe sole criterion, and it was the sole criterion for
    1,163 of the 2,295 compiled programs in the audit (they produced a raw PolySet, i.e. no
    kernel verdict at all) and for the 78 that were re-rendered with CGAL.  This module
    records both verdicts and only fails a solid when the *kernel* or the *closure* fails.

    The second finding is the other half of the same problem: a model whose top-level object
    is a `PolySet` (a direct `polyhedron()`, a 2-D object extruded without a render, ...) never
    goes through CGAL or Manifold, so OpenSCAD prints a vertex/facet census and *no topology
    verdict*.  Silence is not a pass.  `main:0064` (Gear) exported as "3D object (PolySet),
    Convex: no, Triangles: 4120" with an empty CGAL cache and was therefore "valid" only by
    mesh measurement.  Such rows are recorded as `POLYSET_UNVERIFIED` and are never counted
    as PASS by the retest runner or by `build.py`'s native disposition.

VERDICT VOCABULARY (geometry, most to least trustworthy)

    KERNEL_OK_WATERTIGHT     kernel says valid, mesh closed and watertight   -> admissible
    KERNEL_OK_WELDED_SEAM    kernel says valid, mesh closed (open_edges=0),
                             but some edges are shared by >2 faces          -> admissible,
                             this is the export artefact, and it is recorded as one
    MESH_KERNEL_DISAGREE     kernel says valid, mesh has open edges          -> escalate, not
                             admissible (either the export lost faces or the kernel lied)
    KERNEL_INVALID           the kernel itself reports an error              -> not admissible
    POLYSET_UNVERIFIED       no kernel verdict, mesh closed                  -> escalate
    POLYSET_OPEN             no kernel verdict, mesh has open edges          -> escalate
    KERNEL_SILENT            no recognisable top-level line at all           -> escalate
    EMPTY_OBJECT             nothing was produced                            -> not admissible
"""
from __future__ import annotations

import re
from pathlib import Path

# ---------------------------------------------------------------------------------------------
# kernel: what OpenSCAD's own geometry backend said.  The console text is the only channel the
# CLI gives us for a topology verdict, so it is parsed strictly -- an unknown shape of text is
# KERNEL_SILENT, never "probably fine".
# ---------------------------------------------------------------------------------------------
_TOP = re.compile(r"Top level object is (?:a 3D object(?: \((?P<kind>[^)]+)\))?|(?P<other>[^\n:]+))")
_STATUS = re.compile(r"Status:\s+(?P<status>\w+)")
_GENUS = re.compile(r"Genus:\s+(?P<genus>-?\d+)")
_SIMPLE = re.compile(r"Simple:\s+(?P<simple>yes|no)", re.I)
_VERTICES = re.compile(r"Vertices:\s+(?P<n>\d+)")
_FACETS = re.compile(r"Facets:\s+(?P<n>\d+)")
_TRIANGLES = re.compile(r"Triangles:\s+(?P<n>\d+)")
_CONVEX = re.compile(r"Convex:\s+(?P<convex>yes|no)", re.I)

KERNEL_MANIFOLD = "manifold"
KERNEL_CGAL = "cgal-nef"
KERNEL_POLYSET = "polyset"
KERNEL_NONE = "none"


def parse_kernel(text: str) -> dict:
    """Kernel verdict from OpenSCAD console output (stdout+stderr).

    `kernel` is one of manifold | cgal-nef | polyset | none.
    `valid` is True / False / None-able: None means *the backend did not say*, which is not a pass.
    """
    out: dict = {"kernel": KERNEL_NONE, "valid": None, "status": None, "genus": None,
                 "vertices": None, "facets": None, "triangles": None, "convex": None,
                 "top_line": None, "raw_verdict": "KERNEL_SILENT"}
    text = text or ""
    m = _TOP.search(text)
    if not m:
        if re.search(r"(top level object is empty|Current top level object is empty)", text, re.I):
            out["raw_verdict"] = "EMPTY_OBJECT"
            out["valid"] = False
        elif re.search(r"Current top level object is not a 3D object", text, re.I):
            out["raw_verdict"] = "NOT_3D"
            out["valid"] = False
        return out

    out["top_line"] = m.group(0).strip()
    kind = (m.group("kind") or "").strip().lower()
    other = (m.group("other") or "").strip().lower()
    if kind.startswith("manifold"):
        out["kernel"] = KERNEL_MANIFOLD
    elif kind.startswith("nef") or kind.startswith("cgal"):
        out["kernel"] = KERNEL_CGAL
    elif kind.startswith("polyset"):
        out["kernel"] = KERNEL_POLYSET
    elif other.startswith("empty"):
        out["raw_verdict"] = "EMPTY_OBJECT"
        out["valid"] = False
        return out
    elif "3d object" in m.group(0).lower():
        out["kernel"] = KERNEL_CGAL          # older builds print the bare form; CGAL is what follows
    else:
        out["raw_verdict"] = "NOT_3D"
        out["valid"] = False
        return out

    for key, rx in (("status", _STATUS), ("genus", _GENUS), ("vertices", _VERTICES),
                    ("facets", _FACETS), ("triangles", _TRIANGLES), ("convex", _CONVEX)):
        mm = rx.search(text)
        if mm:
            val = mm.group(1)
            out[key] = val if key in ("status", "convex") else int(val)

    if out["kernel"] == KERNEL_MANIFOLD:
        out["valid"] = (out["status"] or "").lower() in ("noerror", "no-error", "ok")
        out["raw_verdict"] = "KERNEL_OK" if out["valid"] else (out["status"] or "KERNEL_UNKNOWN")
    elif out["kernel"] == KERNEL_CGAL:
        sm = _SIMPLE.search(text)
        out["simple"] = (sm.group(1).lower() == "yes") if sm else None
        out["valid"] = True if out["simple"] else None      # CGAL prints Simple: yes/no
        out["raw_verdict"] = "KERNEL_OK" if out["valid"] else "KERNEL_UNVERIFIED"
    else:                                                   # PolySet: no verdict is printed at all
        out["valid"] = None
        out["raw_verdict"] = "POLYSET_UNVERIFIED"
    return out


# ---------------------------------------------------------------------------------------------
# mesh: what the exported triangle soup says.  Closure (open edges) is the property that
# matters; watertightness is reported for the record but is *not* the criterion.
# ---------------------------------------------------------------------------------------------
def mesh_metrics(mesh) -> dict:
    """Metrics for a loaded trimesh.Trimesh (welded/merged by the caller or not)."""
    import collections

    n_faces = int(len(mesh.faces))
    extents = mesh.extents.tolist() if len(mesh.vertices) else [0.0, 0.0, 0.0]
    edges = collections.Counter(map(tuple, mesh.edges_sorted)) if n_faces else {}
    open_edges = sum(1 for n in edges.values() if n == 1)
    nonmanifold = sum(1 for n in edges.values() if n > 2)
    return {
        "n_vertices": int(len(mesh.vertices)),
        "n_faces": n_faces,
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "euler_number": int(mesh.euler_number),
        "open_edges": open_edges,
        "nonmanifold_edges": nonmanifold,
        "closed": open_edges == 0 and n_faces > 0,
        "volume_mm3": round(float(abs(mesh.volume)), 4),
        "bbox_extents": [round(float(x), 4) for x in extents],
        "n_bodies": len(mesh.split(only_watertight=False)),
    }


def measure_stl(path: str | Path, weld: bool = True) -> dict:
    """Measure an STL on disk.  `weld` merges coincident vertices, which is what an STL means:
    STL stores no vertex sharing, so an unwelded load reports every edge as open."""
    import trimesh

    p = Path(path)
    if not p.exists() or p.stat().st_size == 0:
        return {"geometry_verdict": "EMPTY_OBJECT", "n_faces": 0, "open_edges": 0,
                "nonmanifold_edges": 0, "watertight": False, "closed": False}
    mesh = trimesh.load_mesh(str(p))
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(tuple(mesh.dump()))
    if weld and len(mesh.vertices):
        mesh.merge_vertices()
    out = mesh_metrics(mesh)
    if out["n_faces"] == 0 or max(out["bbox_extents"]) <= 0:
        out["geometry_verdict"] = "EMPTY_OBJECT"
    return out


# ---------------------------------------------------------------------------------------------
def classify(kernel: dict, mesh: dict) -> dict:
    """Combine the two verdicts.  Returns the row fields the runner and build.py consume.

    `geometry_verdict` is "VALID" only when a kernel verdict says the solid is valid *and* the
    mesh is closed -- i.e. both sides agree the object is a solid.  Everything else is a named
    non-pass that has to be escalated or quarantined explicitly.
    """
    k = kernel.get("kernel")
    mesh_ok = bool(mesh.get("n_faces")) and bool(mesh.get("closed"))

    if mesh.get("geometry_verdict") == "EMPTY_OBJECT" or not mesh.get("n_faces"):
        return {"geometry_verdict": "EMPTY_OBJECT", "mesh_verdict": "EMPTY",
                "kernel_verdict": kernel.get("raw_verdict"),
                "reason": "no triangles were produced"}

    if k == KERNEL_POLYSET:
        v = "POLYSET_UNVERIFIED" if mesh_ok else "POLYSET_OPEN"
        return {"geometry_verdict": v, "mesh_verdict": "CLOSED" if mesh_ok else "OPEN",
                "kernel_verdict": "POLYSET_UNVERIFIED",
                "reason": "the top-level object is a raw PolySet: no kernel topology verdict was "
                          "produced, so the STL is the only evidence and it is not sufficient"}
    if kernel.get("valid") is False:
        return {"geometry_verdict": "KERNEL_INVALID", "mesh_verdict": "CLOSED" if mesh_ok else "OPEN",
                "kernel_verdict": kernel.get("raw_verdict"),
                "reason": f"the kernel rejected the solid ({kernel.get('status') or kernel.get('raw_verdict')})"}
    if kernel.get("valid") is None:
        return {"geometry_verdict": "KERNEL_SILENT", "mesh_verdict": "CLOSED" if mesh_ok else "OPEN",
                "kernel_verdict": kernel.get("raw_verdict"),
                "reason": "the render produced no recognisable top-level verdict; silence is not a pass"}

    if not mesh_ok:
        return {"geometry_verdict": "MESH_KERNEL_DISAGREE", "mesh_verdict": "OPEN",
                "kernel_verdict": kernel.get("raw_verdict"),
                "reason": f"the kernel accepted the solid but the export has "
                          f"{mesh.get('open_edges')} open edges"}
    welded = bool(mesh.get("nonmanifold_edges")) and not mesh.get("watertight")
    return {"geometry_verdict": "VALID",
            "mesh_verdict": "WELDED_SEAM" if welded else ("WATERTIGHT" if mesh.get("watertight") else "CLOSED"),
            "kernel_verdict": kernel.get("raw_verdict"),
            "reason": ("kernel valid; STL closed but not 2-manifold (welded coincident vertices on "
                       "export) -- admissible, the kernel verdict governs" if welded
                       else "kernel valid and mesh watertight")}


def is_pass(classified: dict) -> bool:
    """A row may only be counted as a pass when both sides agree it is a solid."""
    return classified.get("geometry_verdict") == "VALID"
