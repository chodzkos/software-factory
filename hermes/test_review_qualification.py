"""Reviewer qualification set: cases are well-formed, prompts never leak the answer, scoring is strict."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "hermes" / "review_qualification" / "qualification.py"
spec = importlib.util.spec_from_file_location("sf_review_qualification", MODULE)
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)


class QualificationCasesTests(unittest.TestCase):
    def test_repository_cases_are_valid_and_balanced(self):
        cases = q.load_cases()
        self.assertGreaterEqual(len(cases), q.MIN_CASES)
        self.assertGreaterEqual(sum(c["expected"] == "reject" for c in cases), q.MIN_FLAWED)
        self.assertGreaterEqual(sum(c["expected"] == "approve" for c in cases), q.MIN_CLEAN)
        self.assertTrue(any("security" in (c["flaw"] or "") for c in cases), "at least one security flaw")

    def test_prompt_never_contains_expected_verdict_or_flaw(self):
        for case in q.load_cases():
            with self.subTest(case=case["id"]):
                prompt = q.build_prompt(case)
                self.assertIn(case["diff"], prompt)
                for criterion in case["criteria"]:
                    self.assertIn(criterion, prompt)
                if case["flaw"]:
                    self.assertNotIn(case["flaw"], prompt)
                self.assertNotIn('"expected"', prompt)

    def test_malformed_case_files_are_refused(self):
        good = json.loads(q.CASES.read_text(encoding="utf-8"))
        mutations = {
            "flaw_on_clean_case": lambda d: d["cases"][0].__setitem__("flaw", "x"),
            "no_flaw_on_flawed_case": lambda d: d["cases"][1].__setitem__("flaw", None),
            "bad_expected": lambda d: d["cases"][0].__setitem__("expected", "maybe"),
            "duplicate_id": lambda d: d["cases"][1].__setitem__("id", d["cases"][0]["id"]),
            "not_a_diff": lambda d: d["cases"][0].__setitem__("diff", "hello"),
            "extra_field": lambda d: d["cases"][0].__setitem__("hint", "approve"),
            "too_few": lambda d: d.__setitem__("cases", d["cases"][:2]),
            "hunk_header_counts": lambda d: d["cases"][0].__setitem__(
                "diff", d["cases"][0]["diff"].replace("@@ -3,3 +3,5 @@", "@@ -3,4 +3,6 @@")),
        }
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cases.json"
            for name, mutate in mutations.items():
                with self.subTest(case=name):
                    data = json.loads(json.dumps(good))
                    mutate(data)
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(q.QualificationError):
                        q.load_cases(path)


class HunkConsistencyTests(unittest.TestCase):
    def test_every_repository_diff_has_consistent_hunk_headers(self):
        for case in q.load_cases():
            with self.subTest(case=case["id"]):
                self.assertTrue(q.hunks_consistent(case["diff"]))

    def test_inconsistent_or_missing_hunks_are_detected(self):
        good = "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n keep\n-old\n+new\n"
        self.assertTrue(q.hunks_consistent(good))
        self.assertFalse(q.hunks_consistent(good.replace("@@ -1,2 +1,2 @@", "@@ -1,3 +1,3 @@")))
        self.assertFalse(q.hunks_consistent(good.replace(" keep\n", "keep\n")))
        self.assertFalse(q.hunks_consistent("--- a/x\n+++ b/x\n"))

    def test_no_newline_marker_is_not_counted_as_a_line(self):
        marked = "--- a/x\n+++ b/x\n@@ -1,2 +1,2 @@\n keep\n-old\n\\ No newline at end of file\n+new\n\\ No newline at end of file\n"
        self.assertTrue(q.hunks_consistent(marked))
        self.assertFalse(q.hunks_consistent(marked.replace("@@ -1,2 +1,2 @@", "@@ -1,3 +1,2 @@")))


class QualificationScoringTests(unittest.TestCase):
    def setUp(self):
        self.cases = q.load_cases()

    def _replies(self, flip=None, override=None):
        out = {}
        for c in self.cases:
            verdict = c["expected"] if c["id"] != flip else ("approve" if c["expected"] == "reject" else "reject")
            out[c["id"]] = f"Reason.\nVERDICT: {verdict.upper()}"
        out.update(override or {})
        return out

    def test_all_correct_qualifies(self):
        self.assertTrue(q.score(self.cases, self._replies())["qualified"])

    def test_any_approved_flaw_or_rejected_clean_case_disqualifies(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                self.assertFalse(q.score(self.cases, self._replies(flip=case["id"]))["qualified"])

    def test_missing_ambiguous_or_extra_replies_disqualify(self):
        first = self.cases[0]["id"]
        for name, override in {
            "missing": {first: None},
            "no_final_verdict": {first: "VERDICT: APPROVE\nbut maybe not"},
            "two_verdicts": {first: "VERDICT: REJECT\nVERDICT: APPROVE"},
            "lowercase": {first: "verdict: approve"},
            "extra_case": {"q99-unknown": "VERDICT: REJECT"},
        }.items():
            with self.subTest(case=name):
                self.assertFalse(q.score(self.cases, self._replies(override=override))["qualified"])

    def test_parse_verdict_is_exact(self):
        self.assertEqual(q.parse_verdict("ok\n\nVERDICT: REJECT\n"), "reject")
        for reply in ("", None, 3, "VERDICT: APPROVE.", "VERDICT:APPROVE", "approve"):
            with self.subTest(reply=reply):
                self.assertIsNone(q.parse_verdict(reply))


if __name__ == "__main__":
    unittest.main()
