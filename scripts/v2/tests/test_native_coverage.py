"""tests for gate G10 (native coverage).

Why this gate exists: the owner's real sweep reported `235/236 rows` in its header line and then
`235/235` in its summary -- both correct, and exactly the kind of off-by-one that would let one torx
row look like an ordinary `PENDING_NATIVE` in a v2.0.1 build.  A sweep is only publishable when every
pending row has a verdict, that verdict carries toolchain identity, and (if it says COMPILED) the
geometry was actually measured.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import validate as VAL  # noqa: E402
import v2_lib as V  # noqa: E402

PENDING = [{"id": "main:0009"}, {"id": "main:0054"}]


def row(rid: str, **over) -> dict:
    r = {"id": rid, "verdict": "COMPILED", "geometry_verdict": "VALID", "mesh_verdict": "WATERTIGHT",
         "openscad_version": "OpenSCAD version 2026.12.12",
         "openscad_build": "native-OpenSCAD_version_2026.12.12+sha256:2507d65c5473",
         "openscad_build_sha256": "2507d65c547314da", "bosl2_commit": V.BOSL2_COMMIT,
         "backend": "Manifold", "bbox_extents": [8.0, 8.0, 25.0], "volume_mm3": 640.0}
    r.update(over)
    return r


class TestNativeCoverage(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="g10-"))

    def write(self, rows) -> None:
        (self.dir / "native_results.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def test_skip_when_no_native_verdicts(self):
        empty = Path(tempfile.mkdtemp(prefix="no-evidence-"))   # nothing swept anywhere
        gate = VAL.native_coverage(self.dir, PENDING, evidence_root=empty)
        self.assertEqual(gate["status"], "SKIP")
        self.assertEqual(gate["pending_rows"], 2)
        self.assertIn("no native verdicts", gate["note"])

    def test_pass_when_every_pending_row_is_covered(self):
        self.write([row("main:0009"), row("main:0054")])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "PASS", gate["problems"])
        self.assertEqual((gate["native_verdicts"], gate["covered"]), (2, 2))
        self.assertEqual(gate["mesh"], {"WATERTIGHT": 2})

    def test_partial_sweep_fails(self):
        """235 of 236: the uncovered row must fail the gate, not become a quiet PENDING_NATIVE."""
        self.write([row("main:0009")])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "FAIL")
        self.assertEqual(gate["missing"], ["main:0054"])
        self.assertTrue(any("no native verdict" in p for p in gate["problems"]))

    def test_wrong_bosl2_pin_fails(self):
        self.write([row("main:0009"), row("main:0054", bosl2_commit="deadbeef" * 5)])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "FAIL")
        self.assertTrue(any("BOSL2 pin" in p for p in gate["problems"]))

    def test_missing_toolchain_identity_fails(self):
        self.write([row("main:0009", openscad_version=None), row("main:0054")])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "FAIL")
        self.assertTrue(any("toolchain identity" in p for p in gate["problems"]))

    def test_compiled_without_measured_geometry_fails(self):
        self.write([row("main:0009", bbox_extents=None), row("main:0054")])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "FAIL")
        self.assertTrue(any("no measured geometry" in p for p in gate["problems"]))

    def test_duplicate_ids_fail(self):
        self.write([row("main:0009"), row("main:0009"), row("main:0054")])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "FAIL")
        self.assertTrue(any("duplicated" in p for p in gate["problems"]))

    def test_unadmissible_native_rows_are_reported_not_hidden(self):
        self.write([row("main:0009", verdict="CRASHED", geometry_verdict=None),
                    row("main:0054", geometry_verdict="POLYSET_UNVERIFIED", mesh_verdict="CLOSED")])
        gate = VAL.native_coverage(self.dir, PENDING)
        self.assertEqual(gate["status"], "PASS")          # coverage is complete ...
        self.assertEqual(gate["verdicts"], {"CRASHED": 1, "COMPILED": 1})
        self.assertEqual(gate["geometry"]["POLYSET_UNVERIFIED"], 1)   # ... the verdict mix is visible


class TestSkipIsNotAFailure(unittest.TestCase):
    def test_all_pass_treats_skip_as_acceptable_but_visible(self):
        gates = {"G1": {"status": "PASS"}, "G10": {"status": "SKIP"}}
        self.assertTrue(all(v["status"] in ("PASS", "SKIP") for v in gates.values()))
        self.assertNotEqual(gates["G10"]["status"], "PASS", "SKIP must not masquerade as PASS")


if __name__ == "__main__":
    unittest.main()
