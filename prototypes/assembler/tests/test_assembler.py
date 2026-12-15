"""Tests for the deterministic BOSL2 assembler (A2) and its ceiling harness (A3).

The assertions that matter here are the *refusals*: a spec outside the schema must come back
UNSUPPORTED rather than approximated, a physically impossible spec must come back INVALID with a
named cause, and nothing in the pipeline may invent a parameter the gold program did not carry.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

import assembler as A  # noqa: E402
import ceiling as C    # noqa: E402


def gear(**kw):
    spec = {"spec_version": "assembler/2", "family": "gear", "module": 2, "teeth": 16, "thickness": 10}
    spec.update(kw)
    return spec


def screw(**kw):
    spec = {"spec_version": "assembler/2", "family": "screw", "spec": "M6", "length": 20}
    spec.update(kw)
    return spec


def nut(**kw):
    spec = {"spec_version": "assembler/2", "family": "nut", "spec": "M6"}
    spec.update(kw)
    return spec


class TestTablesAreThePinnedOnes(unittest.TestCase):
    """The numbers must come from third_party/BOSL2, not from memory."""

    def test_iso4032_widths(self):
        t = A.tables()
        self.assertEqual(t.nut("M3")["width"], 5.5)
        self.assertEqual(t.nut("M6")["width"], 10.0)
        self.assertEqual(t.nut("M8")["width"], 13.0)
        self.assertEqual(t.nut("M6")["thickness"], 5.0)     # normal, the ISO 4032 mid value

    def test_metric_pitches(self):
        t = A.tables()
        self.assertEqual(t.pitch("M6"), 1.0)
        self.assertEqual(t.pitch("M6", "fine"), 0.75)
        self.assertEqual(t.pitch("M3"), 0.5)
        self.assertIsNone(t.pitch("M3", "extra fine"))      # BOSL2 has no extra-fine M3

    def test_the_source_is_the_vendored_file(self):
        self.assertIn("third_party/BOSL2", A.tables().source)


class TestSchemaBoundary(unittest.TestCase):
    def test_the_three_families_validate(self):
        for spec in (gear(shaft_diam=5), screw(head="socket", drive="hex"), nut(thread="coarse")):
            self.assertEqual(A.validate(spec)["verdict"], A.EMITTED, spec)

    def test_another_family_is_unsupported(self):
        res = A.assemble({"spec_version": "assembler/2", "family": "pulley", "d": 10})
        self.assertEqual(res["verdict"], A.UNSUPPORTED)
        self.assertIsNone(res["code"])

    def test_a_helical_gear_is_assembled_in_v2(self):
        # v1 refused this; v2 emits it because helical is a documented spur_gear argument
        res = A.assemble(gear(helical=15))
        self.assertEqual(res["verdict"], A.EMITTED)
        self.assertIn("helical=15", res["code"])

    def test_a_helix_angle_at_bosl2s_bound_is_invalid_not_approximated(self):
        # BOSL2 asserts |helical| < 90; a spec at 90 is expressible but not buildable
        res = A.assemble(gear(helical=90))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "SCHEMA_VIOLATION")

    def test_a_version_1_spec_is_unsupported(self):
        res = A.assemble({**gear(), "spec_version": "assembler/1"})
        self.assertEqual(res["verdict"], A.UNSUPPORTED)

    def test_an_unknown_head_is_unsupported(self):
        self.assertEqual(A.assemble(screw(head="wing"))["verdict"], A.UNSUPPORTED)

    def test_a_missing_required_field_is_invalid(self):
        bad = {"spec_version": "assembler/2", "family": "gear", "module": 2, "thickness": 5}
        self.assertEqual(A.assemble(bad)["verdict"], A.INVALID)

    def test_a_wrong_spec_version_is_unsupported(self):
        res = A.assemble({**nut(), "spec_version": "assembler/9"})
        self.assertEqual(res["verdict"], A.UNSUPPORTED)

    def test_a_field_from_another_family_is_refused(self):
        # a gear with a screw length: schema types pass, the family field set does not
        res = A.assemble(gear(length=20))
        self.assertEqual(res["verdict"], A.UNSUPPORTED)
        self.assertEqual(res["problems"][0]["code"], "FIELD_NOT_IN_FAMILY_SCHEMA")


class TestEngineeringConstraints(unittest.TestCase):
    def test_a_bore_that_breaks_through_the_teeth_is_invalid(self):
        # m=2, z=16: root radius 13.5 mm; half a module of rim is the minimum
        self.assertEqual(A.validate(gear(shaft_diam=25))["verdict"], A.EMITTED)
        res = A.assemble(gear(shaft_diam=26))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "SHAFT_LEAVES_NO_RIM")

    def test_across_flats_is_not_a_free_parameter(self):
        self.assertEqual(A.validate(nut(nutwidth=10))["verdict"], A.EMITTED)
        res = A.assemble(nut(nutwidth=12))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "NUTWIDTH_CONTRADICTS_ISO4032")

    def test_a_thread_class_without_a_pitch_is_invalid(self):
        res = A.assemble(nut(spec="M3", thread="extra fine"))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "THREAD_CLASS_UNKNOWN")

    def test_an_unthreaded_nut_is_allowed(self):
        self.assertEqual(A.validate(nut(spec="M5", thread="none"))["verdict"], A.EMITTED)

    def test_a_diameter_outside_the_table_is_invalid(self):
        res = A.assemble(screw(spec="M1.5", length=6))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "SPEC_NOT_IN_BOSL2")

    def test_a_screw_length_out_of_scale_is_invalid(self):
        res = A.assemble(screw(spec="M3", length=61))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "LENGTH_OUT_OF_SCALE")

    def test_a_drive_without_a_head_is_invalid(self):
        res = A.assemble(screw(head="none", drive="hex"))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "DRIVE_WITHOUT_HEAD")

    def test_face_width_is_a_design_choice_not_a_violation(self):
        # 20 mm face on a module-1 gear is unusual, not impossible: the schema bounds it, the
        # constraint set does not second-guess it
        self.assertEqual(A.validate(gear(module=1, teeth=40, thickness=20))["verdict"], A.EMITTED)


class TestEmissionIsDeterministic(unittest.TestCase):
    def test_byte_identical_across_calls(self):
        spec = gear(module=2.0, teeth=16, thickness=10.0, shaft_diam=5.0)
        self.assertEqual(A.emit(spec).encode(), A.emit(spec).encode())

    def test_no_carriage_returns(self):
        for spec in (gear(), screw(), nut()):
            self.assertNotIn("\r", A.emit(spec))

    def test_numbers_are_quantised_and_clean(self):
        code = A.emit(gear(module=0.1 + 0.2, teeth=16, thickness=10))
        self.assertIn("mod=0.3", code)                 # not 0.30000000000000004
        self.assertNotIn("e-", code)
        self.assertNotIn("0000", code.split("mod=")[1].split(",")[0])

    def test_argument_order_is_fixed(self):
        a = A.emit(screw(spec="M6", length=20, head="socket", drive="hex"))
        b = A.emit({"drive": "hex", "head": "socket", "length": 20, "spec": "M6",
                    "family": "screw", "spec_version": "assembler/2"})
        self.assertEqual(a, b)

    def test_a_named_thickness_class_is_emitted_as_a_string(self):
        self.assertIn('thickness="thin"', A.emit(nut(thickness="thin")))
        self.assertIn("thickness=5", A.emit(nut(thickness=5)))

    def test_emit_refuses_an_invalid_spec(self):
        with self.assertRaises(ValueError):
            A.emit(gear(shaft_diam=28))


class TestExpectationsAreQuantised(unittest.TestCase):
    def test_gear_geometry(self):
        e = A.expectations(gear(module=2, teeth=16, thickness=10, shaft_diam=5))
        self.assertEqual((e["pitch_diameter"], e["tip_diameter"], e["root_diameter"]), (32.0, 36.0, 27.0))
        self.assertEqual(e["precision_mm"], 0.001)

    def test_every_expectation_is_a_multiple_of_the_documented_precision(self):
        e = A.expectations(screw(spec="M6", length=20))
        for key in ("major_diameter", "pitch", "length"):
            self.assertEqual(e[key], round(e[key], 3), key)

    def test_nut_named_thickness_maps_to_the_table(self):
        self.assertEqual(A.expectations(nut(spec="M6", thickness="normal"))["thickness"], 5.0)
        self.assertEqual(A.expectations(nut(spec="M6", thickness="thin"))["thickness"], 3.2)


class TestDerivationFromGoldRows(unittest.TestCase):
    """A3's front half: a spec may only be derived from what the row actually contains."""

    def row(self, family, code, params, **kw):
        return {"id": "x:0", "family": family, "code": code, "params": params,
                "groups": {"program_uid": "u"}, "splits": {"split": "train"},
                "language": "EN", "validation": {"geometry_warrant": "kernel",
                                                 "bbox": {"extents": [1, 1, 1]},
                                                 "volume": {"mm3": 1.0}}, **kw}

    def test_a_plain_spur_gear_derives(self):
        d = C.derive_spec(self.row("Gear", "include <BOSL2/gears.scad>\n"
                                   "spur_gear(mod=2, teeth=16, thickness=10, shaft_diam=5);",
                                   {"module": 2.0, "teeth": 16, "thickness": 10, "pitch_diameter": 32.0}))
        self.assertEqual(d["verdict"], C.DERIVABLE)
        self.assertEqual(d["spec"]["shaft_diam"], 5.0)

    def test_a_helical_gear_derives_with_its_helix_angle(self):
        # schema v2: helical is a documented argument of the pinned spur_gear, so it is derivable
        d = C.derive_spec(self.row("Gear", "spur_gear(mod=2, teeth=16, thickness=10, helical=15);",
                                   {"module": 2.0, "teeth": 16, "thickness": 10}))
        self.assertEqual(d["verdict"], C.DERIVABLE)
        self.assertEqual(d["spec"]["helical"], 15.0)

    def test_a_herringbone_helical_gear_derives(self):
        d = C.derive_spec(self.row(
            "Gear", "spur_gear(mod=2, teeth=18, thickness=8, helical=30, herringbone=true, "
                    "slices=9, pressure_angle=25);",
            {"module": 2.0, "teeth": 18, "thickness": 8}))
        self.assertEqual(d["verdict"], C.DERIVABLE)
        self.assertEqual(d["spec"]["herringbone"], True)
        self.assertEqual(d["spec"]["slices"], 9)
        self.assertEqual(d["spec"]["pressure_angle"], 25.0)

    def test_a_gear_argument_outside_the_schema_is_still_not_derivable(self):
        d = C.derive_spec(self.row("Gear", "spur_gear(mod=2, teeth=16, thickness=10, backlash=0.1);",
                                   {"module": 2.0, "teeth": 16, "thickness": 10}))
        self.assertEqual(d["verdict"], C.NOT_DERIVABLE)
        self.assertIn("backlash", d["reason"])

    def test_params_that_contradict_the_code_are_not_derivable(self):
        d = C.derive_spec(self.row("Gear", "spur_gear(mod=2, teeth=16, thickness=10);",
                                   {"module": 2.0, "teeth": 16, "thickness": 10,
                                    "pitch_diameter": 40.0}))
        self.assertEqual(d["verdict"], C.NOT_DERIVABLE)
        self.assertIn("contradict", d["reason"])

    def test_a_screw_with_an_extra_argument_is_not_derivable(self):
        # thread_len and thread are schema v2; `bevel1` is a BOSL2 argument neither version carries
        d = C.derive_spec(self.row("Screw", 'screw(spec="M6", length=20, bevel1=false);',
                                   {"spec": "M6", "length": 20}))
        self.assertEqual(d["verdict"], C.NOT_DERIVABLE)
        self.assertIn("bevel1", d["reason"])

    def test_a_screw_with_thread_len_and_thread_derives(self):
        d = C.derive_spec(self.row("Screw",
                                   'screw(spec="M8", length=35, head="hex", thread_len=20);',
                                   {"spec": "M8", "length": 35, "head": "hex", "thread_len": 20}))
        self.assertEqual(d["verdict"], C.DERIVABLE)
        self.assertEqual(d["spec"]["thread_len"], 20.0)
        d2 = C.derive_spec(self.row("Screw", 'screw(spec="M5", length=12, head="pan", thread=true);',
                                    {"spec": "M5", "length": 12, "head": "pan"}))
        self.assertEqual(d2["verdict"], C.DERIVABLE)
        self.assertIs(d2["spec"]["thread"], True)

    def test_a_nut_with_a_named_thickness_derives(self):
        d = C.derive_spec(self.row("Nut", 'nut(spec="M6", shape="hex", thickness="thin");',
                                   {"spec": "M6", "shape": "hex"}))
        self.assertEqual(d["verdict"], C.DERIVABLE)
        self.assertEqual(d["spec"]["thickness"], "thin")

    def test_no_spec_is_invented_when_the_code_is_not_a_call(self):
        d = C.derive_spec(self.row("Nut", "// nothing here\n", {"spec": "M6"}))
        self.assertEqual(d["verdict"], C.NOT_DERIVABLE)


class TestGeometryComparison(unittest.TestCase):
    def geo(self, bbox, vol, verdict="VALID", closed=True):
        return {"geometry_verdict": verdict, "n_faces": 12, "bbox_extents": bbox, "volume_mm3": vol,
                "closed": closed, "open_edges": 0 if closed else 12, "watertight": closed}

    def gold(self, bbox, vol):
        return {"bbox": {"extents": bbox}, "volume": {"mm3": vol}}

    def test_identical_geometry_matches(self):
        out = C.compare(self.geo([10, 10, 10], 1000), self.gold([10, 10, 10], 1000))
        self.assertTrue(out["match"])

    def test_a_one_percent_bbox_shift_still_matches(self):
        out = C.compare(self.geo([10.1, 10, 10], 1000), self.gold([10, 10, 10], 1000))
        self.assertTrue(out["match"])

    def test_a_two_percent_volume_shift_does_not(self):
        out = C.compare(self.geo([10, 10, 10], 1021), self.gold([10, 10, 10], 1000))
        self.assertFalse(out["match"])
        self.assertEqual(out["kind"], "GEOMETRY_DIFF")

    def test_an_open_mesh_never_matches(self):
        out = C.compare(self.geo([10, 10, 10], 1000, closed=False), self.gold([10, 10, 10], 1000))
        self.assertFalse(out["match"])
        self.assertEqual(out["kind"], "NOT_CLOSED")

    def test_a_closed_but_not_watertight_mesh_can_match(self):
        # the corpus accepts such rows on closure (docs/EVALUATION.md §3); so does the ceiling
        out = C.compare(self.geo([10, 10, 10], 1000, "NOT_WATERTIGHT"), self.gold([10, 10, 10], 1000))
        self.assertTrue(out["match"])


class TestInstancing(unittest.TestCase):
    """A gold program that places the object N times is not comparable with one spec -> one solid."""

    def row(self, code):
        return {"id": "x:0", "family": "Screw", "code": code,
                "params": {"spec": "M6", "length": 30}, "groups": {"program_uid": "u"},
                "splits": {"split": "train"}, "language": "EN",
                "validation": {"geometry_warrant": "kernel",
                               "bbox": {"extents": [1, 1, 1]}, "volume": {"mm3": 1.0}}}

    def test_a_looped_gold_program_is_multi_instance(self):
        d = C.derive_spec(self.row('for(i=[0:2]) { translate([i*25,0,0]) '
                                   'screw(spec="M6", length=30, head="hex"); }'))
        self.assertEqual(d["verdict"], C.MULTI_INSTANCE)
        self.assertIn("repeats the object", d["reason"])

    def test_a_translated_gold_program_is_multi_instance(self):
        d = C.derive_spec(self.row('translate([0,0,5]) screw(spec="M6", length=30);'))
        self.assertEqual(d["verdict"], C.MULTI_INSTANCE)

    def test_a_plain_gold_program_is_not_multi_instance(self):
        d = C.derive_spec(self.row('screw(spec="M6", length=30, head="hex");'))
        self.assertEqual(d["verdict"], C.DERIVABLE)


class TestMeasurementIsNotEnvironment(unittest.TestCase):
    """A probe that died must never be recorded as 'no geometry', and a good mesh carries no verdict."""

    def test_a_probe_failure_is_its_own_outcome(self):
        out = C.compare({"geometry_verdict": "PROBE_FAILED", "probe_error": "killed"},
                        {"bbox": {"extents": [1, 1, 1]}, "volume": {"mm3": 1.0}})
        self.assertEqual(out["kind"], "PROBE_FAILED")
        self.assertFalse(out["match"])

    def test_a_mesh_without_a_verdict_is_measured_not_ignored(self):
        # measure_stl only sets `geometry_verdict` when the mesh is empty; absence means "fine"
        geo = {"n_faces": 12, "bbox_extents": [10, 10, 10], "volume_mm3": 1000.0,
               "closed": True, "open_edges": 0}
        out = C.compare(geo, {"bbox": {"extents": [10, 10, 10]}, "volume": {"mm3": 1000.0}})
        self.assertTrue(out["match"])

    def test_an_empty_mesh_is_no_geometry(self):
        geo = {"geometry_verdict": "EMPTY_OBJECT", "n_faces": 0}
        out = C.compare(geo, {"bbox": {"extents": [1, 1, 1]}, "volume": {"mm3": 1.0}})
        self.assertEqual(out["kind"], "NO_GEOMETRY")


class TestGeometryCache(unittest.TestCase):
    """The probe is expensive and is done after all renders; its result is cached next to the STL."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.stl = self.dir / "asm_x.stl"
        self.stl.write_text("solid x\nendsolid x\n", encoding="utf-8")
        self.calls = 0
        self._orig = C.geometry_probe
        C._GEOM_MEMO.clear()

        def fake(path, attempts=2):
            self.calls += 1
            return {"n_faces": 4, "closed": True, "open_edges": 0,
                    "bbox_extents": [1, 1, 1], "volume_mm3": 1.0}

        C.geometry_probe = fake

    def tearDown(self):
        C.geometry_probe = self._orig
        C._GEOM_MEMO.clear()
        self.tmp.cleanup()

    def test_the_probe_runs_once_and_is_cached_on_disk(self):
        a = C.geometry_for(self.stl)
        b = C.geometry_for(self.stl)
        self.assertEqual(a, b)
        self.assertEqual(self.calls, 1)
        self.assertTrue(self.stl.with_suffix(".geom.json").exists())
        # a fresh process (empty memo) reads the sidecar rather than probing again
        C._GEOM_MEMO.clear()
        self.assertEqual(C.geometry_for(self.stl), a)
        self.assertEqual(self.calls, 1)

    def test_a_failure_is_never_cached(self):
        C.geometry_probe = lambda path, attempts=2: {"geometry_verdict": "PROBE_FAILED"}
        C.geometry_for(self.stl)
        self.assertFalse(self.stl.with_suffix(".geom.json").exists())


class TestSchemaV2Delta(unittest.TestCase):
    """A2.1: every field v2 adds is a documented argument of the pinned BOSL2 modules."""

    def test_the_gear_arguments_exist_in_the_pinned_bosl2_source(self):
        src = (A.BOSL2_DIR / "gears.scad").read_text(encoding="utf-8", errors="replace")
        head = src[src.index("function spur_gear("):]
        head = head[:head.index(") =")]
        for arg in ("helical", "herringbone", "pressure_angle", "slices"):
            self.assertIn(arg, head, f"{arg} is not a spur_gear parameter in the pinned source")

    def test_the_screw_arguments_exist_in_the_pinned_bosl2_source(self):
        src = (A.BOSL2_DIR / "screws.scad").read_text(encoding="utf-8", errors="replace")
        head = src[src.index("module screw("):]
        head = head[:head.index(")")]
        for arg in ("thread", "thread_len"):
            self.assertIn(arg, head, f"{arg} is not a screw parameter in the pinned source")

    def test_a_helical_gear_emits_all_four_arguments_in_a_fixed_order(self):
        spec = gear(module=2, teeth=18, thickness=8, shaft_diam=6, helical=30, herringbone=True,
                    pressure_angle=25, slices=9)
        call = A.emit(spec).splitlines()[-1].strip()
        self.assertEqual(call, "spur_gear(mod=2, teeth=18, thickness=8, shaft_diam=6, helical=30, "
                               "herringbone=true, pressure_angle=25, slices=9);")

    def test_a_herringbone_flag_of_false_is_not_emitted(self):
        # BOSL2's default is false, so the geometry is identical and the emitted text says less
        self.assertNotIn("herringbone", A.emit(gear(herringbone=False)))

    def test_a_helix_changes_the_twist_expectation_but_not_the_tip(self):
        e0 = A.expectations(gear(module=2, teeth=20, thickness=10))
        e1 = A.expectations(gear(module=2, teeth=20, thickness=10, helical=30))
        self.assertEqual(e0["tip_diameter"], e1["tip_diameter"])
        self.assertEqual(e0["twist_deg"], 0)
        # 360*10*tan(30deg)/(2*pi*20) = 16.5399 deg, quantised to the documented 0.001 -> 16.54
        self.assertAlmostEqual(e1["twist_deg"], 16.54, places=3)

    def test_a_screw_threads_by_length_and_by_class(self):
        self.assertIn("thread_len=20", A.emit(screw(spec="M8", length=35, thread_len=20)))
        self.assertIn("thread=true", A.emit(screw(thread=True)))
        self.assertIn("thread=false", A.emit(screw(thread=False)))
        self.assertIn("thread=1.25", A.emit(screw(thread=1.25)))
        self.assertIn('thread="fine"', A.emit(screw(thread="fine")))

    def test_a_thread_length_longer_than_the_screw_is_invalid(self):
        res = A.assemble(screw(spec="M5", length=12, thread_len=20))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "THREAD_LEN_EXCEEDS_SHAFT")

    def test_an_internal_thread_must_name_a_class(self):
        # a boolean/number `thread` is screw language, not nut language
        self.assertEqual(A.assemble(nut(thread=True))["problems"][0]["code"], "THREAD_CLASS_UNKNOWN")
        self.assertEqual(A.assemble(nut(thread=1.25))["problems"][0]["code"], "THREAD_CLASS_UNKNOWN")
        self.assertEqual(A.assemble(nut(thread="fine"))["verdict"], A.EMITTED)

    def test_a_pitch_in_mm_is_reported_as_the_pitch(self):
        self.assertEqual(A.expectations(screw(thread=1.25))["pitch"], 1.25)


class TestPolicyIsSeparateFromPhysics(unittest.TestCase):
    """A2.3: a non-standard nut and a nearly toothless gear are buildable. The refusal is policy."""

    def test_a_nonstandard_nut_is_refused_by_default(self):
        res = A.assemble(nut(spec="M6", nutwidth=16))
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "NUTWIDTH_CONTRADICTS_ISO4032")
        self.assertEqual(res["notes"], [])

    def test_the_same_nut_is_emitted_under_the_permissive_policy(self):
        res = A.assemble(nut(spec="M6", nutwidth=16), policy=A.POLICY_PERMISSIVE)
        self.assertEqual(res["verdict"], A.EMITTED)
        self.assertIn("nutwidth=16", res["code"])
        self.assertEqual([p["code"] for p in res["notes"]], ["NUTWIDTH_CONTRADICTS_ISO4032"])

    def test_a_thin_rim_gear_is_policy_not_physics(self):
        spec = gear(module=3.03, teeth=10, thickness=12, shaft_diam=19.9)
        self.assertEqual(A.assemble(spec)["verdict"], A.INVALID)
        res = A.assemble(spec, policy=A.POLICY_PERMISSIVE)
        self.assertEqual(res["verdict"], A.EMITTED)
        self.assertEqual([p["code"] for p in res["notes"]], ["SHAFT_LEAVES_NO_RIM"])

    def test_the_policy_never_relaxes_a_physical_contradiction(self):
        # a thread longer than the screw stays INVALID: no policy makes that buildable
        res = A.assemble(screw(spec="M5", length=12, thread_len=20), policy=A.POLICY_PERMISSIVE)
        self.assertEqual(res["verdict"], A.INVALID)
        self.assertEqual(res["problems"][0]["code"], "THREAD_LEN_EXCEEDS_SHAFT")


class TestToolchainFallbacks(unittest.TestCase):
    """A2.2: what to do where the local toolchain cannot render at all."""

    def test_the_same_program_is_recognised_across_formatting(self):
        gold = ('include <BOSL2/std.scad>\ninclude <BOSL2/screws.scad>\n'
                'screw( spec="M4", length=12, head="button", drive="torx" );')
        asm = A.emit(screw(spec="M4", length=12, head="button", drive="torx"))
        self.assertTrue(C.same_program(gold, asm))

    def test_a_different_argument_is_not_the_same_program(self):
        gold = 'screw(spec="M4", length=12, head="button", drive="torx");'
        asm = A.emit(screw(spec="M4", length=13, head="button", drive="torx"))
        self.assertFalse(C.same_program(gold, asm))

    def test_a_native_result_becomes_geometry(self):
        native = {"verdict": "COMPILED", "bbox_extents": [10, 10, 10], "volume_mm3": 1000.0,
                  "n_faces": 12, "open_edges": 0, "mesh": {"closed": True}, "n_bodies": 1}
        geo = C.native_geometry(native)
        out = C.compare(geo, {"bbox": {"extents": [10, 10, 10]}, "volume": {"mm3": 1000.0}})
        self.assertTrue(out["match"])

    def test_only_compiled_native_rows_with_geometry_are_usable(self):
        import json as _json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "n.jsonl"
            path.write_text("\n".join(_json.dumps(r) for r in [
                {"id": "asm_a", "verdict": "COMPILED", "bbox_extents": [1, 1, 1], "volume_mm3": 1.0},
                {"id": "asm_b", "verdict": "CRASHED", "bbox_extents": [1, 1, 1], "volume_mm3": 1.0},
                {"id": "asm_c", "verdict": "COMPILED", "bbox_extents": None, "volume_mm3": None},
            ]), encoding="utf-8")
            got = C.load_native_results(path)
        self.assertEqual(sorted(got), ["asm_a"])

    def test_the_conditional_ceiling_is_reported_apart_from_the_measured_one(self):
        rec = {"id": "x:1", "family": "Screw", "split": "train", "warrant": "kernel_native",
               "derivation": {"verdict": C.DERIVABLE, "reason": ""},
               "assembler": {"verdict": A.EMITTED, "problems": [], "code": "x"},
               "outcome": "RENDER_FAIL", "equivalence": {"same_program": True}}
        s = C.summarise([rec])["families"]["Screw"]
        self.assertEqual(s["unrendered_equivalent"], 1)
        self.assertEqual(s["ceiling"]["k"], 0)                     # measured: nothing matched
        self.assertEqual(s["ceiling_if_equivalent"]["k"], 1)       # identity: would match


if __name__ == "__main__":
    unittest.main()
