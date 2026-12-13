"""A reproduction must consume the published cache, not whatever a previous local run left behind.

The owner's Windows run showed six files SAME and three DIFF: two cache files and dataset.jsonl.  The
caches are inputs (the CGAL retest and the spec probe are produced by their own scripts), so a
reproduction *reads* them -- and `build/v2.0.0-repro/cache/` is not cleaned between runs.  A pre-fix
scratch copy therefore stayed there, kept its CRLF bytes, and changed the dataset rows that depend on
its verdicts.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import compare  # noqa: E402
import v2_lib as V  # noqa: E402

PY = sys.executable
PUBLISHED = REPO / "data" / "v2.0.0"


class TestSeedCache(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cache-"))
        self.pub = self.tmp / "v2.0.0"
        (self.pub / "cache").mkdir(parents=True)
        (self.pub / "cache" / "cgal_retest.jsonl").write_bytes(b'{"uid": "a"}\n')
        (self.pub / "cache" / "spec_probe.json").write_bytes(b'{"M8": {}}\n')
        self.cache = self.tmp / "repro" / "cache"
        self.cache.mkdir(parents=True)

    def seed(self) -> list[str]:
        return V.seed_cache_from_published(cache=self.cache, published=self.pub, scratch=True)

    def test_a_stale_crlf_cache_is_replaced_byte_for_byte(self):
        stale = self.cache / "cgal_retest.jsonl"
        stale.write_bytes(b'{"uid": "a"}\r\n')            # the pre-fix Windows artefact
        changes = self.seed()
        self.assertEqual(stale.read_bytes(), (self.pub / "cache" / "cgal_retest.jsonl").read_bytes())
        self.assertTrue(any("cgal_retest.jsonl" in c for c in changes), changes)

    def test_a_file_that_belongs_to_no_version_is_removed(self):
        stray = self.cache / "old_experiment.json"
        stray.write_bytes(b"{}")
        changes = self.seed()
        self.assertFalse(stray.exists(), "a cache file from nowhere must not become an input")
        self.assertTrue(any("removed" in c for c in changes), changes)

    def test_nothing_to_do_is_reported_as_nothing(self):
        self.seed()
        self.assertEqual(self.seed(), [])

    def test_a_normal_build_is_left_alone(self):
        stale = self.cache / "cgal_retest.jsonl"
        stale.write_bytes(b'{"uid": "mine"}\n')
        self.assertEqual(V.seed_cache_from_published(cache=self.cache, published=self.pub,
                                                     scratch=False), [])
        self.assertEqual(stale.read_bytes(), b'{"uid": "mine"}\n')


class TestSeedingUsesCommittedBytes(unittest.TestCase):
    """The working tree is not an authority: an autocrlf checkout is CRLF, the commit is LF."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="committed-"))
        self.pub = self.tmp / "v2.0.0"
        (self.pub / "cache").mkdir(parents=True)
        self.src = self.pub / "cache" / "cgal_retest.jsonl"
        self.src.write_bytes(b'{"uid": "a"}\r\n')          # what a CRLF checkout looks like
        self.cache = self.tmp / "repro" / "cache"
        self.cache.mkdir(parents=True)

    def test_the_committed_blob_wins_over_the_crlf_checkout(self):
        old = V.committed_bytes
        try:
            V.committed_bytes = lambda p: b'{"uid": "a"}\n'   # the LF bytes at HEAD
            changes = V.seed_cache_from_published(cache=self.cache, published=self.pub, scratch=True)
        finally:
            V.committed_bytes = old
        self.assertEqual((self.cache / "cgal_retest.jsonl").read_bytes(), b'{"uid": "a"}\n')
        self.assertNotIn(b"\r", (self.cache / "cgal_retest.jsonl").read_bytes())
        self.assertTrue(any("committed blob" in c for c in changes), changes)

    def test_the_real_published_cache_seeds_without_carriage_returns(self):
        if not (PUBLISHED / "cache").exists():
            self.skipTest("no published cache")
        target = self.tmp / "real" / "cache"
        target.mkdir(parents=True)
        V.seed_cache_from_published(cache=target, published=PUBLISHED, scratch=True)
        for name in ("cgal_retest.jsonl", "spec_probe.json"):
            seeded = (target / name).read_bytes()
            self.assertEqual(seeded, V.committed_bytes(PUBLISHED / "cache" / name)
                             or (PUBLISHED / "cache" / name).read_bytes(), name)
            self.assertNotIn(b"\r\n", seeded, f"{name} was seeded with CRLF")


class TestCompareNamesTheDifference(unittest.TestCase):
    def test_first_differing_line_and_field_are_named(self):
        tmp = Path(tempfile.mkdtemp())
        a, b = tmp / "a.jsonl", tmp / "b.jsonl"
        rows = [{"id": "main:0000", "validation": {"volume": 1.0}},
                {"id": "main:0001", "validation": {"volume": 2.0}}]
        a.write_bytes(b"".join((json.dumps(r) + "\n").encode() for r in rows))
        rows[1]["validation"] = {"volume": 3.0}
        b.write_bytes(b"".join((json.dumps(r) + "\n").encode() for r in rows))
        d = compare.first_difference(a, b)
        self.assertEqual(d["line"], 2)
        self.assertEqual(d["fields"], ["validation"])

    def test_the_subkeys_of_a_row_are_named_with_both_values(self):
        expected = json.dumps({"id": "main:0992", "validation": {"volume": {"mm3": 4419.4174},
                                                                 "param_checks": [{"status": "PASS"}]}})
        actual = json.dumps({"id": "main:0992", "validation": {"volume": {"mm3": 4420.0},
                                                               "param_checks": [{"status": "SKIP"}]}})
        diffs = {d["key"]: (d["expected"], d["actual"]) for d in compare.line_key_diff(expected, actual)}
        self.assertIn("validation.volume.mm3", diffs)
        self.assertIn("validation.param_checks[0].status", diffs)
        self.assertEqual(diffs["validation.volume.mm3"][0], "4419.4174")

    def test_a_platform_dependent_value_is_flagged(self):
        expected = json.dumps({"id": "x", "provenance": {"source_file": "versions/a.json"}})
        actual = json.dumps({"id": "x", "provenance": {"source_file": "C:\\work\\versions\\a.json"}})
        flagged = [d for d in compare.line_key_diff(expected, actual) if d["platform"]]
        self.assertTrue(flagged, "a Windows path in a record must be called out, not just printed")

    def test_a_crlf_difference_is_not_a_content_difference(self):
        tmp = Path(tempfile.mkdtemp())
        a, b = tmp / "a.jsonl", tmp / "b.jsonl"
        a.write_bytes(b'{"x": 1}\n')
        b.write_bytes(b'{"x": 1}\r\n')
        self.assertIn("LINE ENDINGS ONLY", compare.diff_kind(a, b))


class TestReproductionIgnoresAStaleScratchCache(unittest.TestCase):
    """The owner's exact failure, end to end: plant a bad cache, reproduce, expect the published bytes."""

    scratch = REPO / "build" / "v2.0.0-repro"

    def run_repro(self) -> None:
        env = dict(os.environ, V2_SCRATCH="1", VERSION="2.0.0")
        for script in ("build.py", "split.py"):
            p = subprocess.run([PY, str(REPO / "scripts" / "v2" / script)], capture_output=True,
                               text=True, timeout=600, env=env)
            self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-2000:])

    def test_a_perturbed_scratch_cache_cannot_change_the_corpus(self):
        self.scratch.mkdir(parents=True, exist_ok=True)
        cache = self.scratch / "cache"
        cache.mkdir(exist_ok=True)
        rows = [json.loads(l) for l in (PUBLISHED / "cache" / "cgal_retest.jsonl")
                .read_text(encoding="utf-8").splitlines() if l.strip()]

        # reference: a build with a clean cache.  (validate.py fills param_checks afterwards, so the
        # comparison is build+split against build+split -- same pipeline, only the cache differs.)
        for f in Path(cache).glob("*"):
            f.unlink()
        self.run_repro()
        reference = (self.scratch / "dataset.jsonl").read_bytes()

        # now the owner's state: a pre-fix CRLF cache with a perturbed verdict, plus a stray file
        rows[0]["volume_mm3"] = round(float(rows[0].get("volume_mm3") or 1.0) * 1.37, 3)
        (cache / "cgal_retest.jsonl").write_bytes(
            b"".join((json.dumps(r, ensure_ascii=False) + "\r\n").encode() for r in rows))
        (cache / "stale_experiment.json").write_bytes(b"{}")
        self.run_repro()

        self.assertEqual((self.scratch / "dataset.jsonl").read_bytes(), reference,
                         "a stale scratch cache changed the reproduction")
        for name in ("cgal_retest.jsonl", "spec_probe.json"):
            # nothing regenerates these: the reproduction must have re-seeded them from the *committed*
            # bytes (a CRLF checkout must not be able to leak into the corpus)
            want = V.committed_bytes(PUBLISHED / "cache" / name) or (PUBLISHED / "cache" / name).read_bytes()
            self.assertEqual((cache / name).read_bytes(), want,
                             f"cache/{name} was reused instead of re-seeded")
        self.assertFalse((cache / "stale_experiment.json").exists(),
                         "a cache file belonging to no version must be removed")


if __name__ == "__main__":
    unittest.main()
