"""Tests for the B3 extraction harness (`prototypes/assembler/extraction.py`).

The assertions that matter, in the order they can go wrong:

* the prompt carries the schema and train-only examples, and **no gold code** -- a parser that
  quietly pasted the answer would make every later accuracy number meaningless;
* the leakage guard fires when an example is planted from a test row (a guard that never fires is
  not a guard);
* scoring is field-level, so a spec that is right about `teeth` and wrong about `thickness` is not
  rounded up to a match;
* `summarise` refuses to invent an accuracy when no model answered -- in the oracle arm `spec_exact`
  is 1.0 *by construction*, and that must never be reported as extraction quality.

No rendering happens here: the geometry path is measured by `extraction.py smoke --client oracle`.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

import extraction as E      # noqa: E402  (importing it puts scripts/eval on the path)

BL = E.BL


def _test_rows():
    return E.load_split("test_in_domain") + E.load_split("test_ood")


def _train_rows():
    return E.load_split("train")


class TestParseSpec(unittest.TestCase):
    def test_plain_object(self):
        spec, why = E.parse_spec('{"spec_version": "assembler/2", "family": "nut", "spec": "M6"}')
        self.assertEqual(why, "")
        self.assertEqual(spec["family"], "nut")

    def test_fenced_and_wrapped(self):
        spec, why = E.parse_spec('Sure!\n```json\n{"family": "gear", "n": {"a": 1}}\n```\nDone.')
        self.assertEqual(why, "")
        self.assertEqual(spec["n"], {"a": 1})

    def test_prose_without_json(self):
        spec, why = E.parse_spec("I cannot express that part.")
        self.assertIsNone(spec)
        self.assertEqual(why, "NO_JSON")

    def test_truncated_json_is_not_repaired(self):
        spec, why = E.parse_spec('{"family": "gear", "module": 2')
        self.assertIsNone(spec)
        self.assertIn(why, ("UNBALANCED_JSON",))

    def test_json_array_is_refused(self):
        spec, why = E.parse_spec("[1, 2, 3]")
        self.assertIsNone(spec)
        self.assertEqual(why, "NO_JSON")


class TestPrompt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.test_rows = _test_rows()
        cls.train = _train_rows()
        cls.row = next(r for r in cls.test_rows if r["family"] == "Gear")
        cls.examples, cls.info = E.pick_examples(cls.row, cls.train, cls.test_rows, k=3)

    def test_examples_come_from_train_only(self):
        self.assertEqual(len(self.examples), 3)
        for ex in self.examples:
            self.assertEqual(ex["splits"]["split"], "train")
            self.assertNotEqual(ex["id"], self.row["id"])

    def test_prompt_has_schema_and_examples_and_task(self):
        text = E.build_prompt(self.row, self.examples)["messages"][0]["content"]
        self.assertIn('"$id": "https://openscad-bilingual/spec/assembler/2"', text)
        self.assertIn("--- examples (from the training split) ---", text)
        self.assertIn(E.TASK_MARK, text)
        self.assertTrue(text.rstrip().endswith(E.ANSWER_RULE))

    def test_prompt_carries_no_gold_code(self):
        """The answer must not be in the question: no gold program, no OpenSCAD call."""
        text = E.build_prompt(self.row, self.examples)["messages"][0]["content"]
        self.assertNotIn(self.row["code"].strip(), text)
        self.assertNotIn("spur_gear(", text)
        self.assertNotIn("include <BOSL2", text)

    def test_single_user_turn_and_empty_system(self):
        msgs = E.build_prompt(self.row, self.examples)["messages"]
        self.assertEqual([m["role"] for m in msgs], ["user"])


class TestLeakageGuardFires(unittest.TestCase):
    def test_planted_test_row_as_example_is_caught(self):
        rows = _test_rows()
        victim = rows[0]
        other = next(r for r in rows if r["id"] != victim["id"] and r["language"] == victim["language"])
        with self.assertRaises(BL.LeakageError):
            BL.assert_no_leakage([victim], rows, [victim["prompt"]], [victim["code"]])

    def test_pick_examples_never_returns_a_test_row(self):
        rows = _test_rows()
        train = _train_rows()
        test_ids = {r["id"] for r in rows}
        for row in rows[:12]:
            picked, _ = E.pick_examples(row, train, rows, k=2)
            self.assertFalse({p["id"] for p in picked} & test_ids)


class TestScoring(unittest.TestCase):
    gold = {"spec_version": "assembler/2", "family": "gear", "module": 2, "teeth": 16,
            "thickness": 10}

    def test_exact(self):
        s = E.score_spec(dict(self.gold), self.gold)
        self.assertTrue(s["exact"])
        self.assertEqual(s["field_accuracy"], 1.0)
        self.assertEqual((s["missing"], s["extra"]), ([], []))

    def test_one_wrong_field_is_not_a_match(self):
        got = dict(self.gold, thickness=12)
        s = E.score_spec(got, self.gold)
        self.assertFalse(s["exact"])
        self.assertLess(s["field_accuracy"], 1.0)
        self.assertFalse(s["fields"]["thickness"]["match"])
        self.assertTrue(s["fields"]["teeth"]["match"])

    def test_missing_and_extra_are_reported(self):
        s = E.score_spec({"spec_version": "assembler/2", "family": "gear", "module": 2,
                          "teeth": 16, "helical": 20}, self.gold)
        self.assertIn("thickness", s["missing"])
        self.assertIn("helical", s["extra"])
        self.assertFalse(s["exact"])

    def test_comment_is_never_scored(self):
        s = E.score_spec(dict(self.gold, comment="as asked"), self.gold)
        self.assertTrue(s["exact"])

    def test_numeric_string_equals_number(self):
        s = E.score_spec(dict(self.gold, thickness="10"), self.gold)
        self.assertTrue(s["exact"])


class TestSummaryRefusesAnInventedAccuracy(unittest.TestCase):
    def _row(self, oracle: bool, exact: bool, matched: bool):
        return {"id": "x:1", "family": "Gear", "split": "test_ood", "language": "EN",
                "track": "kernel", "oracle": oracle, "stub": True,
                "gold_expressible": "DERIVABLE", "assembler_verdict": "EMITTED",
                "render": {"rendered": True}, "geometry": {"match": matched},
                "extraction": {"exact": exact, "n_match": 3, "n_fields": 3},
                "timings_ms": {"total": 1, "prompt_eval": None, "eval": None}}

    def _meta(self):
        return {"client": {"client": "oracle", "stub": True, "oracle": True}, "lock": {"ok": True},
                "preflight": {"data_dir": "data/v2.0.2"}}

    def test_no_model_means_no_accuracy(self):
        s = E.summarise([self._row(True, True, True)], self._meta())
        self.assertFalse(s["model_answered"])
        self.assertIsNone(s["decomposition"]["accuracy"])
        self.assertIsNone(s["decomposition"]["end_to_end"])
        self.assertIsNone(s["extraction"]["field_accuracy"])
        self.assertEqual(s["extraction"]["accuracy_by_construction"], 1.0)
        self.assertIn("NOT A MODEL MEASUREMENT", s["extraction"]["note"])

    def test_chain_is_measured_even_without_a_model(self):
        s = E.summarise([self._row(True, True, True)], self._meta())
        self.assertEqual(s["decomposition"]["chain_given_correct_spec"]["p"], 1.0)

    def test_all_rates_carry_n_and_an_interval(self):
        s = E.summarise([self._row(True, True, False)], self._meta())
        for cell in s["strata"].values():
            for name in ("expressible", "spec_exact", "emitted", "rendered", "geometry_match"):
                self.assertEqual(cell[name]["n"], cell["n"], name)
                self.assertIn("wilson95", cell[name])


if __name__ == "__main__":
    unittest.main()
