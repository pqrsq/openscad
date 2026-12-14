"""Regressions for the baseline runner: preflight, leakage, runtime lock, repair, aggregation.

No model and no OpenSCAD are needed.  The fake harness returns verdicts from a script, so the
*plumbing* can be tested on a machine that has neither -- which is exactly where the rules are
easiest to break silently.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "eval"))

import baseline as B  # noqa: E402


def row(rid: str, split: str, language: str = "EN", family: str = "Prim-Cube",
        prompt: str = "Create a cube of 10 units", code: str = "cube(10);",
        uid: str | None = None, twin: str | None = None, skeleton: str | None = None) -> dict:
    return {"id": rid, "language": language, "family": family, "prompt": prompt, "code": code,
            "params": {"size": [10, 10, 10]},
            "groups": {"program_uid": uid or f"uid_{rid}", "twin_group": twin,
                       "skeleton_id": skeleton or f"sk_{rid.replace(':', '_')}"},
            "splits": {"split": split, "group_id": f"g_{rid}"}}


class FakeHarness:
    """Scripted verdicts: `script` is consumed one call at a time."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def evaluate_one(self, row_id, code, backend="Manifold", family=None, params=None):
        self.calls.append({"id": row_id, "code": code, "family": family, "params": params})
        v = self.script.pop(0) if self.script else {"verdict": "PASS", "reason": "OK", "checks": []}
        return {"id": row_id, "renderer": "fake", "compile_ok": v["verdict"] != "REJECT",
                "geometry": "VALID", "volume_mm3": 1000.0, "bbox": [10, 10, 10],
                "stderr_tail": v.get("stderr_tail", ""), "checks": v.get("checks", []),
                "verdict": v["verdict"], "reason": v["reason"]}


class FakeClient:
    name = "fake"
    stub = False

    def __init__(self, answers):
        self.answers = list(answers)

    def info(self):
        return {"client": "fake", "tag": "fake", "digest": "abc", "quantization": "q4"}

    def chat(self, messages, options):
        text = self.answers.pop(0) if self.answers else "```scad\ncube(10);\n```"
        return {"text": text, "prompt_tokens": 10, "completion_tokens": 5, "wall_ms": 1}


# ---------------------------------------------------------------------------- preflight
class TestPreflight(unittest.TestCase):
    def test_the_published_corpus_matches_its_manifest(self):
        ev = B.verify_manifest()
        self.assertTrue(ev["ok"], ev["mismatched"] + ev["gates_json_mismatch"])
        for name in B.REQUIRED_IN_MANIFEST:
            self.assertIn(name, ev["files"])
            self.assertTrue(ev["files"][name], name)

    def test_the_test_split_hashes_are_the_ones_gates_json_recorded(self):
        ev = B.verify_manifest()
        gates = json.loads((REPO / "data/v2.0.1/gates.json").read_text(encoding="utf-8"))
        recorded = gates["gates"]["G7_test_frozen"]["test_set_hashes"]
        manifest = B.read_manifest()
        for name, digest in recorded.items():
            self.assertEqual(manifest[name], digest, name)
        self.assertEqual(ev["gates_json_mismatch"], [])

    def test_sources_that_were_never_committed_are_reported_not_hidden(self):
        # v2.0.1's manifest lists cache/ inputs that are not in the repository.  They must not
        # block the run (the test splits are verified), and they must not be invisible either.
        ev = B.verify_manifest()
        self.assertEqual(sorted(ev["unverifiable"]), ["cache/cgal_retest.jsonl", "cache/spec_probe.json"])

    def test_a_single_flipped_byte_is_caught(self):
        tmp = Path(tempfile.mkdtemp(prefix="preflight-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        src = REPO / "data/v2.0.1"
        for f in src.rglob("*"):
            if f.is_file():
                (tmp / f.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, tmp / f.relative_to(src))
        target = tmp / "split_test_ood.jsonl"
        data = bytearray(target.read_bytes())
        data[0] = ord("{") if data[0] != ord("{") else ord("[")
        target.write_bytes(bytes(data))
        ev = B.verify_manifest(tmp)
        self.assertFalse(ev["ok"])
        self.assertEqual([m["file"] for m in ev["mismatched"]], ["split_test_ood.jsonl"])

    def test_a_missing_split_file_is_not_a_pass(self):
        tmp = Path(tempfile.mkdtemp(prefix="preflight-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        src = REPO / "data/v2.0.1"
        for f in src.rglob("*"):
            if f.is_file():
                (tmp / f.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, tmp / f.relative_to(src))
        (tmp / "split_test_in_domain.jsonl").unlink()
        ev = B.verify_manifest(tmp)
        self.assertFalse(ev["ok"])
        self.assertIn("split_test_in_domain.jsonl", ev["missing"])

    def test_gates_json_must_agree_with_the_manifest(self):
        tmp = Path(tempfile.mkdtemp(prefix="preflight-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        src = REPO / "data/v2.0.1"
        for f in src.rglob("*"):
            if f.is_file():
                (tmp / f.relative_to(src)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, tmp / f.relative_to(src))
        g = json.loads((tmp / "gates.json").read_text(encoding="utf-8"))
        g["gates"]["G7_test_frozen"]["test_set_hashes"]["split_test_ood.jsonl"] = "0" * 64
        (tmp / "gates.json").write_text(json.dumps(g), encoding="utf-8")
        ev = B.verify_manifest(tmp)
        self.assertFalse(ev["ok"])
        self.assertEqual(ev["gates_json_mismatch"][0]["file"], "split_test_ood.jsonl")


# ---------------------------------------------------------------------------- leakage
class TestLeakage(unittest.TestCase):
    def setUp(self):
        self.test_rows = [row("test:0001", "test_in_domain", code="cube(11);", uid="uid_t1",
                              twin="tw1", skeleton="skA", prompt="Create a cube of 11 units"),
                          row("test:0002", "test_ood", code="sphere(4);", uid="uid_t2",
                              prompt="Make a sphere of radius 4")]
        self.train_rows = [row("train:0001", "train", code="cube(10);", uid="uid_a",
                               twin="tw2", skeleton="skB", prompt="Create a cube of 10 units")]

    def test_clean_case_passes_and_reports_what_it_checked(self):
        out = B.assert_no_leakage(self.train_rows, self.test_rows,
                                  ["a prompt about cubes"], ["cube(10);"])
        self.assertTrue(out["ok"])
        self.assertIn("skeleton+instantiation", out["checks"])

    def test_a_test_row_in_the_fewshot_pool_is_rejected(self):
        with self.assertRaises(B.LeakageError) as ctx:
            B.assert_no_leakage(self.test_rows, self.test_rows, [], [])
        self.assertIn("fewshot_from_train_only", str(ctx.exception))

    def test_a_shared_twin_group_is_rejected(self):
        sneaky = [dict(self.train_rows[0], groups=dict(self.train_rows[0]["groups"], twin_group="tw1"))]
        with self.assertRaises(B.LeakageError):
            B.assert_no_leakage(sneaky, self.test_rows, [], [])

    def test_a_shared_program_uid_is_rejected(self):
        sneaky = [dict(self.train_rows[0], groups=dict(self.train_rows[0]["groups"], program_uid="uid_t1"))]
        with self.assertRaises(B.LeakageError):
            B.assert_no_leakage(sneaky, self.test_rows, [], [])

    def test_the_same_skeleton_with_the_same_numbers_is_rejected(self):
        # same skeleton as the test row and the same instantiation: the model would be shown the
        # answer's exact prompt shape with its exact numbers -- that is the in-domain leak
        sneaky = [dict(self.train_rows[0],
                       groups=dict(self.train_rows[0]["groups"], skeleton_id="skA"),
                       prompt="Create a cube of 11 units")]
        with self.assertRaises(B.LeakageError):
            B.assert_no_leakage(sneaky, self.test_rows, [], [])

    def test_a_quoted_test_program_is_rejected(self):
        with self.assertRaises(B.LeakageError):
            B.assert_no_leakage(self.train_rows, self.test_rows, ["here: cube(11);"], ["cube(11);"])

    def test_a_verbatim_test_prompt_is_rejected(self):
        with self.assertRaises(B.LeakageError):
            B.assert_no_leakage(self.train_rows, self.test_rows,
                                ["Make a sphere of radius 4\n\nReply with code"], [])

    def test_the_case_s_own_prompt_is_not_a_leak(self):
        own = "Create a cube of 11 units"
        out = B.assert_no_leakage(self.train_rows, self.test_rows, [own], [],
                                  exclude_ids=("test:0001",))
        self.assertTrue(out["ok"])
        self.assertEqual(out["test_rows"], 1)      # the other test row is still guarded

    def test_another_test_rows_prompt_inside_the_text_is_a_leak(self):
        with self.assertRaises(B.LeakageError):
            B.assert_no_leakage(self.train_rows, self.test_rows,
                                ["Create a cube of 11 units. Make a sphere of radius 4 please"], [],
                                exclude_ids=("test:0001",))

    def test_numbers_signature_keeps_the_values(self):
        sig = B.numbers_signature
        self.assertEqual(sig("Create a cube of 11 units"), sig("create  a cube of 11.0 units"))
        self.assertNotEqual(sig("Create a cube of 11 units"), sig("Create a cube of 12 units"))
        self.assertEqual(sig("a 4 by 6 plate"), (4.0, 6.0))


# ---------------------------------------------------------------------------- runtime lock
class TestRuntimeLock(unittest.TestCase):
    def test_the_lock_is_temperature_zero_seeded_and_single_turn(self):
        self.assertEqual(B.RUNTIME_LOCK["temperature"], 0.0)
        self.assertEqual(B.RUNTIME_LOCK["seed"], 0)
        self.assertEqual(B.RUNTIME_LOCK["top_p"], 1.0)
        self.assertEqual(B.RUNTIME_LOCK["turns"], 1)
        self.assertEqual(B.RUNTIME_LOCK["system"], "")
        self.assertTrue(B.runtime_lock_selftest()["ok"])

    def test_a_drifted_lock_is_detected(self):
        old = B.RUNTIME_LOCK["temperature"]
        B.RUNTIME_LOCK["temperature"] = 1.5          # what the old Modelfile shipped
        try:
            st = B.runtime_lock_selftest()
            self.assertFalse(st["ok"])
            self.assertIn("temperature", " ".join(st["problems"]))
        finally:
            B.RUNTIME_LOCK["temperature"] = old

    def test_every_request_carries_the_lock_verbatim(self):
        proxy = B.RecordingProxy(FakeClient(["```scad\ncube(1);\n```"]))
        proxy.chat([{"role": "user", "content": "x"}], dict(B.RUNTIME_LOCK))
        self.assertEqual(proxy.requests[0]["lock_violations"], {})
        self.assertEqual(proxy.requests[0]["options"], B.RUNTIME_LOCK)
        self.assertEqual(proxy.sent_options(), [])

    def test_a_request_that_drops_the_lock_aborts_the_run(self):
        proxy = B.RecordingProxy(FakeClient(["x"]))
        with self.assertRaises(SystemExit):
            proxy.chat([{"role": "user", "content": "x"}], {"temperature": 1.0, "seed": 0})

    def test_the_lock_hash_is_stable_and_recorded(self):
        self.assertEqual(len(B.LOCK_SHA256), 16)
        self.assertIn("sha256_16", B.runtime_lock_selftest())


# ---------------------------------------------------------------------------- extraction / repair
class TestExtraction(unittest.TestCase):
    def test_fenced_block_wins(self):
        self.assertEqual(B.extract_code("blah\n```scad\ncube(2);\n```\nbye"), "cube(2);")

    def test_the_longest_block_wins(self):
        text = "```scad\ncube(1);\n```\n\n```scad\ncube(2);\nsphere(3);\n```"
        self.assertEqual(B.extract_code(text), "cube(2);\nsphere(3);")

    def test_prose_only_yields_no_code(self):
        self.assertEqual(B.extract_code("I cannot help with that."), "")

    def test_unfenced_code_is_accepted(self):
        self.assertEqual(B.extract_code("cube(7);"), "cube(7);")


class TestRepairLoop(unittest.TestCase):
    def _row(self):
        return row("test:0100", "test_in_domain")

    def test_b1_repairs_at_most_three_times_and_logs_every_attempt(self):
        client = FakeClient(["```scad\ncube(1);\n```"] * 5)
        harness = FakeHarness([{"verdict": "REJECT", "reason": "CHECK_FAILED", "checks": []}] * 5)
        rec = B.run_case(self._row(), "B1", client, harness, [], [], max_repairs=3)
        self.assertEqual(rec["repairs"], 3)
        self.assertEqual(len(rec["attempts"]), 4)          # 1 + 3 repairs
        self.assertEqual([a["n"] for a in rec["attempts"]], [0, 1, 2, 3])
        self.assertEqual(rec["verdict"], "REJECT")

    def test_b1_stops_as_soon_as_it_passes(self):
        client = FakeClient(["```scad\ncube(1);\n```", "```scad\ncube(10);\n```"])
        harness = FakeHarness([{"verdict": "REJECT", "reason": "CHECK_FAILED", "checks": []},
                               {"verdict": "PASS", "reason": "OK", "checks": []}])
        rec = B.run_case(self._row(), "B1", client, harness, [], [], max_repairs=3)
        self.assertEqual(len(rec["attempts"]), 2)
        self.assertTrue(rec["repaired_to_pass"])
        self.assertEqual(rec["verdict"], "PASS")

    def test_b0_never_repairs(self):
        client = FakeClient(["```scad\ncube(1);\n```"] * 3)
        harness = FakeHarness([{"verdict": "REJECT", "reason": "CHECK_FAILED", "checks": []}])
        rec = B.run_case(self._row(), "B0", client, harness, [], [], max_repairs=3)
        self.assertEqual(len(rec["attempts"]), 1)
        self.assertEqual(rec["repairs"], 0)

    def test_untestable_is_not_repaired(self):
        # a missing renderer is an environment fact; retrying spends tokens to learn nothing
        client = FakeClient(["```scad\ncube(1);\n```"] * 3)
        harness = FakeHarness([{"verdict": "UNTESTABLE", "reason": "UNTESTABLE_TOOLING", "checks": []}])
        rec = B.run_case(self._row(), "B1", client, harness, [], [], max_repairs=3)
        self.assertEqual(len(rec["attempts"]), 1)
        self.assertEqual(rec["verdict"], "UNTESTABLE")

    def test_empty_output_is_rejected_without_calling_the_harness(self):
        client = FakeClient(["I will not write code."])
        harness = FakeHarness([])
        rec = B.run_case(self._row(), "B1", client, harness, [], [], max_repairs=0)
        self.assertEqual(rec["reason"], "NO_CODE")
        self.assertEqual(harness.calls, [])


# ---------------------------------------------------------------------------- prompts
class TestPrompts(unittest.TestCase):
    def test_b0_carries_the_prompt_and_nothing_else(self):
        r = row("test:0200", "test_ood", prompt="Make a gear with 20 teeth")
        built = B.build_prompt_b0(r)
        self.assertEqual(len(built["messages"]), 1)
        self.assertIn("Make a gear with 20 teeth", built["messages"][0]["content"])
        self.assertNotIn(r["code"], built["messages"][0]["content"])

    def test_b1_quotes_examples_but_never_the_gold_code(self):
        r = row("test:0201", "test_in_domain", prompt="Create a cube of 11 units", code="cube(11);")
        ex = [row("train:0201", "train", prompt="Create a cube of 10 units", code="cube(10);")]
        built = B.build_prompt_b1(r, ex, [])
        text = built["messages"][0]["content"]
        self.assertIn("cube(10);", text)          # the example
        self.assertNotIn("cube(11);", text)       # the answer
        self.assertEqual(built["examples"], ["train:0201"])

    def test_examples_are_preferred_in_the_same_family_and_language(self):
        target = row("test:0202", "test_in_domain", family="Gear", language="FA")
        train = [row(f"train:{i}", "train", family="Gear", language="FA" if i < 3 else "EN")
                 for i in range(6)]
        picked = B.pick_examples(target, train, k=3)
        self.assertTrue(all(p["family"] == "Gear" for p in picked))
        self.assertTrue(all(p["language"] == "FA" for p in picked))

    def test_retrieval_is_deterministic_and_uses_the_pinned_sources(self):
        a = B.retrieve("gear module teeth", 3)
        b = B.retrieve("gear module teeth", 3)
        self.assertEqual(a, b)
        self.assertTrue(a)
        self.assertTrue(all(ref["file"].endswith(".scad") for ref in a))
        self.assertTrue(all(":" not in ref["file"] for ref in a))

    def test_the_pin_is_the_one_the_corpus_was_built_against(self):
        pin = B.bosl2_pin()
        self.assertEqual(pin["commit"], "8158a70535ac09fd6d84235a168610f941e10217")
        self.assertIn("2", pin["version_in_source"])       # BOSL_VERSION = [2,0,791]


# ---------------------------------------------------------------------------- aggregation
def case(split, lang, fam, verdict, baseline="B0", repairs=0, reason=None, stub=False):
    return {"baseline": baseline, "split": split, "language": lang, "family": fam,
            "verdict": verdict, "reason": reason or ("OK" if verdict == "PASS" else "CHECK_FAILED"),
            "repairs": repairs, "attempts": [{"n": i, "wall_ms": 10, "prompt_tokens": 5,
                                              "completion_tokens": 2} for i in range(repairs + 1)],
            "repaired_to_pass": repairs > 0 and verdict == "PASS", "stub": stub}


class TestAggregation(unittest.TestCase):
    def test_wilson_interval_bounds(self):
        self.assertEqual(B.wilson(0, 10)["lo"], 0.0)
        self.assertEqual(B.wilson(10, 10)["hi"], 1.0)
        mid = B.wilson(5, 10)
        self.assertTrue(mid["lo"] < 0.5 < mid["hi"])
        self.assertIsNone(B.wilson(0, 0))

    def test_splits_are_reported_separately_never_averaged(self):
        cases = [case("test_in_domain", "EN", "Gear", "PASS"),
                 case("test_in_domain", "FA", "Nut", "REJECT"),
                 case("test_ood", "EN", "Gear", "REJECT"),
                 case("test_ood", "FA", "Nut", "REJECT")]
        s = B.aggregate(cases)
        b = s["baselines"]["B0"]
        self.assertEqual(b["by_split"]["test_in_domain"]["raw_rate"], 0.5)
        self.assertEqual(b["by_split"]["test_ood"]["raw_rate"], 0.0)
        self.assertNotIn("overall_average", b)
        self.assertEqual(b["by_language"]["EN"]["raw_rate"], 0.5)
        self.assertEqual(b["by_family"]["Gear"]["raw_rate"], 0.5)

    def test_untestable_is_excluded_from_the_denominator_but_counted(self):
        cases = [case("test_ood", "EN", "Gear", "PASS"),
                 case("test_ood", "EN", "Gear", "UNTESTABLE"),
                 case("test_ood", "EN", "Gear", "UNTESTABLE")]
        b = B.aggregate(cases)["baselines"]["B0"]["by_split"]["test_ood"]
        self.assertEqual((b["passed"], b["judged"], b["untestable"]), (1, 1, 2))

    def test_stub_rows_never_yield_a_go_or_no_go(self):
        cases = [case("test_in_domain", "EN", "Gear", "PASS", stub=True),
                 case("test_ood", "EN", "Gear", "PASS", stub=True)]
        s = B.aggregate(cases)
        self.assertEqual(s["verdict"], "BLOCKED")
        self.assertIn("stub", s["reason"])

    def test_the_decision_rule_is_the_preregistered_one(self):
        good = {"baselines": {"B1": {"by_split": {
            "test_in_domain": {"judged": 10, "raw_rate": 0.9},
            "test_ood": {"judged": 10, "raw_rate": 0.6}}}}}
        self.assertEqual(B.decision(good)["verdict"], "PREFER_HYBRID")
        weak_ood = {"baselines": {"B1": {"by_split": {
            "test_in_domain": {"judged": 10, "raw_rate": 0.9},
            "test_ood": {"judged": 10, "raw_rate": 0.3}}}}}
        self.assertEqual(B.decision(weak_ood)["verdict"], "LORA_JUSTIFIED")

    def test_no_judged_cases_is_blocked_not_a_pass(self):
        blocked = B.aggregate([case("test_ood", "EN", "Gear", "UNTESTABLE")])
        self.assertEqual(B.decision(blocked)["verdict"], "BLOCKED")

    def test_repair_cost_is_summed_per_baseline(self):
        cases = [case("test_ood", "EN", "Gear", "PASS", baseline="B1", repairs=2),
                 case("test_ood", "EN", "Gear", "REJECT", baseline="B1", repairs=3)]
        r = B.aggregate(cases)["baselines"]["B1"]["repair"]
        self.assertEqual(r["cases_needing_repair"], 2)
        self.assertEqual(r["mean_attempts"], 3.5)
        self.assertEqual(r["tokens_prompt"], (2 + 1) * 5 + (3 + 1) * 5)   # attempts = repairs + 1


# ---------------------------------------------------------------------------- smoke selection
class TestSmokeSelection(unittest.TestCase):
    def test_ten_cases_five_per_split_and_both_languages(self):
        cases = B.smoke_cases()
        self.assertEqual(len(cases), 10)
        self.assertEqual(sum(1 for c in cases if c["splits"]["split"] == "test_in_domain"), 5)
        self.assertEqual(sum(1 for c in cases if c["splits"]["split"] == "test_ood"), 5)
        self.assertEqual({c["language"] for c in cases}, {"FA", "EN"})
        self.assertEqual(len({c["id"] for c in cases}), 10)

    def test_selection_is_deterministic(self):
        self.assertEqual([c["id"] for c in B.smoke_cases()], [c["id"] for c in B.smoke_cases()])

    def test_selected_rows_exist_in_the_frozen_split_files(self):
        known = {r["id"] for s in B.SPLIT_FILES for r in B.load_split(s)}
        self.assertTrue({c["id"] for c in B.smoke_cases()} <= known)


if __name__ == "__main__":
    unittest.main()
