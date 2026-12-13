"""Harness unit tests -- the eight known defect programs are the regression fixtures.

Run: python -m unittest discover -s scripts/eval/tests -v      (or `make test`)

The point of these tests is the failure mode that cost the project its credibility in v1.3:
a harness that reports PASS for a program whose geometry is empty or whose task is wrong.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts/eval"))
sys.path.insert(0, str(REPO / "scripts/v2"))
sys.path.insert(0, str(REPO / "audit/scripts"))
import harness  # noqa: E402

def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as fh:          # context managers: no ResourceWarnings
        return [json.loads(line) for line in fh if line.strip()]


def load_quarantine() -> list[dict]:
    return read_jsonl(REPO / "data/v2.0.0/quarantine.jsonl")


# A real toolchain is required for anything that makes a claim about geometry.  Without one the
# harness says UNTESTABLE_TOOLING, and these tests must not be quietly satisfied by "everything
# failed to compile" -- which is exactly how seven of them passed for the wrong reason on Windows.
REAL_RENDERER = harness.RENDERER["kind"] == "native" and not harness.RENDERER["stub"]
RENDER_HINT = (f"no real OpenSCAD renderer (found: {harness.RENDERER['kind']}/{harness.RENDERER['detail']}); "
               f"run: python scripts/tasks.py eval --openscad '<path to openscad.exe>'")
needs_renderer = unittest.skipUnless(REAL_RENDERER, RENDER_HINT)


class TestDefectFixtures(unittest.TestCase):
    """Every program in quarantine with reason DEFECT_UNSUPPORTED_SPEC must be rejected."""

    @classmethod
    def setUpClass(cls):
        q = load_quarantine()
        cls.fixtures = [r for r in q if r["exclusion"]["reason"] == "DEFECT_UNSUPPORTED_SPEC"]

    def test_fixtures_exist(self):
        self.assertGreaterEqual(len(self.fixtures), 8,
                                "the audit found 8 defect programs; fixtures must not be lost")

    @needs_renderer
    def test_every_fixture_rejected(self):
        """Rejected, and for a reason that blames the *model* -- never the toolchain.

        The exact label depends on which detector fires first on a given toolchain (an unsupported
        spec can warn-and-yield-nothing, or error outright); asserting one label would be asserting
        the toolchain's mood.  What must hold is: not accepted, and not blamed on the environment.
        """
        for row in self.fixtures:
            res = harness.evaluate_one(row["id"], row["code"], "Manifold", row["family"])
            self.assertEqual(res["verdict"], "REJECT", f"{row['id']} was accepted")
            self.assertIn(res["reason"], {"EMPTY_OBJECT", "NO_GEOMETRY", "ZERO_VOLUME", "COMPILE_ERROR"},
                          f"{row['id']} rejected for the wrong reason: {res['reason']}")
            self.assertNotIn(res["reason"], {harness.UNTESTABLE, "MISSING_LIBRARY", "TOOLCHAIN_CRASH"},
                             f"{row['id']}: the environment must not be blamed for the model")

    @needs_renderer
    def test_no_fixture_is_a_compile_success(self):
        """These compile *cleanly* and still yield nothing -- exactly the v1.3 blind spot."""
        for row in self.fixtures:
            res = harness.evaluate_one(row["id"], row["code"], "Manifold", row["family"])
            self.assertFalse(res["geometry"] == "VALID", f"{row['id']} produced a valid solid")


class TestPulleyIsBlockedNotBroken(unittest.TestCase):
    """A pulley row must be reported as MISSING_LIBRARY, not as a broken model."""

    @needs_renderer
    def test_pulley_row_reports_missing_library(self):
        q = load_quarantine()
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
        q = load_quarantine()
        ids = {r["id"]: r["exclusion"]["reason"] for r in q}
        self.assertEqual(ids.get("main:2014"), "DEFECT_SEMANTIC")


class TestDetectors(unittest.TestCase):
    @needs_renderer
    def test_zero_height_cube_is_degenerate(self):
        res = harness.evaluate_one("synthetic:flat", "cube([20,20,0]);", "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertIn(res["reason"], {"DEGENERATE_BBOX", "ZERO_VOLUME", "EMPTY_OBJECT"})

    @needs_renderer
    def test_empty_scad_is_empty_object(self):
        res = harness.evaluate_one("synthetic:empty", "// nothing here\n", "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], "EMPTY_OBJECT")

    @needs_renderer
    def test_missing_library_is_named(self):
        code = 'include <nope/none.scad>\nnone_module();'
        res = harness.evaluate_one("synthetic:missing", code, "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], "MISSING_LIBRARY")

    @needs_renderer
    def test_unused_missing_include_is_not_a_failure(self):
        """OpenSCAD warns and compiles on; the harness must not call that a rejection."""
        res = harness.evaluate_one("synthetic:unused_include", 'include <nope/none.scad>\ncube(1);', "Manifold")
        self.assertEqual(res["verdict"], "PASS")

    @needs_renderer
    def test_unknown_spec_is_linted(self):
        code = 'include <BOSL2/std.scad>\ninclude <BOSL2/screws.scad>\nscrew(spec="M7.77", length=10);'
        res = harness.evaluate_one("synthetic:bad_spec", code, "Manifold")
        self.assertEqual(res["verdict"], "REJECT")

    @needs_renderer
    def test_valid_part_passes(self):
        res = harness.evaluate_one("synthetic:cube", "cube([10,20,30]);", "Manifold")
        self.assertEqual(res["verdict"], "PASS", res.get("checks"))

    def test_domain_lint_knows_bosl2_specs(self):
        """Data, not rendering: the probe is a committed artefact."""
        self.assertIn("M8", harness.SPECS)
        self.assertNotIn("M7.77", harness.SPECS)


class TestNoRendererIsUntestable(unittest.TestCase):
    """A part that was never rendered has no verdict -- and that must be loud, not convenient."""

    NONE = {"kind": "none", "path": None, "stub": False, "detail": "no renderer"}

    def test_valid_part_is_untestable_not_rejected(self):
        with mock.patch.object(harness, "RENDERER", self.NONE):
            res = harness.evaluate_one("synthetic:cube", "cube([10,20,30]);", "Manifold")
        self.assertEqual(res["verdict"], "UNTESTABLE")
        self.assertEqual(res["reason"], harness.UNTESTABLE)
        self.assertEqual(res["checks"], [], "nothing ran, so nothing may be reported as checked")

    def test_a_broken_import_is_not_blamed_on_the_model(self):
        with mock.patch.object(harness, "RENDERER", self.NONE):
            res = harness.evaluate_one("synthetic:missing", "include <nope/none.scad>\nnone_module();")
        self.assertNotEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], harness.UNTESTABLE)

    def test_summary_counts_untestable_separately(self):
        results = [{"id": "a", "verdict": "PASS", "reason": "OK", "backend": "Manifold", "checks": []},
                   {"id": "b", "verdict": "UNTESTABLE", "reason": harness.UNTESTABLE,
                    "backend": "Manifold", "checks": []}]
        s = harness.summarize(results, "x")
        self.assertEqual(s["untestable"], 1)
        self.assertEqual(s["rate"], 1.0, "the rate is over rendered parts, not over an empty set")
        self.assertNotIn(harness.UNTESTABLE, s["reject_reasons"])


class TestResolutionPicksTheNewestWorkingBinary(unittest.TestCase):
    # Windows: a non-PE file named `openscad` on PATH is WinError 193, which must be a rejected
    # candidate, not a crash of resolution.

    r"""An older install must not win by being found first -- that is what happened on Windows.

    ``C:\Program Files\OpenSCAD\openscad.exe`` (2021.01) sorts before the nightly install, so a
    first-match resolver silently used a toolchain that cannot run the pinned BOSL2 and reported the
    failure as a geometry verdict about the model.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="resolve-"))
        stub = REPO / "scripts/v2/tests/stub_openscad.py"
        self.new = self.make_binary("new", "OpenSCAD version 2026.12.12", renders=True, stub=stub)
        self.old = self.make_binary("old", "OpenSCAD version 2021.01", renders=False)

    def make_binary(self, name: str, version: str, renders: bool, stub: Path | None = None) -> Path:
        """A fake `openscad` that reports `version` and either renders (via the stub) or not.

        On Windows a `#!` script is not executable -- WinError 193 -- so the fixture is a .cmd there,
        the same way the other stub fixtures are.  A test fixture that cannot run on the platform
        under test is not a test.
        """
        d = self.tmp / name
        d.mkdir()
        body = (f'import sys\nif "--version" in sys.argv:\n    print({version!r})\n    sys.exit(0)\n'
                + (f'import os\nos.execv(sys.executable, [sys.executable, {str(stub)!r}] + sys.argv[1:])\n'
                   if renders else "sys.exit(0)   # the GUI binary returns immediately, writing nothing\n"))
        if os.name == "nt":
            script = d / f"{name}_impl.py"
            script.write_bytes(body.encode())
            p = d / "openscad.cmd"
            p.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
            return p
        p = d / "openscad"
        p.write_bytes(("#!" + sys.executable + "\n" + body).encode())
        p.chmod(0o755)
        return p

    def test_the_newer_binary_wins_even_when_the_older_is_found_first(self):
        path = f"{self.old.parent}{os.pathsep}{self.new.parent}"
        with mock.patch.dict(os.environ, {"PATH": path}, clear=False):
            os.environ.pop("OSCAD_BIN", None)
            status = harness.renderer_status(verbose=False)
        self.assertEqual(status["kind"], "native")
        self.assertEqual(Path(status["path"]).parent, self.new.parent,
                         "the first match must not win: the older install cannot render")

    def test_a_binary_that_cannot_render_is_not_used_for_verdicts(self):
        status = harness.renderer_status(str(self.old), verbose=False)
        self.assertFalse(status["self_test"], "a binary writing no STL must fail its self-test")
        with mock.patch.object(harness, "RENDERER", status):
            res = harness.evaluate_one("synthetic:cube", "cube([10,20,30]);")
        self.assertEqual(res["verdict"], "UNTESTABLE")
        self.assertNotEqual(res["verdict"], "REJECT")

    def test_nothing_usable_says_so(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.old.parent}", "OSCAD_WASM_DIR": "/nonexistent"},
                             clear=False):
            os.environ.pop("OSCAD_BIN", None)
            status = harness.renderer_status(verbose=False)
        self.assertEqual(status["kind"], "none")
        self.assertIn("self-test", status["detail"])


class TestNativeRendererPlumbing(unittest.TestCase):
    """The Windows entry point: OSCAD_BIN / --openscad, resolved like the native sweep."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="renderer-"))
        stub = REPO / "scripts/v2/tests/stub_openscad.py"
        self.bin = self.tmp / ("openscad.cmd" if os.name == "nt" else "openscad")
        if os.name == "nt":
            self.bin.write_text(f'@echo off\r\n"{sys.executable}" "{stub}" %*\r\n', encoding="utf-8")
        else:
            self.bin.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n', encoding="utf-8")
            self.bin.chmod(0o755)
        self._old = harness.RENDERER

    def tearDown(self):
        harness.RENDERER = self._old

    def test_explicit_binary_is_used_and_a_stub_is_recognised(self):
        status = harness.renderer_status(str(self.bin))
        self.assertEqual(status["kind"], "native")
        self.assertTrue(status["stub"], "a stub must never be mistaken for the owner's toolchain")

    def test_render_goes_through_the_native_cli(self):
        harness.RENDERER = harness.renderer_status(str(self.bin))
        res = harness.evaluate_one("synthetic:cube", "cube([10,20,30]);", "Manifold")
        self.assertEqual(res["renderer"], "native")
        self.assertEqual(res["verdict"], "PASS", res)
        self.assertTrue(res["compile_ok"])

    def test_an_unrenderable_program_is_rejected_for_a_reason(self):
        harness.RENDERER = harness.renderer_status(str(self.bin))
        res = harness.evaluate_one("synthetic:error", "ERROR_ME", "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertIn(res["reason"], {"COMPILE_ERROR", "EMPTY_OBJECT"})

    def test_an_empty_object_is_named_as_such(self):
        harness.RENDERER = harness.renderer_status(str(self.bin))
        res = harness.evaluate_one("synthetic:empty", "// nothing here\n", "Manifold")
        self.assertEqual(res["verdict"], "REJECT")
        self.assertEqual(res["reason"], "EMPTY_OBJECT")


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
