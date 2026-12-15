"""regressions for the two bugs the owner's Windows run exposed.

BUG 1  `native-ingest` published nothing.  `--ingest` sat behind the resume check, so a *finished*
       sweep hit `nothing to do ... already have a verdict` and returned before publishing; the
       version then had zero native verdicts and v2.0.1 was v2.0.0 under a new name.

BUG 2  G1 failed on Windows because provenance carried backslashes:
       `versions\\Current\\V.1.5.0\\data\\dataset-shuffled.json` fails the schema's
       `^versions/.*\\.json$`.  Paths are now normalised at write time, which is a no-op on POSIX and
       therefore cannot change a byte of v2.0.0.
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
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import native_retest as N  # noqa: E402
import v2_lib as V  # noqa: E402

STUB = REPO / "scripts" / "v2" / "tests" / "stub_openscad.py"
PY = sys.executable


def make_stub(tmp: Path) -> Path:
    p = tmp / "openscad"
    p.write_text(f'#!/bin/sh\nexec "{PY}" "{STUB}" "$@"\n', encoding="utf-8")
    p.chmod(0o755)
    return p


class TestIngestPublishesFinishedSweeps(unittest.TestCase):
    """The exact scenario: sweep finished, every row has a verdict, then ingest."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ingest-"))
        self.stub = make_stub(self.tmp)
        self.data_root = self.tmp / "data"
        self.data_root.mkdir()
        self.out = self.tmp / "native_results.jsonl"
        self.pending = self.tmp / "pending.jsonl"
        self.pending.write_text(
            "".join(json.dumps({"id": f"main:{i:04d}", "code": "cube(10);"}) + "\n" for i in range(3)),
            encoding="utf-8")

    def run_runner(self, *args: str, env_extra=None):
        env = dict(os.environ, V2_DATA_ROOT=str(self.data_root), **(env_extra or {}))
        return subprocess.run([PY, str(REPO / "scripts" / "native_retest.py"),
                               "--openscad", str(self.stub), "--pending", str(self.pending),
                               "--out", str(self.out), *args],
                              capture_output=True, text=True, timeout=180, env=env)

    def test_ingest_runs_even_when_every_row_already_has_a_verdict(self):
        p = self.run_runner("--jobs", "3")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(self.out.exists())
        # the state that used to stop the publish: a second run renders nothing
        quiet = self.run_runner()
        self.assertIn("nothing to do", quiet.stdout)

        # second invocation: nothing left to render -- and that must NOT stop the publish
        p2 = self.run_runner("--ingest", "2.0.1")
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
        self.assertIn("ingested ->", p2.stdout)
        target = self.data_root / "v2.0.1" / "native_results.jsonl"
        self.assertTrue(target.exists(), "ingest must create the destination file")
        self.assertEqual(len(target.read_text(encoding="utf-8").strip().splitlines()), 3)

    def test_published_rows_are_visible_to_build(self):
        self.run_runner("--jobs", "3")
        self.assertEqual(self.run_runner("--ingest", "2.0.1").returncode, 0)
        import build

        old_data, old_pub = V.DATA, V.PUBLISHED
        try:
            V.DATA = V.PUBLISHED = self.data_root / "v2.0.1"
            index = build.native_index()
            self.assertEqual(len(index), 3, "build.py must see the ingested verdicts")
            self.assertEqual(set(index), {"main:0000", "main:0001", "main:0002"})
        finally:
            V.DATA, V.PUBLISHED = old_data, old_pub

    def test_ingest_merges_sweeps_instead_of_overwriting(self):
        self.run_runner("--jobs", "3")
        self.assertEqual(self.run_runner("--ingest", "2.0.1").returncode, 0)
        # a second, disjoint sweep (programs keyed by uid) must be merged, not replace the first.
        # Real uids from the corpus, so the code lookup resolves (a made-up uid has no program).
        progs = self.tmp / "programs.jsonl"
        progs.write_text("".join(json.dumps({"uid": u}) + "\n" for u in N.polyset_uids()[:2]),
                         encoding="utf-8")
        env = dict(os.environ, V2_DATA_ROOT=str(self.data_root))
        p = subprocess.run([PY, str(REPO / "scripts" / "native_retest.py"), "--openscad", str(self.stub),
                            "--programs", str(progs), "--out", str(self.tmp / "program_results.jsonl"),
                            "--jobs", "2"], capture_output=True, text=True, timeout=180, env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p2 = subprocess.run([PY, str(REPO / "scripts" / "native_retest.py"), "--ingest", "2.0.1",
                             "--out", str(self.tmp / "program_results.jsonl"),
                             "--programs", str(progs)],
                            capture_output=True, text=True, timeout=180, env=env)
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
        rows = [json.loads(l) for l in (self.data_root / "v2.0.1" / "native_results.jsonl")
                .read_text(encoding="utf-8").strip().splitlines()]
        self.assertEqual(len(rows), 5, "3 record rows + 2 program rows, merged by id")
        kinds = {r.get("id_kind") for r in rows}
        self.assertEqual(kinds, {"record", "uid"})


class TestFrozenMeansCommitted(unittest.TestCase):
    """A manifest on disk is a scratch build; only a committed manifest is a publication.

    The owner's v2.0.1 build failed, left data/v2.0.1/manifest.sha256 behind, and the guard then
    refused every ingest attempt *because* of that file -- a deadlock around an artefact that was
    never published.
    """

    def test_published_version_is_the_committed_one(self):
        self.assertEqual(V.manifest_status(REPO / "data" / "v2.0.0" / "manifest.sha256"), "published")

    def test_missing_manifest_is_absent(self):
        self.assertEqual(V.manifest_status(REPO / "data" / "v9.9.9" / "manifest.sha256"), "absent")

    def test_manifest_outside_the_repository_is_scratch(self):
        p = Path(tempfile.mkdtemp()) / "manifest.sha256"
        p.write_text("x", encoding="utf-8")
        self.assertEqual(V.manifest_status(p), "scratch")

    def test_uncommitted_manifest_in_a_git_checkout_is_scratch(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "data" / "v2.0.1").mkdir(parents=True)
        (tmp / "data" / "v2.0.1" / "manifest.sha256").write_text("deadbeef\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        subprocess.run(["git", "add", "-A"], cwd=tmp, check=True)
        old = V.REPO
        try:
            V.REPO = tmp
            self.assertEqual(V.manifest_status(tmp / "data" / "v2.0.1" / "manifest.sha256"), "scratch")
            subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
                           cwd=tmp, check=True)
            self.assertEqual(V.manifest_status(tmp / "data" / "v2.0.1" / "manifest.sha256"), "published")
        finally:
            V.REPO = old


class TestParentVersion(unittest.TestCase):
    """Which version a build inherits from.  Publishing v2.0.1 exposed the bug: the rule was "newest
    published", so reproducing v2.0.0 inherited v2.0.1's schema, cache and native inputs — a gate
    passing on another version's evidence."""

    def _parent(self, version):
        env = dict(os.environ, VERSION=version)
        out = subprocess.run([PY, "-c", "import sys; sys.path.insert(0, 'scripts/v2');"
                              "import v2_lib as V; print(V.PUBLISHED.name)"],
                             cwd=REPO, env=env, capture_output=True, text=True, check=True)
        return out.stdout.strip()

    def test_a_published_version_is_its_own_parent(self):
        # a reproduction must rebuild from its own committed inputs, never from a newer sibling
        self.assertEqual(self._parent("2.0.0"), "v2.0.0")

    def test_a_future_version_inherits_the_newest_older_published_one(self):
        # computed, not hard-coded: publishing v2.0.2 must move the parent without editing this test
        published = sorted((p.parent for p in (REPO / "data").glob("v*/manifest.sha256")
                            if V.manifest_status(p) == "published"),
                           key=V._version_key)
        self.assertTrue(published, "no published versions in this checkout")
        self.assertEqual(self._parent("9.9.9"), published[-1].name)

    def test_version_order_is_numeric_not_lexicographic(self):
        self.assertGreater(v_key("v2.0.10"), v_key("v2.0.9"))
        self.assertLess(v_key("v2.0.9"), v_key("v2.0.10"))


def v_key(name):
    return V._version_key(REPO / "data" / name)


class TestIngestRepairsScratchBuilds(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="scratch-"))
        self.data_root = self.tmp / "data"
        (self.data_root / "v2.0.1").mkdir(parents=True)
        # exactly the state a failed build leaves behind
        (self.data_root / "v2.0.1" / "manifest.sha256").write_text("0" * 64 + "  dataset.jsonl\n",
                                                                   encoding="utf-8")
        self.stub = make_stub(self.tmp)
        self.pending = self.tmp / "pending.jsonl"
        self.pending.write_text(
            "".join(json.dumps({"id": f"main:{i:04d}", "code": "cube(10);"}) + "\n" for i in range(3)),
            encoding="utf-8")
        self.out = self.tmp / "native_results.jsonl"

    def run_runner(self, *args: str):
        env = dict(os.environ, V2_DATA_ROOT=str(self.data_root))
        return subprocess.run([PY, str(REPO / "scripts" / "native_retest.py"),
                               "--openscad", str(self.stub), "--pending", str(self.pending),
                               "--out", str(self.out), *args],
                              capture_output=True, text=True, timeout=180, env=env)

    def test_ingest_into_an_uncommitted_manifest_warns_but_writes(self):
        self.assertEqual(self.run_runner("--jobs", "3").returncode, 0)
        p = self.run_runner("--ingest", "2.0.1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("uncommitted manifest", p.stderr)
        self.assertIn("ingested ->", p.stdout)
        rows = (self.data_root / "v2.0.1" / "native_results.jsonl").read_text(encoding="utf-8")
        self.assertEqual(len(rows.strip().splitlines()), 3)

    def test_build_then_ingest_then_build_converges(self):
        """The deadlock regression: ingest must repair, and a rebuild must see the verdicts."""
        import build

        self.assertEqual(self.run_runner("--jobs", "3").returncode, 0)
        for round_ in (1, 2):
            p = self.run_runner("--ingest", "2.0.1")
            self.assertEqual(p.returncode, 0, f"round {round_}: {p.stdout}{p.stderr}")
            # a rebuild regenerates the manifest; ingest must still be possible afterwards
            (self.data_root / "manifest.tmp").write_text("x", encoding="utf-8")
            old_data, old_pub = V.DATA, V.PUBLISHED
            try:
                V.DATA = V.PUBLISHED = self.data_root / "v2.0.1"
                self.assertEqual(len(build.native_index()), 3, f"round {round_}")
            finally:
                V.DATA, V.PUBLISHED = old_data, old_pub

    def test_published_target_still_refuses(self):
        p = self.run_runner("--jobs", "3")
        self.assertEqual(p.returncode, 0, p.stderr)
        published = tempfile.mkdtemp()
        env = dict(os.environ, V2_DATA_ROOT=str(REPO / "data"))
        # data/v2.0.0 is committed: writing verdicts into it must fail
        out = subprocess.run([PY, str(REPO / "scripts" / "native_retest.py"), "--ingest", "2.0.0",
                              "--out", str(self.out), "--pending", str(self.pending)],
                             capture_output=True, text=True, timeout=120, env=env)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("published", out.stderr)


class TestG10RefusesToIgnoreEvidence(unittest.TestCase):
    """A SKIP while verdicts for the same rows sit on disk is the failure mode, not a pass."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="g10-"))
        self.data = self.tmp / "v2.0.1"
        self.data.mkdir()
        (self.data / "case.jsonl").write_text("", encoding="utf-8")
        self.ids = ["main:0000", "main:0001"]
        self.summary = {"native_coverage": {"pending_ids": self.ids}}
        self.evidence_dir = self.tmp / "native"
        self.evidence_dir.mkdir()
        self.evidence = self.evidence_dir / "native_results.jsonl"

    def test_skip_when_there_is_no_evidence_anywhere(self):
        import validate

        g = validate.native_coverage(self.data, [], self.summary, evidence_root=self.evidence_dir)
        self.assertEqual(g["status"], "SKIP")
        self.assertFalse(g["evidence_on_disk"]["rows"])

    def test_fails_when_evidence_exists_but_was_not_ingested(self):
        import validate

        self.evidence.write_text(
            "".join(json.dumps({"id": i, "verdict": "COMPILED", "geometry_verdict": "VALID"}) + "\n"
                    for i in self.ids), encoding="utf-8")
        g = validate.native_coverage(self.data, [], self.summary, evidence_root=self.evidence_dir)
        self.assertEqual(g["status"], "FAIL")
        self.assertIn("BLOCKED", g["note"])
        self.assertIn("native-ingest --version 2.0.1", g["note"])
        self.assertEqual(g["covered"], 0)

    def test_a_reproduction_target_is_not_blocked_by_local_sweeps(self):
        """build/vX-repro reproduces *published* bytes; a local sweep must not fail it."""
        import validate

        self.evidence.write_text(json.dumps({"id": self.ids[0], "verdict": "COMPILED"}) + "\n",
                                 encoding="utf-8")
        # a repro target that does not itself own native results: since v2.0.2 `native_results.jsonl`
        # is a staged input, so a *reused* repro directory may legitimately contain one and the test's
        # premise (evidence exists only as an un-ingested local sweep) would be false
        repro = Path(tempfile.mkdtemp(prefix="v9.9.8-repro-", dir=REPO / "build"))
        self.addCleanup(shutil.rmtree, repro, True)
        g = validate.native_coverage(repro, [], self.summary, evidence_root=self.evidence_dir)
        self.assertEqual(g["status"], "SKIP")
        self.assertIn("published version", g["note"])

    def test_published_version_may_skip_because_the_artefact_has_none(self):
        import validate

        self.evidence.write_text(json.dumps({"id": self.ids[0], "verdict": "COMPILED"}) + "\n",
                                 encoding="utf-8")
        published = REPO / "data" / "v2.0.0"
        g = validate.native_coverage(published, [], self.summary, evidence_root=self.evidence_dir)
        self.assertEqual(g["status"], "SKIP")
        self.assertIn("published version", g["note"])


class TestWarrantAndForcedProbe(unittest.TestCase):
    """What the PolySet finding means for a row's label, and what a forced-wrap probe may do."""

    def comp(self, tail: str) -> dict:
        return {"stderr_tail": tail, "status": "COMPILED"}

    MANIFOLD = "Top level object is a 3D object (manifold):\n   Status:     NoError\n"
    POLYSET = "Top level object is a 3D object (PolySet):\n   Convex:       no\n   Triangles:    4120\n"

    def native(self, geometry: str, **over) -> dict:
        row = {"id": "0018f3c18203c3ba", "verdict": "COMPILED", "geometry_verdict": geometry,
               "kernel_verdict": "POLYSET_UNVERIFIED" if geometry == "POLYSET_UNVERIFIED" else "KERNEL_OK",
               "mesh_verdict": "CLOSED", "open_edges": 0, "nonmanifold_edges": 2,
               "openscad_version": "OpenSCAD version 2026.12.12", "openscad_build": "native-x",
               "openscad_build_sha256": "2507d65c", "bosl2_commit": V.BOSL2_COMMIT, "backend": "Manifold"}
        row.update(over)
        return row

    def test_wasm_kernel_verdict_is_the_strongest_warrant(self):
        import build

        warrant, kv, block = build.geometry_warrant(self.comp(self.MANIFOLD), None)
        self.assertEqual(warrant, "kernel")
        self.assertIsNone(block)

    def test_native_verdict_upgrades_a_polyset_program(self):
        import build

        warrant, kv, block = build.geometry_warrant(self.comp(self.POLYSET), self.native("VALID"))
        self.assertEqual(warrant, "kernel_native")
        self.assertEqual(block["evidence"], "neutral")

    def test_still_polyset_is_mesh_only_and_not_a_dispute(self):
        """All 1,163 native re-renders came back POLYSET_UNVERIFIED: that is not evidence against."""
        import build

        warrant, kv, block = build.geometry_warrant(self.comp(self.POLYSET),
                                                    self.native("POLYSET_UNVERIFIED"))
        self.assertEqual(warrant, "mesh_only")
        self.assertEqual(kv, "POLYSET_UNVERIFIED")
        self.assertEqual(block["evidence"], "neutral")
        self.assertTrue(block["agrees_with_mesh_admission"])

    def test_a_negative_verdict_is_a_dispute(self):
        import build

        _w, _kv, block = build.geometry_warrant(self.comp(self.POLYSET), self.native("POLYSET_OPEN"))
        self.assertEqual(block["evidence"], "against")

    def test_warrant_is_emitted_for_record_level_evidence_too(self):
        """Gating on the program sweep left 236 kernel_native rows labelled mesh_only."""
        import build

        self.assertFalse(build.emits_warrant({}, {}), "v2.0.0 reproduction must stay byte-identical")
        self.assertTrue(build.emits_warrant({"main:0000": {}}, {}), "record verdicts are evidence")
        self.assertTrue(build.emits_warrant({}, {"0018f3c18203c3ba": {}}))

    def test_forced_probe_never_upgrades_a_warrant(self):
        import build

        probe = self.native("VALID", kernel_probe="forced_kernel_wrap",
                            transform={"op": "render_wrapper", "detail": "render() wrapper"})
        warrant, _kv, block = build.geometry_warrant(self.comp(self.POLYSET), probe)
        self.assertEqual(warrant, "mesh_only", "a probe measures a verification copy, not the program")
        self.assertEqual(block["kernel_probe"], "forced_kernel_wrap")
        self.assertIn("render()", block["probe_transform"])

    def test_forced_probe_can_disprove_a_row(self):
        import build

        probe = self.native("MESH_KERNEL_DISAGREE", kernel_probe="forced_kernel_wrap",
                            transform={"op": "render_wrapper", "detail": "x"})
        _w, _kv, block = build.geometry_warrant(self.comp(self.POLYSET), probe)
        self.assertEqual(block["evidence"], "against")


class TestPosixPaths(unittest.TestCase):
    def test_windows_separators_are_normalised(self):
        from pathlib import PureWindowsPath

        raw = PureWindowsPath("versions\\Current\\V.1.5.0\\data\\dataset-shuffled.json")
        self.assertIn("\\", str(raw))
        self.assertEqual(V.posix(raw), "versions/Current/V.1.5.0/data/dataset-shuffled.json")

    def test_schema_pattern_accepts_the_normalised_form_only(self):
        import re

        schema = json.loads((REPO / "data" / "v2.0.0" / "schema.json").read_text(encoding="utf-8"))
        pattern = re.compile(schema["properties"]["provenance"]["properties"]["source_file"]["pattern"])
        self.assertTrue(pattern.match("versions/Current/V.1.5.0/data/dataset.json"))
        self.assertFalse(pattern.match("versions\\Current\\V.1.5.0\\data\\dataset.json"))

    def test_provenance_is_posix_and_hash_stable(self):
        from pathlib import PureWindowsPath

        class Rec:
            source = "main"
            record_id = "main:0000"
            prompt = "make a cube"
            code = "cube(10);"

        src = V.SOURCES["main"]
        prov = V.provenance(Rec(), 0)
        self.assertTrue(prov["source_file"].endswith(".json"))
        self.assertNotIn("\\", prov["source_file"])
        self.assertEqual(prov["source_file"], V.posix(src.relative_to(V.REPO)))
        # idempotent: normalising an already-posix path changes nothing
        self.assertEqual(V.posix(prov["source_file"]), prov["source_file"])
        self.assertEqual(V.posix(PureWindowsPath(prov["source_file"])), prov["source_file"])


if __name__ == "__main__":
    unittest.main()
