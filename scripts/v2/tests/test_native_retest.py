"""tests for scripts/native_retest.py, driven by a stub `openscad` binary.

The runner's real job is to interpret OpenSCAD's console text, distinguish a timeout from a crash,
measure the STL it produced, and stamp every row with its own toolchain identity -- none of which
needs the real binary.  `stub_openscad.py` speaks the same CLI subset.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
STUB = REPO / "scripts" / "v2" / "tests" / "stub_openscad.py"
RUNNER = REPO / "scripts" / "native_retest.py"
PY = sys.executable


def make_stub(tmp: Path) -> Path:
    """An executable that behaves like `openscad` on this OS."""
    if os.name == "nt":
        p = tmp / "openscad.cmd"
        p.write_text(f'@echo off\r\n"{PY}" "{STUB}" %*\r\n', encoding="utf-8")
    else:
        p = tmp / "openscad"
        p.write_text(f'#!/bin/sh\nexec "{PY}" "{STUB}" "$@"\n', encoding="utf-8")
        p.chmod(0o755)
    return p


def row(rid: str, marker: str = "") -> dict:
    return {"id": rid, "code": f"// {marker}\ncube(10);\n", "family": "test", "language": "en"}


class TestNativeRetest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="native-retest-"))
        self.stub = make_stub(self.tmp)

    def write_pending(self, rows) -> Path:
        p = self.tmp / "pending.jsonl"
        p.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return p

    def run_runner(self, rows, *extra, env_extra=None, timeout=180):
        pending = self.write_pending(rows)
        out = self.tmp / "native_results.jsonl"
        cmd = [PY, str(RUNNER), "--openscad", str(self.stub), "--pending", str(pending),
               "--out", str(out), *extra]
        env = dict(os.environ, **(env_extra or {}))
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        rows_out = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
        return p, rows_out

    # ------------------------------------------------------------------ the five verdicts --
    def test_smoke_passes_and_stamps_the_toolchain(self):
        p, rows = self.run_runner([row("main:0009")], "--smoke")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["verdict"], "COMPILED")
        self.assertEqual(r["geometry_verdict"], "VALID")
        self.assertEqual(r["kernel"]["kernel"], "manifold")
        self.assertEqual(r["kernel"]["status"], "NoError")
        # a verdict is only comparable if it carries its own toolchain
        for key in ("openscad_version", "openscad_build", "openscad_build_sha256", "bosl2_commit",
                    "bosl2_version", "backend", "flags", "wasm_reference", "host"):
            self.assertTrue(r.get(key), f"row is missing {key}")
        self.assertEqual(r["bosl2_commit"], "8158a70535ac09fd6d84235a168610f941e10217")
        self.assertEqual(r["bosl2_version"], "2.0.791")
        self.assertEqual(r["wasm_reference"]["openscad_version"], "2025.01.19")
        self.assertIn("SMOKE PASS", p.stdout)

    def test_timeout_is_not_a_crash(self):
        p, rows = self.run_runner([row("main:0009", "TIMEOUT_ME")], "--timeout", "1", "--smoke")
        self.assertEqual(p.returncode, 1)                 # smoke: not a pass
        r = rows[0]
        self.assertEqual(r["verdict"], "TIMEOUT")
        self.assertTrue(r["timeout_hit"])
        self.assertEqual(r["timeout_s"], 1)
        self.assertNotEqual(r["verdict"], "CRASHED")

    def test_crash_is_recorded_as_a_crash(self):
        p, rows = self.run_runner([row("main:0009", "CRASH_ME")], "--smoke")
        r = rows[0]
        self.assertEqual(r["verdict"], "CRASHED")
        self.assertEqual(r["error_class"], "TOOLCHAIN_CRASH")
        self.assertIsNone(r["geometry_verdict"])

    def test_compile_error_is_not_a_crash(self):
        p, rows = self.run_runner([row("main:0009", "ERROR_ME")], "--smoke")
        self.assertEqual(rows[0]["verdict"], "COMPILE_ERROR")
        self.assertIn("syntax error", rows[0]["detail"])

    def test_polyset_is_compiled_but_never_a_pass(self):
        p, rows = self.run_runner([row("main:0064", "POLYSET_ME")], "--smoke")
        r = rows[0]
        self.assertEqual(r["verdict"], "COMPILED")
        self.assertEqual(r["geometry_verdict"], "POLYSET_UNVERIFIED")
        self.assertEqual(r["mesh_verdict"], "CLOSED")
        self.assertEqual(r["open_edges"], 0)
        self.assertGreater(r["nonmanifold_edges"], 0)
        self.assertFalse(r["watertight"])
        self.assertEqual(p.returncode, 1, "a PolySet row must not be reported as a pass")

    def test_kernel_valid_but_export_open_is_escalated_not_passed(self):
        _p, rows = self.run_runner([row("main:0009", "HOLE_ME")], "--smoke")
        r = rows[0]
        self.assertEqual(r["geometry_verdict"], "MESH_KERNEL_DISAGREE")
        self.assertGreater(r["open_edges"], 0)

    # ------------------------------------------------------------------- schema the build reads
    def test_rows_carry_what_build_py_requires(self):
        p, rows = self.run_runner([row("main:0009"), row("main:0054", "POLYSET_ME"),
                                   row("newnut:0012", "ERROR_ME")], "--jobs", "3")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(len(rows), 3)
        required = ("id", "openscad_version", "openscad_build", "bosl2_commit", "backend", "verdict")
        for r in rows:
            for key in required:
                self.assertTrue(r.get(key), f"{r['id']} missing {key}")
        admitted = [r for r in rows if r["geometry_verdict"] == "VALID"]
        for r in admitted:
            # build.py::native_disposition refuses to admit a row without measured geometry
            self.assertTrue(r["bbox_extents"])
            self.assertTrue(r["volume_mm3"] > 0)

    # ------------------------------------------------------------------- where it may not write
    def test_refuses_to_write_into_data(self):
        pending = self.write_pending([row("main:0009")])
        p = subprocess.run([PY, str(RUNNER), "--openscad", str(self.stub), "--pending", str(pending),
                            "--out", "data/v2.0.0/native_results.jsonl"],
                           capture_output=True, text=True, cwd=REPO, timeout=120)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("refusing to write", (p.stdout + p.stderr).lower())
        self.assertFalse((REPO / "data/v2.0.0/native_results.jsonl").exists())

    def test_ingest_refuses_a_frozen_version(self):
        p, _rows = self.run_runner([row("main:0009")], "--smoke", "--ingest", "2.0.0")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("frozen", (p.stdout + p.stderr))

    # ------------------------------------------------------------- user library isolation
    def test_refuses_to_sweep_with_user_libraries_reachable(self):
        p, rows = self.run_runner([row("main:0009")], "--smoke", env_extra={"STUB_LEAK": "1"})
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("USER LIBRARY", (p.stdout + p.stderr))
        self.assertEqual(rows, [], "nothing may be written from a contaminated environment")

    def test_allow_user_libraries_records_the_leak_per_row(self):
        p, rows = self.run_runner([row("main:0009")], "--smoke", "--allow-user-libraries",
                                  env_extra={"STUB_LEAK": "1"})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(rows[0]["isolation"]["user_library_leak"])
        self.assertIn("not reproducible from the repo alone", p.stdout)

    def test_isolation_probe_reports_no_leak_by_default(self):
        _p, rows = self.run_runner([row("main:0009")], "--smoke")
        self.assertFalse(rows[0]["isolation"]["user_library_leak"])

    # ------------------------------------------------------------------------- summarise/ingest
    def test_summarise_reports_a_complete_sweep(self):
        _p, rows = self.run_runner([row("main:0009"), row("main:0054")], "--jobs", "2")
        self.assertEqual(len(rows), 2)
        out = self.tmp / "native_results.jsonl"
        p = subprocess.run([PY, str(RUNNER), "--summarise", str(out),
                            "--pending", str(self.tmp / "pending.jsonl")],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        summary = json.loads((out.with_suffix(".summary.json")).read_text(encoding="utf-8"))
        self.assertTrue(summary["complete"])
        self.assertEqual((summary["rows"], summary["pending_rows"], summary["covered"]), (2, 2, 2))
        self.assertEqual(summary["problems"], [])
        self.assertEqual(summary["geometry"], {"VALID": 2})
        self.assertEqual(summary["toolchain"]["bosl2_version"], "2.0.791")

    def test_summarise_catches_a_partial_sweep(self):
        """235 of 236 must not look like a finished job -- that is the owner-run failure mode."""
        self.run_runner([row("main:0009")], "--jobs", "1")
        out = self.tmp / "native_results.jsonl"
        pending = self.write_pending([row("main:0009"), row("main:0054")])
        p = subprocess.run([PY, str(RUNNER), "--summarise", str(out), "--pending", str(pending)],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 1)
        summary = json.loads(out.with_suffix(".summary.json").read_text(encoding="utf-8"))
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["missing_ids"], ["main:0054"])
        self.assertTrue(any("no verdict" in prob for prob in summary["problems"]))

    def test_ingest_refuses_a_partial_sweep(self):
        self.run_runner([row("main:0009")], "--jobs", "1")
        out = self.tmp / "native_results.jsonl"
        pending = self.write_pending([row("main:0009"), row("main:0054")])
        # the published file exists now (v2.0.1 is live): "refused" must mean *unchanged*
        target = REPO / "data/v2.0.1/native_results.jsonl"
        before = target.read_bytes() if target.exists() else None
        p = subprocess.run([PY, str(RUNNER), "--ingest", "2.0.1", "--out", str(out),
                            "--pending", str(pending)],
                           capture_output=True, text=True, timeout=120)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("refusing to ingest", (p.stdout + p.stderr))
        after = target.read_bytes() if target.exists() else None
        self.assertEqual(before, after, "a refused ingest must not write into a published version")

    def test_mesh_histogram_keeps_welded_seams_visible(self):
        """PASS hides the welded case; the summary must not."""
        self.run_runner([row("main:0009"), row("main:0064", "POLYSET_ME")], "--jobs", "2")
        out = self.tmp / "native_results.jsonl"
        p = subprocess.run([PY, str(RUNNER), "--summarise", str(out),
                            "--pending", str(self.tmp / "pending.jsonl")],
                           capture_output=True, text=True, timeout=120)
        summary = json.loads(out.with_suffix(".summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["mesh"], {"CLOSED": 1, "WATERTIGHT": 1})
        self.assertEqual(summary["geometry"], {"POLYSET_UNVERIFIED": 1, "VALID": 1})
        self.assertEqual(p.returncode, 0)

    # ------------------------------------------------------------------------------- resume
    def test_resume_skips_finished_rows(self):
        _p1, rows1 = self.run_runner([row("main:0009"), row("main:0054")], "--jobs", "2")
        self.assertEqual(len(rows1), 2)
        p2, rows2 = self.run_runner([row("main:0009"), row("main:0054")])
        self.assertEqual(len(rows2), 2, "resume must not duplicate rows")
        self.assertIn("nothing to do", p2.stdout)


if __name__ == "__main__":
    unittest.main()
