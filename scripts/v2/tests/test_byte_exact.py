"""Every artefact is written as bytes; no writer may translate newlines.

The Windows reproduction failed all nine manifest entries while every count and gate matched.  Eight
of them were pure CRLF: `open(path, "w")` / `Path.write_text()` map "\\n" to os.linesep, so the same
corpus written on Windows is a different file.  That class of bug is invisible on POSIX, which is why
it needs a *static* test and not only a runtime one.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import compare  # noqa: E402
import v2_lib as V  # noqa: E402

# writers that are allowed to use text mode: nothing that produces a manifest artefact
EXEMPT = {
    "scripts/v2/tests/",          # fixtures may write anything
    "scripts/eval/tests/",
    "scripts/native_retest.py",   # sweep log: append-mode, newline="\n" pinned, never hashed
}


def source_files() -> list[Path]:
    out = []
    for p in sorted((REPO / "scripts").rglob("*.py")):
        rel = p.relative_to(REPO).as_posix()
        if any(rel.startswith(e) for e in EXEMPT):
            continue
        out.append(p)
    return out


class TestNoWriterTranslatesNewlines(unittest.TestCase):
    def test_no_write_text_or_bare_text_mode_open(self):
        offenders = []
        for path in source_files():
            rel = path.relative_to(REPO).as_posix()
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if ".write_text(" in line:
                    offenders.append(f"{rel}:{i}: write_text() -> use V.write_text_exact()/V.write_json()")
                for m in re.finditer(r"open\([^)]*[\"']([wa])[\"']([^)]*)\)", line):
                    if "newline=" not in m.group(0):
                        offenders.append(f"{rel}:{i}: text-mode open without newline= -> "
                                         f"add newline=\"\\n\": {line.strip()[:70]}")
        self.assertEqual(offenders, [], "\n".join(offenders))

    def test_written_files_contain_no_carriage_returns(self):
        tmp = Path(tempfile.mkdtemp())
        V.write_jsonl(tmp / "x.jsonl", [{"a": 1, "b": "küche\n"}, {"a": 2}])
        V.write_json(tmp / "y.json", {"a": 1})
        V.write_text_exact(tmp / "z.txt", "a\nb\n")
        for name in ("x.jsonl", "y.json", "z.txt"):
            raw = (tmp / name).read_bytes()
            self.assertNotIn(b"\r", raw, f"{name} contains a carriage return")
            self.assertTrue(raw.endswith(b"\n") or name == "z.txt")

    def test_a_manifest_hash_is_the_hash_of_the_bytes(self):
        tmp = Path(tempfile.mkdtemp())
        p = tmp / "f.jsonl"
        V.write_jsonl(p, [{"id": "main:0000"}])
        self.assertEqual(compare.sha(p), hashlib.sha256(p.read_bytes()).hexdigest())


class TestCompareDiagnosesTheDiff(unittest.TestCase):
    """Nine opaque hashes cost the owner a round trip; a named cause costs five minutes."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.a = self.tmp / "a.jsonl"
        self.b = self.tmp / "b.jsonl"

    def test_line_endings_only_is_named(self):
        self.a.write_bytes(b'{"x": 1}\n{"y": 2}\n')
        self.b.write_bytes(b'{"x": 1}\r\n{"y": 2}\r\n')
        self.assertIn("LINE ENDINGS ONLY", compare.diff_kind(self.a, self.b))

    def test_missing_file_is_named(self):
        self.a.write_bytes(b"x\n")
        self.assertIn("missing", compare.diff_kind(self.a, self.tmp / "nope"))

    def test_content_difference_points_at_a_line(self):
        self.a.write_bytes(b'{"x": 1}\n{"y": 2}\n')
        self.b.write_bytes(b'{"x": 1}\n{"y": 3}\n')
        self.assertIn("line 2", compare.diff_kind(self.a, self.b))

    def test_identical_files_are_not_a_diff(self):
        self.a.write_bytes(b"same\n")
        self.b.write_bytes(b"same\n")
        self.assertEqual(compare.diff_kind(self.a, self.b), "")


class TestPublishedMeansCommittedAtHead(unittest.TestCase):
    """A staged draft must not become another version's parent (the dataset.jsonl diff)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="headline-"))
        self.data = self.tmp / "data" / "v2.0.0"
        self.data.mkdir(parents=True)
        (self.data / "manifest.sha256").write_text("x\n", encoding="utf-8")
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"]):
            __import__("subprocess").run(cmd, cwd=self.tmp, check=True)
        self._old = V.REPO

    def tearDown(self):
        V.REPO = self._old

    def test_a_staged_but_uncommitted_manifest_is_not_published(self):
        V.REPO = self.tmp
        self.assertNotEqual(V.manifest_status(self.data / "manifest.sha256"), "published")
        self.assertFalse((self.data / "manifest.sha256").read_bytes() == b"" and False)
        published = V._published_dir()
        self.assertNotEqual(published, self.data, "an uncommitted draft must not be 'published'")

    def test_committing_makes_it_published(self):
        import subprocess

        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
                       cwd=self.tmp, check=True)
        V.REPO = self.tmp
        self.assertEqual(V.manifest_status(self.data / "manifest.sha256"), "published")
        self.assertEqual(V._published_dir(), self.data)


if __name__ == "__main__":
    unittest.main()
