"""tests for the kernel+mesh geometry verdict (owner smoke test findings, 2026-12-12).

The two regressions this file locks down:

    1. `trimesh.is_watertight` is not a safe criterion for G3.  main:0009 is `manifold / NoError`
       with open_edges = 0 and 24 non-manifold edges, because 24 coincident-but-distinct vertices
       are welded on export.  A closed mesh with edges shared by >2 faces is a valid solid with a
       tangential contact, not a hole -- and the audit reclassified 78 such programs into CGAL.
    2. A PolySet top-level object produces no kernel verdict at all (main:0064: "3D object
       (PolySet), Convex: no, Triangles: 4120", CGAL cache empty).  Silence must not be a pass.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import mesh_verdict as MV  # noqa: E402

# verbatim from the owner's smoke test, 2026-12-12, OpenSCAD nightly 2026.12.12 on Windows 11
MAIN_0009_KERNEL = """Geometries in cache: 14
Geometry cache size in bytes: 385528
CGAL Polyhedrons in cache: 8
CGAL cache size in bytes: 0
Total rendering time: 0:00:00.143
Top level object is a 3D object (manifold):
   Status:     NoError
   Genus:      0
   Vertices:   1085
   Facets:     2166
"""

# verbatim from the owner's smoke test for main:0064 (Gear)
MAIN_0064_KERNEL = """Geometries in cache: 0
Total rendering time: 0:00:00.002
Top level object is a 3D object (PolySet):
   Convex:       no
   Triangles:    4120
"""

CGAL_KERNEL = """Top level object is a 3D object (Nef polyhedron):
   Simple:     yes
   Vertices:   8
   Halfedges:  24
   Edges:      12
   Halffacets: 12
   Facets:     6
   Volumes:    2
"""


def box_mesh(boxes=1, drop_face=False):
    import trimesh

    parts = []
    for i in range(boxes):
        b = trimesh.creation.box(extents=[10, 10, 10])
        b.apply_translation([10 * i, 10 * i, 0])
        parts.append(b)
    m = trimesh.util.concatenate(parts) if len(parts) > 1 else parts[0]
    if drop_face:
        import numpy as np

        m.update_faces(np.arange(len(m.faces)) != 0)
    m.merge_vertices()
    return m


class TestKernelParsing(unittest.TestCase):
    def test_manifold_noerror(self):
        k = MV.parse_kernel(MAIN_0009_KERNEL)
        self.assertEqual(k["kernel"], MV.KERNEL_MANIFOLD)
        self.assertTrue(k["valid"])
        self.assertEqual(k["status"], "NoError")
        self.assertEqual((k["vertices"], k["facets"], k["genus"]), (1085, 2166, 0))

    def test_polyset_has_no_verdict(self):
        k = MV.parse_kernel(MAIN_0064_KERNEL)
        self.assertEqual(k["kernel"], MV.KERNEL_POLYSET)
        self.assertIsNone(k["valid"], "a PolySet prints no topology verdict; None is not True")
        self.assertEqual(k["triangles"], 4120)
        self.assertEqual(k["raw_verdict"], "POLYSET_UNVERIFIED")

    def test_cgal_nef(self):
        k = MV.parse_kernel(CGAL_KERNEL)
        self.assertEqual(k["kernel"], MV.KERNEL_CGAL)
        self.assertTrue(k["valid"])
        self.assertTrue(k["simple"])

    def test_silence_is_not_a_pass(self):
        for text in ("", "Compiling design (CSG Tree generation)... done.", "ECHO: hello"):
            k = MV.parse_kernel(text)
            self.assertEqual(k["raw_verdict"], "KERNEL_SILENT", text)
            self.assertIsNone(k["valid"])
            self.assertFalse(MV.is_pass(MV.classify(k, MV.mesh_metrics(box_mesh()))))


class TestWeldedSeam(unittest.TestCase):
    """Finding 1: the export artefact that made 78 valid solids look broken."""

    def test_two_boxes_touching_reproduce_the_signature(self):
        m = MV.mesh_metrics(box_mesh(boxes=2))
        self.assertFalse(m["watertight"], "trimesh calls it non-watertight ...")
        self.assertEqual(m["open_edges"], 0, "... but it is closed: no face is missing")
        self.assertGreater(m["nonmanifold_edges"], 0, "... the shared edge belongs to 4 faces")

    def test_old_criterion_would_have_failed_it(self):
        """The regression: `not is_watertight` alone rejects this solid."""
        m = MV.mesh_metrics(box_mesh(boxes=2))
        self.assertFalse(m["closed"] is False)
        self.assertTrue(m["closed"])
        self.assertFalse(m["watertight"])
        # the audit's rule  (geometry_verdict = NOT_WATERTIGHT if not watertight)  is exactly what
        # mislabelled 78 programs; the new rule is closure + kernel, and it passes them.
        self.assertTrue(MV.is_pass(MV.classify(MV.parse_kernel(MAIN_0009_KERNEL), m)))

    def test_verdict_is_valid_but_flagged_as_welded(self):
        c = MV.classify(MV.parse_kernel(MAIN_0009_KERNEL), MV.mesh_metrics(box_mesh(boxes=2)))
        self.assertEqual(c["geometry_verdict"], "VALID")
        self.assertEqual(c["mesh_verdict"], "WELDED_SEAM")
        self.assertIn("kernel verdict governs", c["reason"])

    def test_a_real_hole_is_still_rejected(self):
        m = MV.mesh_metrics(box_mesh(drop_face=True))
        self.assertGreater(m["open_edges"], 0)
        c = MV.classify(MV.parse_kernel(MAIN_0009_KERNEL), m)
        self.assertEqual(c["geometry_verdict"], "MESH_KERNEL_DISAGREE")
        self.assertFalse(MV.is_pass(c))


class TestPolySetIsNeverAPass(unittest.TestCase):
    """Finding 2: a raw PolySet bypasses the kernel, so the mesh is the only evidence."""

    def test_closed_polyset_is_unverified_not_valid(self):
        c = MV.classify(MV.parse_kernel(MAIN_0064_KERNEL), MV.mesh_metrics(box_mesh(boxes=2)))
        self.assertEqual(c["geometry_verdict"], "POLYSET_UNVERIFIED")
        self.assertFalse(MV.is_pass(c), "mesh-only evidence must never be counted as a pass")

    def test_open_polyset(self):
        c = MV.classify(MV.parse_kernel(MAIN_0064_KERNEL), MV.mesh_metrics(box_mesh(drop_face=True)))
        self.assertEqual(c["geometry_verdict"], "POLYSET_OPEN")
        self.assertFalse(MV.is_pass(c))

    def test_watertight_polyset_is_still_unverified(self):
        """Even a perfect mesh does not substitute for a kernel verdict on a PolySet."""
        c = MV.classify(MV.parse_kernel(MAIN_0064_KERNEL), MV.mesh_metrics(box_mesh()))
        self.assertEqual(c["geometry_verdict"], "POLYSET_UNVERIFIED")
        self.assertFalse(MV.is_pass(c))


class TestEmptyAndInvalid(unittest.TestCase):
    def test_empty_stl(self):
        m = {"geometry_verdict": "EMPTY_OBJECT", "n_faces": 0}
        c = MV.classify(MV.parse_kernel(""), m)
        self.assertEqual(c["geometry_verdict"], "EMPTY_OBJECT")
        self.assertFalse(MV.is_pass(c))

    def test_kernel_rejects_solid(self):
        text = MAIN_0009_KERNEL.replace("NoError", "NotNoError")
        c = MV.classify(MV.parse_kernel(text), MV.mesh_metrics(box_mesh()))
        self.assertEqual(c["geometry_verdict"], "KERNEL_INVALID")
        self.assertFalse(MV.is_pass(c))


class TestCommittedCorpusText(unittest.TestCase):
    """The parser must handle the text the corpus actually produced, not only the smoke test."""

    def test_every_top_level_line_in_the_eval_reports_parses(self):
        import json

        reports = sorted((REPO / "data/v2.0.0").glob("eval_report_*.json"))
        self.assertTrue(reports, "expected committed eval reports")
        seen = 0
        for path in reports:
            for row in json.loads(path.read_text(encoding="utf-8"))["results"]:
                tail = row.get("stderr_tail") or ""
                if "Top level object is" not in tail:
                    continue
                k = MV.parse_kernel(tail)
                self.assertIn(k["kernel"], (MV.KERNEL_MANIFOLD, MV.KERNEL_CGAL, MV.KERNEL_POLYSET), tail[-200:])
                seen += 1
        self.assertGreater(seen, 50, "expected dozens of census lines in the committed reports")


if __name__ == "__main__":
    unittest.main()
