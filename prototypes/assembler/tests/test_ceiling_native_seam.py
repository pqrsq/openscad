"""The seam between the three commands in docs/WINDOWS.md §6c, tested without a native binary.

A3.3 hands the owner three commands and a promise (90.8 % -> ~98.7 %).  Three programs handing a
file to each other is exactly where this repository has lost measurements before, and the owner
should not discover a field-name mismatch after spending their own time on a sweep.  So the contract
is asserted here:

    ceiling.py --export-unrendered   ->  {"id": "asm_<spec_key>", "id_kind": "uid", "code": ...}
    native_retest.py --programs      ->  rows keyed by that same id, with verdict/bbox/volume/mesh
    ceiling.py --native-results      ->  load_native_results() keys by "id", native_geometry()
                                         returns the shape compare() already judges

What is *not* tested here: that the native binary produces those numbers.  That is the owner's
machine's job, and no number in this file is a measurement of it.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(REPO / "scripts"))

import ceiling as C          # noqa: E402
import assembler as A        # noqa: E402
import native_retest as NR   # noqa: E402


def _gold_row(family: str = "Screw") -> dict:
    rows = C.load_rows()
    return next(r for r in rows if r["family"] == family and C.derive_spec(r)["verdict"] == C.DERIVABLE)


def _export_row(row: dict) -> dict:
    """Exactly what ceiling.py writes into --export-unrendered."""
    spec = C.derive_spec(row)["spec"]
    asm = A.assemble(spec, policy=A.POLICY_STRICT)
    assert asm["verdict"] == A.EMITTED, asm
    return {"id": f"asm_{C._spec_key(row['family'], spec)}", "id_kind": "uid", "code": asm["code"]}


def _native_rec(export: dict, gold: dict, verdict: str = "COMPILED") -> dict:
    """A row in the exact field shape scripts/native_retest.py::run_row returns."""
    return {
        "id": export["id"], "id_kind": "uid", "record_ids": [],
        "verdict": verdict, "error_class": None, "detail": "", "timeout_s": 180,
        "timeout_hit": False, "geometry_verdict": "VALID", "mesh_verdict": "CLOSED",
        "kernel_verdict": "VALID", "geometry_reason": "",
        "openscad_version": "2026.12.12", "openscad_build": "nightly",
        "rc": 0, "wall_ms": 76,
        "mesh": {"closed": True, "open_edges": 0, "watertight": False},
        "watertight": False, "open_edges": 0, "nonmanifold_edges": 24,
        "n_faces": gold["volume"]["faces"] if "faces" in gold["volume"] else 2000,
        "bbox_extents": gold["bbox"]["extents"], "volume_mm3": gold["volume"]["mm3"],
        "stderr_tail": "", "host": {"os": "Windows 11"},
        "isolation": {"user_library_leak": False, "external_paths": []},
    }


class TestExportToNativeRetest(unittest.TestCase):
    def test_native_retest_accepts_the_export_file_and_keeps_the_inline_code(self):
        row = _gold_row()
        export = _export_row(row)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "unrendered.jsonl"
            C.V.write_jsonl(path, [export])
            args = argparse.Namespace(programs=str(path), poly_set_gap=False, from_report=None)
            wanted = NR.resolve_programs(args)
        self.assertEqual(len(wanted), 1)
        self.assertEqual(wanted[0]["id"], export["id"])
        # the code travels with the row, so the owner's sweep needs no audit lookup and cannot pick
        # up a different program than the one the ceiling failed to render
        self.assertEqual(wanted[0]["code"], export["code"])

    def test_export_id_is_the_id_the_ceiling_looks_up_again(self):
        row = _gold_row()
        export = _export_row(row)
        spec = C.derive_spec(row)["spec"]
        self.assertEqual(export["id"], f"asm_{C._spec_key(row['family'], spec)}")


class TestNativeResultsJudgeTheSameWay(unittest.TestCase):
    def test_a_compiled_native_row_becomes_a_match_in_the_declared_tolerances(self):
        row = _gold_row()
        export, rec = _export_row(row), None
        gold = {"bbox": row["validation"]["bbox"], "volume": row["validation"]["volume"]}
        rec = _native_rec(export, gold)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "native.jsonl"
            C.V.write_jsonl(path, [rec])
            native = C.load_native_results(path)
        self.assertEqual(len(native), 1)
        geo = C.native_geometry(native[export["id"]])
        self.assertTrue(geo["closed"])
        self.assertEqual(geo["toolchain"], "native")
        self.assertEqual(C.compare(geo, gold)["kind"], "MATCH")

    def test_a_failed_verdict_is_dropped_not_counted(self):
        """CRASHED / TIMEOUT / no geometry must never become a match by omission."""
        row = _gold_row()
        export = _export_row(row)
        gold = {"bbox": row["validation"]["bbox"], "volume": row["validation"]["volume"]}
        bad = _native_rec(export, gold, verdict="CRASHED")
        no_geom = dict(_native_rec(export, gold), bbox_extents=None)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "native.jsonl"
            C.V.write_jsonl(path, [bad, no_geom])
            native = C.load_native_results(path)
        self.assertEqual(native, {})

    def test_native_geometry_is_closed_even_when_not_watertight(self):
        """The corpus accepts a closed-but-not-watertight export (docs/EVALUATION.md §3)."""
        row = _gold_row()
        export = _export_row(row)
        gold = {"bbox": row["validation"]["bbox"], "volume": row["validation"]["volume"]}
        geo = C.native_geometry(_native_rec(export, gold))
        self.assertFalse(geo["watertight"])
        self.assertTrue(geo["closed"])


if __name__ == "__main__":
    unittest.main()
