"""Harness unit tests -- the eight known defect programs are the regression fixtures.

Run: python -m unittest discover -s scripts/eval/tests -v      (or `make test`)

The point of these tests is the failure mode that cost the project its credibility in v1.3:
a harness that reports PASS for a program whose geometry is empty or whose task is wrong.
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts/eval"))
sys.path.insert(0, str(REPO / "scripts/v2"))
sys.path.insert(0, str(REPO / "audit/scripts"))
import harness  # noqa: E402


class TestDefectFixtures(unittest.TestCase):
    """Every program in quarantine with reason DEFECT_UNSUPPORTED_SPEC must be rejected."""

    @classmethod
    def setUpClass(cls):
        q = [json.loads(l) for l in open(REPO / "data/v2.0.0/quarantine.jsonl", encoding="utf-8")]
        cls.fixtures = [r for r in q if r["exclusion"]["reason"] == "DEFECT_UNSUPPORTED_SPEC"]

    def test_fixtures_exist(self):
        self.assertGreaterEqual(len(self.fixtures), 8,
                                "the audit found 8 defect programs; fixtures must not be lost")

    def test_every_fixture_rejected(self):
        for row in self.fixtures:
            res = harness.evaluate_one(row["id"], row["code"], "Manifold", row["family"])
            self.assertEqual(res["verdict"], "REJECT", f"{row['id']} was accepted")
            self.assertEqual(res["reason"], "EMPTY_OBJECT",
                             f"{row['id']} rejected for the wrong reason: {res['reason']}")

    def test_no_fixture_is_a_compile_success(self):
        """These compile *cleanly* and still yield nothing -- exactly the v1.3 blind spot."""
        for row in self.fixtures:
            res = harness.evaluate_one(row["id"], row["code"], "Manifold", row["family"])
            self.assertFalse(res["geometry"] == "VALID", f"{row['id']} produced a valid solid")


class TestPulleyIsBlockedNotBroken(unittest.TestCase):
    """A pulley row must be reported as MISSING_LIBRARY, not as a broken model."""

    def test_pulley_row_reports_missing_library(self):
        q = [json.loads(l) for l in open(REPO / "data/v2.0.0/quarantine.jsonl", encoding="utf-8")]
        pulley = [r for r in q if r["exclusion"]["reason"] == "LICENSE_UNVERIFIED"]
        self.assertTrue(pulley, "pulley rows must be in quarantine with LICENSE_UNVERIFIED")
        res = harness.evaluate_one(pulley[0]["id"], pulley[0]["code"], "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], "MISSING_LIBRARY")


class TestBooleanEffect(unittest.TestCase):
    """main:2014 was valid geometry that removed nothing -- kept as a fixture for the G4 check."""

    CODE = ('difference() { cube([60, 40, 20]); '
            'translate([30, -5, 10]) rotate([0, -30, 0]) cylinder(h=50, d=8); }')

    def test_boolean_that_removes_nothing_is_caught(self):
        sys.path.insert(0, str(REPO / "scripts/v2"))
        import validate as VAL
        bbox = [60.0, 40.0, 20.0]
        row = {"family": "Boolean/Hole", "code": self.CODE, "params": {},
               "validation": {"bbox": {"extents": bbox}, "volume": {"mm3": 48000.0}}}
        checks = VAL.param_checks(row)
        fails = [c for c in checks if c["status"] == "FAIL"]
        self.assertTrue(fails, "a boolean whose volume equals its bbox must fail material_removed")

    def test_it_is_quarantined_not_shipped(self):
        q = [json.loads(l) for l in open(REPO / "data/v2.0.0/quarantine.jsonl", encoding="utf-8")]
        ids = {r["id"]: r["exclusion"]["reason"] for r in q}
        self.assertEqual(ids.get("main:2014"), "DEFECT_SEMANTIC")


class TestDetectors(unittest.TestCase):
    def test_zero_height_cube_is_degenerate(self):
        res = harness.evaluate_one("synthetic:flat", "cube([20,20,0]);", "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertIn(res["reason"], {"DEGENERATE_BBOX", "ZERO_VOLUME", "EMPTY_OBJECT"})

    def test_empty_scad_is_empty_object(self):
        res = harness.evaluate_one("synthetic:empty", "// nothing here\n", "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], "EMPTY_OBJECT")

    def test_missing_library_is_named(self):
        code = 'include <nope/none.scad>\nnone_module();'
        res = harness.evaluate_one("synthetic:missing", code, "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], "MISSING_LIBRARY")

    def test_unused_missing_include_is_not_a_failure(self):
        """OpenSCAD warns and compiles on; the harness must not call that a rejection."""
        res = harness.evaluate_one("synthetic:unused_include", 'include <nope/none.scad>\ncube(1);', "Manifold")
        self.assertEqual(res["verdict"], "PASS")

    def test_unknown_spec_is_linted(self):
        code = 'include <BOSL2/std.scad>\ninclude <BOSL2/screws.scad>\nscrew(spec="M7.77", length=10);'
        res = harness.evaluate_one("synthetic:bad_spec", code, "Manifold")
        self.assertEqual(res["verdict"], "REJECT")

    def test_valid_part_passes(self):
        res = harness.evaluate_one("synthetic:cube", "cube([10,20,30]);", "Manifold")
        self.assertEqual(res["verdict"], "PASS", res.get("checks"))

    def test_domain_lint_knows_bosl2_specs(self):
        self.assertIn("M8", harness.SPECS)
        self.assertNotIn("M7.77", harness.SPECS)


class TestRuntimeLock(unittest.TestCase):
    """The runtime configuration is data, so it must be regression-tested like data."""

    PATH = REPO / "Modelfile.chat"

    def test_modelfile_exists(self):
        self.assertTrue(self.PATH.exists(), "Modelfile.chat is the only correct runtime and must exist")

    def test_sampling_is_deterministic(self):
        text = self.PATH.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^PARAMETER temperature 0(\.0)?$")
        self.assertNotRegex(text, r"(?im)^PARAMETER\s+temperature\s+[1-9]")

    def test_no_system_turn_is_injected(self):
        text = self.PATH.read_text(encoding="utf-8")
        # the defect was a hard-coded SYSTEM line that the dataset never contains
        self.assertIsNone(re.search(r"(?m)^SYSTEM\s", text), "no SYSTEM directive may be baked in")
        self.assertIn("if .System", text, "a caller-supplied system turn stays opt-in, guarded")

    def test_single_turn_and_no_tool_protocol(self):
        text = self.PATH.read_text(encoding="utf-8")
        self.assertNotIn("<|tool", text.lower())
        self.assertEqual(text.lower().count("<|im_start|>user"), 1, "exactly one user turn")

    def test_model_name_is_the_verified_runtime(self):
        text = self.PATH.read_text(encoding="utf-8")
        m = re.search(r"(?m)^FROM\s+(\S+)", text)
        self.assertIsNotNone(m)
        self.assertIn("Qwen2.5-7B-Instruct", m.group(1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
