"""The schema must allow exactly what a native-admitted build writes -- no more, no less.

The first v2.0.1 attempt built 3,755 perfectly good rows and then failed G1 on all of them:

    main:0000: Additional properties are not allowed ('geometry_warrant', ...)

because the draft version directory still held the schema inherited by an *earlier* build that had no
native verdicts, and bootstrap_version() returned early when that file existed.  Extension is now
convergent, and this test builds the exact stale state to prove it.
"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts" / "v2"))

import jsonschema  # noqa: E402
import build  # noqa: E402
import v2_lib as V  # noqa: E402

PUBLISHED = REPO / "data" / "v2.0.0" / "schema.json"


def published_row() -> dict:
    with (REPO / "data" / "v2.0.0" / "dataset.jsonl").open(encoding="utf-8") as fh:
        return json.loads(fh.readline())


def as_native_admitted(row: dict) -> dict:
    """Turn a manifold row into what build.py writes for a torx row admitted on a native verdict."""
    row = copy.deepcopy(row)
    val = row["validation"]
    val["backend"] = "native"
    val["compile"]["status"] = "TOOLING_CRASH"
    val["compile"]["cache_parts"]["backend"] = "native"
    val["geometry_warrant"] = "kernel_native"
    val["kernel_verdict"] = "KERNEL_OK"
    val["native"] = {"verdict": "COMPILED", "openscad_version": "OpenSCAD version 2026.12.12",
                     "openscad_build": "native+sha256:2507d65c", "openscad_build_sha256": "2507d65c",
                     "bosl2_commit": V.BOSL2_COMMIT, "backend": "Manifold",
                     "geometry_verdict": "VALID"}
    val["native_kernel"] = {"id": row["id"], "kernel_verdict": "KERNEL_OK",
                            "mesh_verdict": "WATERTIGHT", "geometry_verdict": "VALID",
                            "open_edges": 0, "nonmanifold_edges": 0,
                            "openscad_version": "OpenSCAD version 2026.12.12",
                            "openscad_build": "native+sha256:2507d65c",
                            "openscad_build_sha256": "2507d65c", "bosl2_commit": V.BOSL2_COMMIT,
                            "backend": "Manifold", "evidence": "neutral",
                            "agrees_with_mesh_admission": True}
    return row


class TestSchemaExtendsForNativeBuilds(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="schema-"))
        self.data = self.tmp / "v2.0.1"
        self.data.mkdir()
        self._old_data = build.DATA
        build.DATA = self.data

    def tearDown(self):
        build.DATA = self._old_data

    def bootstrap(self) -> dict:
        build.bootstrap_version(has_native=True)
        return json.loads((self.data / "schema.json").read_text(encoding="utf-8"))

    def test_stale_draft_schema_is_extended_not_trusted(self):
        """The owner's state: the draft already has a schema -- the unextended one from a failed run."""
        (self.data / "schema.json").write_bytes(PUBLISHED.read_bytes())
        self.assertNotIn("geometry_warrant",
                         json.loads(PUBLISHED.read_text(encoding="utf-8"))["properties"]["validation"]["properties"])
        schema = self.bootstrap()
        props = schema["properties"]["validation"]["properties"]
        self.assertEqual(props["geometry_warrant"]["enum"], ["kernel", "kernel_native", "mesh_only"])
        self.assertIn("native_kernel", props)
        self.assertIn("native", props)
        self.assertIn("native", props["backend"]["enum"])
        self.assertIn("TOOLING_CRASH", props["compile"]["properties"]["status"]["enum"])

    def test_additional_properties_stays_false(self):
        schema = self.bootstrap()
        self.assertIs(schema["properties"]["validation"].get("additionalProperties"), False)
        self.assertIs(schema["properties"]["validation"]["properties"]["native_kernel"]
                      ["additionalProperties"], True)   # the verdict block itself, documented

    def test_extension_is_idempotent(self):
        first = self.bootstrap()
        bytes_before = (self.data / "schema.json").read_bytes()
        changed = build.extend_schema_for_native(first)
        self.assertEqual(changed, [], "a second pass must find nothing to do")
        self.assertEqual((self.data / "schema.json").read_bytes(), bytes_before)
        self.bootstrap()                      # and bootstrap again is a no-op on disk
        self.assertEqual((self.data / "schema.json").read_bytes(), bytes_before)

    def test_the_row_that_broke_g1_now_validates(self):
        row = as_native_admitted(published_row())
        unextended = json.loads(PUBLISHED.read_text(encoding="utf-8"))
        with self.assertRaises(jsonschema.ValidationError) as ctx:
            jsonschema.validate(row, unextended)
        self.assertIn("geometry_warrant", str(ctx.exception))

        extended = self.bootstrap()
        jsonschema.validate(row, extended)     # G1's check, on a real row, without errors

    def test_the_gate_did_not_get_weaker(self):
        """COMPILED is still required of every non-native backend (the allOf branch)."""
        schema = self.bootstrap()
        row = published_row()                  # manifold, COMPILED -- untouched row
        row["validation"]["compile"]["status"] = "TOOLING_CRASH"
        with self.assertRaises(jsonschema.ValidationError) as ctx:
            jsonschema.validate(row, schema)
        self.assertIn("TOOLING_CRASH", str(ctx.exception))

    def test_corpus_of_native_rows_validates(self):
        """The owner's request: a corpus with native-admitted rows must pass G1 by construction."""
        schema = self.bootstrap()
        rows = [as_native_admitted(published_row()) for _ in range(3)]
        for i, row in enumerate(rows):
            row["id"] = f"main:{i:04d}"
        errors = []
        for row in rows:
            errors += [f"{row['id']}: {e.message}"
                       for e in jsonschema.Draft7Validator(schema).iter_errors(row)]
        self.assertEqual(errors, [])


class TestPublishedSchemaUntouched(unittest.TestCase):
    def test_v2_0_0_schema_has_no_native_fields(self):
        schema = json.loads(PUBLISHED.read_text(encoding="utf-8"))
        props = schema["properties"]["validation"]["properties"]
        for field in ("geometry_warrant", "kernel_verdict", "native_kernel", "native"):
            self.assertNotIn(field, props, "v2.0.0 is frozen: its schema must not learn new fields")
        self.assertNotIn("native", props["backend"]["enum"])


if __name__ == "__main__":
    unittest.main()
