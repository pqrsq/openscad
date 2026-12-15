"""The manifest must describe the version, not a story about it.

v2.0.1 shipped nine manifest entries, two of which named files that were never committed.  The
mechanism was a hand-written list in `validate.py`: when a declared file was missing from the version
directory, the code hashed *another version's* copy instead of failing — and on the owner's Windows
machine that copy was a CRLF image, so the published hash matches neither the LF bytes nor any
committed file anywhere.

These tests pin the derived generator: entries exist only for files the version owns, inputs are
staged with provenance, a published version cannot be staged into, and every published manifest is
audited against the *commit* rather than the working tree.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import v2_lib as V  # noqa: E402


def make_version_dir(root: Path, version: str = "v9.9.9", with_cache: bool = False) -> Path:
    """A minimal version directory with every file the manifest is allowed to name."""
    d = root / "data" / version
    d.mkdir(parents=True)
    for name in V.MANIFEST_WRITTEN:
        (d / name).write_bytes(f"{name}\n".encode())
    if with_cache:
        (d / "cache").mkdir()
        for name in V.MANIFEST_INPUTS:
            (d.name and (d / name).write_bytes(b'{}\n'))
    return d


class TestInputSetIsAVersionProperty(unittest.TestCase):
    """v2.0.2 added an input; older versions must keep reproducing their own manifest."""

    def test_the_native_results_input_exists_only_from_v2_0_2(self):
        self.assertNotIn("native_results.jsonl", V.manifest_inputs_for("2.0.0"))
        self.assertNotIn("native_results.jsonl", V.manifest_inputs_for("2.0.1"))
        self.assertIn("native_results.jsonl", V.manifest_inputs_for("2.0.2"))
        self.assertIn("native_results.jsonl", V.manifest_inputs_for("2.1.0"))

    def test_the_two_caches_are_inputs_in_every_version(self):
        for v in ("2.0.0", "2.0.2", "9.9.9"):
            self.assertIn("cache/cgal_retest.jsonl", V.manifest_inputs_for(v))


class TestDerivedManifest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="manifest-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_every_entry_names_a_file_that_exists(self):
        d = make_version_dir(self.tmp)
        V.write_manifest(d)
        lines = (d / "manifest.sha256").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), len(V.MANIFEST_ENTRIES))
        for line in lines:
            digest, name = line.split("  ", 1)
            self.assertTrue((d / name).exists(), name)
            self.assertEqual(hashlib.sha256((d / name).read_bytes()).hexdigest(), digest)

    def test_a_missing_input_is_staged_not_borrowed(self):
        # a version without cache/ must gain the files (byte-identical, provenance recorded)
        d = make_version_dir(self.tmp)
        staged = V.stage_manifest_inputs(d)
        self.assertEqual({s["path"] for s in staged}, set(V.MANIFEST_INPUTS))
        for s in staged:
            self.assertTrue((d / s["path"]).exists())
            # the published copy that owns those bytes -- not necessarily the direct parent: an input
            # can enter the corpus at any published version (native_results.jsonl arrived in v2.0.1)
            self.assertRegex(s["source"], r"^data/v\d+\.\d+\.\d+/")
            self.assertTrue((REPO / s["source"]).exists(), s["source"])
            self.assertEqual(hashlib.sha256((d / s["path"]).read_bytes()).hexdigest(), s["sha256"])

    def test_staged_bytes_are_byte_identical_to_the_published_source(self):
        """A staged input is a *copy*, not a conversion: the manifest must hash the bytes that exist.

        The v2.0.1 defect was a cross-version read whose bytes were never committed; the cure is
        byte-exact staging with provenance, so no transformation may happen on the way in -- not even
        a newline normalisation.  Two of the three inputs are LF in the corpus; `native_results.jsonl`
        is CRLF because it was committed from the Windows sweep, and it is staged CRLF for that
        reason.  Normalising it is a data change, and belongs in a version that says so.
        """
        d = make_version_dir(self.tmp)
        old = V.MANIFEST_INPUTS
        V.MANIFEST_INPUTS = V.MANIFEST_INPUTS_V2        # the v2.0.2 input set, which has the CRLF file
        self.addCleanup(setattr, V, "MANIFEST_INPUTS", old)
        staged = V.stage_manifest_inputs(d)
        for s in staged:
            src = REPO / s["source"]
            self.assertEqual((d / s["path"]).read_bytes(), src.read_bytes(), s["path"])
        crlf = {s["path"] for s in staged if b"\r\n" in (d / s["path"]).read_bytes()}
        self.assertEqual(crlf, {"native_results.jsonl"},
                         "only the native sweep file is CRLF in the corpus; say so if that changes")

    def test_an_input_with_no_published_source_fails_loudly(self):
        # no fallback: if nobody owns the bytes, the build stops instead of inventing a hash
        old = V.MANIFEST_INPUTS
        V.MANIFEST_INPUTS = ("cache/does_not_exist_anywhere.jsonl",) + old[0:0]
        try:
            d = make_version_dir(self.tmp)
            with self.assertRaises(V.ManifestError):
                V.stage_manifest_inputs(d)
        finally:
            V.MANIFEST_INPUTS = old

    def test_a_published_version_can_never_be_staged_into(self):
        real = REPO / "data" / "v2.0.1"
        before = sorted(p.relative_to(real).as_posix() for p in real.rglob("*") if p.is_file())
        with self.assertRaises(V.ManifestError):
            V.stage_manifest_inputs(real)
        after = sorted(p.relative_to(real).as_posix() for p in real.rglob("*") if p.is_file())
        self.assertEqual(before, after, "staging into a published version must change nothing")

    def test_write_manifest_refuses_when_a_written_file_is_absent(self):
        d = make_version_dir(self.tmp)
        (d / "dataset.jsonl").unlink()
        with self.assertRaises(V.ManifestError):
            V.write_manifest(d)

    def test_the_manifest_is_stable_across_two_writes(self):
        d = make_version_dir(self.tmp)
        V.write_manifest(d)
        first = (d / "manifest.sha256").read_bytes()
        V.write_manifest(d)
        self.assertEqual(first, (d / "manifest.sha256").read_bytes())


class TestPublishedManifestsAreAuditedAgainstTheCommit(unittest.TestCase):
    def test_v2_0_0_manifest_is_complete_and_correct(self):
        report = V.audit_published_manifests()
        info = report["versions"]["v2.0.0"]
        self.assertEqual(info["status"], "published")
        self.assertEqual(info["absent_from_commit"], [])
        self.assertEqual(info["hash_mismatch"], [])

    def test_v2_0_1_defect_is_detected_and_explained(self):
        """Known defect, fixed by the next version — pinned here so nobody can quietly drop it.

        Both entries are absent from the commit AND the published hashes are CRLF images of the
        committed v2.0.0 files (+1 byte per line), which is why committing either variant today
        could not make v2.0.1 self-consistent.
        """
        report = V.audit_published_manifests()
        bad = [p for p in report["problems"] if p["version"] == "v2.0.1"]
        self.assertEqual(len(bad), 1)
        self.assertEqual(sorted(bad[0]["absent_from_commit"]),
                         ["cache/cgal_retest.jsonl", "cache/spec_probe.json"])
        for name, evidence in bad[0]["explained"].items():
            self.assertEqual(evidence["kind"], "crlf_image_of_committed_file")
            # one added byte per LF in the committed file: it really is a line-ending image
            self.assertEqual(evidence["bytes_added"],
                             (REPO / "data/v2.0.0" / name).read_bytes().count(b"\n"))
            self.assertTrue(evidence["source"].startswith("v2.0.0/"))

    def test_the_audit_reads_the_commit_not_the_working_tree(self):
        # an untracked file in the working tree must not make a published manifest verify
        ghost = REPO / "data" / "v2.0.1" / "_audit_probe.tmp"
        try:
            ghost.write_bytes(b"not committed\n")
            self.assertFalse(V.committed("data/v2.0.1/_audit_probe.tmp"))
            self.assertTrue(V.committed("data/v2.0.1/manifest.sha256"))
        finally:
            ghost.unlink(missing_ok=True)


class TestGeneratedManifestForANewVersion(unittest.TestCase):
    """The v2.0.2 shape: staged inputs + derived entries, verified the way a publish would be."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="newversion-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_new_version_manifest_names_only_its_own_files(self):
        d = make_version_dir(self.tmp, "v9.9.9")
        V.write_manifest(d)
        names = [l.split("  ", 1)[1] for l in
                 (d / "manifest.sha256").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(names, list(V.MANIFEST_ENTRIES))
        for name in names:
            self.assertTrue((d / name).exists(), f"{name} named but absent")


if __name__ == "__main__":
    unittest.main()
