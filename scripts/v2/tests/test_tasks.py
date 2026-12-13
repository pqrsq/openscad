"""tests for scripts/tasks.py -- the no-make entry points the owner runs on Windows."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PY = sys.executable
TASKS = REPO / "scripts" / "tasks.py"


def tasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY, str(TASKS), *args], capture_output=True, text=True, timeout=180, cwd=REPO)


class TestTaskRunner(unittest.TestCase):
    def test_status_lists_versions_and_freezes(self):
        p = tasks("status")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("v2.0.0", p.stdout)
        self.assertIn("PUBLISHED", p.stdout)
        self.assertIn("manifest committed", p.stdout)

    def test_v2_dry_run_plans_build_split_gates_with_the_right_env(self):
        p = tasks("--dry-run", "v2", "--version", "2.0.1", "--accept-native")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.count("build.py"), 1)
        self.assertIn("split.py", p.stdout)
        self.assertIn("validate.py", p.stdout)
        self.assertIn('"VERSION": "2.0.1"', p.stdout)
        self.assertIn('"V2_ACCEPT_NATIVE": "1"', p.stdout)

    def test_reproduce_dry_run_uses_scratch_and_compares(self):
        p = tasks("--dry-run", "reproduce")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"V2_SCRATCH": "1"', p.stdout)
        self.assertIn("compare.py", p.stdout)
        self.assertNotIn('"VERSION": "2.0.1"', p.stdout)

    def test_ingest_dry_run_targets_the_requested_version(self):
        p = tasks("--dry-run", "native-ingest", "--version", "2.0.1", "--file",
                  str(REPO / "build/native/native_results.jsonl"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--ingest 2.0.1", p.stdout)

    def test_program_results_are_ingested_against_the_program_list(self):
        """program_results.jsonl holds uids; checking it against the 236 pending record ids would
        refuse every time, so the runner defaults that file to --poly-set-gap."""
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        f = tmp / "program_results.jsonl"
        f.write_text("", encoding="utf-8")
        p = tasks("--dry-run", "native-ingest", "--version", "2.0.1", "--file", str(f))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--poly-set-gap", p.stdout)

    def test_test_forwards_the_binary_to_the_test_process(self):
        """The renderer is resolved *inside* the test subprocess: if OSCAD_BIN is not forwarded, the
        tests silently adjudicate with whatever binary happens to be on PATH (on the owner's machine
        that was a 2021 install that cannot run the pinned BOSL2)."""
        p = tasks("--dry-run", "test", "--openscad", "C:/Program Files/OpenSCAD (Nightly)/openscad.com")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("OSCAD_BIN", p.stdout, "the env dump must show the forwarded binary")
        self.assertIn("openscad.com", p.stdout)
        self.assertIn("--renderer", p.stdout, "the resolved toolchain must be printed before the run")

    def test_test_prints_the_resolved_renderer(self):
        p = tasks("--dry-run", "test")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--renderer", p.stdout)

    def test_eval_forwards_the_binary_too(self):
        p = tasks("--dry-run", "eval", "--openscad", "C:/OpenSCAD/openscad.com", "--fixtures")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--openscad", p.stdout)
        self.assertIn("OSCAD_BIN", p.stdout)

    def test_commit_refuses_without_yes(self):
        p = tasks("commit", "--message", "test")
        # either nothing is staged (clean tree) or it refuses; it must never commit in a test
        self.assertIn(p.returncode, (0, 2))
        if p.returncode == 2:
            self.assertIn("--yes", p.stderr)

    def test_help_lists_the_entry_points(self):
        p = tasks("--help")
        for name in ("native-summarise", "native-ingest", "v2", "reproduce", "test", "eval", "commit"):
            self.assertIn(name, p.stdout)


if __name__ == "__main__":
    unittest.main()
