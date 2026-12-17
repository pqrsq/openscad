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


class TestScope(unittest.TestCase):
    """The owner's A4 scope, checked against the frozen splits before it is run."""

    @classmethod
    def setUpClass(cls):
        cls.cases, cls.ledger = E.select_scope(scope=E.A4_SCOPE)

    def test_a4_scope_is_150_cases(self):
        self.assertEqual(len(self.cases), 150)

    def test_split_and_language_quotas_are_achieved(self):
        self.assertEqual(self.ledger["achieved"]["split=test_in_domain|language=EN"], 50)
        self.assertEqual(self.ledger["achieved"]["split=test_in_domain|language=FA"], 50)
        self.assertEqual(self.ledger["achieved"]["split=test_ood|language=EN"], 25)
        self.assertEqual(self.ledger["achieved"]["split=test_ood|language=FA"], 25)
        self.assertEqual(self.ledger["shortfall"], {})

    def test_every_case_is_a_distinct_row_from_the_three_assembled_families(self):
        ids = [r["id"] for r in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({r["family"] for r in self.cases}, set(E.FAMILIES))
        self.assertFalse({r["splits"]["split"] for r in self.cases} & {"train", "val"})

    def test_selection_is_deterministic(self):
        again, _ = E.select_scope(scope=E.A4_SCOPE)
        self.assertEqual([r["id"] for r in again], [r["id"] for r in self.cases])

    def test_achieved_n_is_reported_per_family_not_just_intended(self):
        per_family = {k: v for k, v in self.ledger["achieved"].items() if "|family=" in k}
        self.assertTrue(per_family)
        self.assertEqual(sum(per_family.values()), 150)


class TestPolicyIsRecorded(unittest.TestCase):
    def test_arms_carry_the_owner_decided_policy(self):
        self.assertEqual(E.POLICY_FOR_ARM[E.ARM_ORACLE], "strict")
        self.assertEqual(E.POLICY_FOR_ARM[E.ARM_MODEL], "permissive")

    def test_a_permissive_spec_is_emitted_and_still_warns(self):
        spec = {"spec_version": "assembler/2", "family": "nut", "spec": "M6", "nutwidth": 16}
        strict = E.A.assemble(spec, policy=E.A.POLICY_STRICT)
        loose = E.A.assemble(spec, policy=E.A.POLICY_PERMISSIVE)
        self.assertEqual(strict["verdict"], "INVALID")
        self.assertEqual(loose["verdict"], "EMITTED")
        self.assertTrue(loose["standards_conflicts"])
        self.assertTrue(loose["notes"])


def _rec(arm, oracle=True, exact=True, matched=True, outcome=None, **kw):
    fields = {"module": {"extracted": 2, "gold": 2, "match": True},
              "thickness": {"extracted": kw.pop("thickness", 10), "gold": 10, "match": exact}}
    rec = {"id": kw.pop("id", "x:1"), "arm": arm, "family": "Gear", "split": "test_ood",
           "language": "EN", "track": "kernel", "policy": E.POLICY_FOR_ARM[arm],
           "oracle": oracle, "stub": True, "gold_expressible": "DERIVABLE",
           "assembler_verdict": "EMITTED", "render": {"rendered": True},
           "geometry": {"match": matched, "kind": "MATCH" if matched else "GEOMETRY_DIFF"},
           "assembler_problems": [], "examples": {"rejected_n": 0}, "leakage": {"ok": True},
           "extraction": {"exact": exact, "n_match": 2 if exact else 1, "n_fields": 2,
                          "fields": fields, "missing": [], "extra": []},
           "tokens": {"prompt": None, "completion": None},
           "outcome": outcome or ("MATCH" if matched else "GEOMETRY_DIFF"),
           "wrong_fields": [] if exact else ["thickness"],
           "timings_ms": {"decide_total": 1, "prompt_eval": None, "eval": None,
                          "render": 10, "guard_ms": 1}}
    rec.update(kw)
    return rec


class TestSummaryRefusesAnInventedAccuracy(unittest.TestCase):
    def _meta(self):
        return {"client": {"client": "oracle", "stub": True, "oracle": True}, "lock": {"ok": True},
                "preflight": {"data_dir": "data/v2.0.2"}, "ledger": {}, "seed": 0}

    def test_no_model_arm_means_no_accuracy(self):
        s = E.summarise([_rec(E.ARM_ORACLE)], self._meta())
        self.assertFalse(s["model_answered"])
        b = s["arms_detail"][E.ARM_ORACLE]
        self.assertIsNone(b["decomposition"]["accuracy_on_covered"])
        self.assertIsNone(b["decomposition"]["end_to_end"])
        self.assertIsNone(b["extraction"]["field_accuracy"])
        self.assertIsNone(b["extraction"]["field_errors"])

    def test_chain_is_measured_even_without_a_model(self):
        s = E.summarise([_rec(E.ARM_ORACLE)], self._meta())
        self.assertEqual(s["arms_detail"][E.ARM_ORACLE]["decomposition"]
                         ["chain_given_correct_spec"]["p"], 1.0)

    def test_model_arm_reports_accuracy_and_the_wrong_field(self):
        rows = [_rec(E.ARM_MODEL, exact=False, matched=False, thickness=12)]
        s = E.summarise(rows, self._meta())
        b = s["arms_detail"][E.ARM_MODEL]
        self.assertTrue(s["model_answered"])
        self.assertEqual(b["extraction"]["field_errors"]["thickness"]["n_wrong"], 1)
        self.assertEqual(b["taxonomy"]["worst"][0]["wrong_fields"], ["thickness"])
        self.assertEqual(b["taxonomy"]["worst"][0]["first_wrong"]["thickness"],
                         {"extracted": 12, "gold": 10})

    def test_paired_block_measures_ceiling_and_achieved_on_the_same_cases(self):
        rows = [_rec(E.ARM_ORACLE), _rec(E.ARM_MODEL, exact=False, matched=False)]
        s = E.summarise(rows, self._meta())
        self.assertEqual(s["paired"]["ceiling_on_subset"]["k"], 1)
        self.assertEqual(s["paired"]["achieved"]["k"], 0)
        self.assertEqual(len(s["paired"]["extraction_error"]
                             ["rows_oracle_matches_model_does_not"]), 1)

    def test_small_cells_are_flagged_descriptive_only(self):
        s = E.summarise([_rec(E.ARM_ORACLE)], self._meta())
        cell = s["strata"][E.ARM_ORACLE]["split=test_ood"]
        self.assertTrue(cell["descriptive_only"])
        self.assertEqual(cell["geometry_match"]["n"], 1)
        self.assertIn("wilson95", cell["geometry_match"])


if __name__ == "__main__":
    unittest.main()
