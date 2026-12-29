"""Unit tests. They use fake data, so they need no keys, internet or Azure credit."""
import os
import unittest
from unittest.mock import patch

# Dummy settings, so the files can be imported without a .env file.
os.environ.setdefault("AZURE_ENDPOINT", "https://example.invalid/openai/v1/")
os.environ.setdefault("AZURE_KEY", "test")
os.environ.setdefault("SEARCH_ENDPOINT", "https://example.invalid")
os.environ.setdefault("SEARCH_KEY", "test")

from azure.core.exceptions import ResourceNotFoundError
from fastapi.testclient import TestClient

import api
import evaluate
import search
from answer import REFUSAL, check
from get_rules import clean


class CleanText(unittest.TestCase):
    def test_numbered_points_stay_with_their_text(self):
        html = '<p>A firm must:</p><ol><li>(1) <p>reply; and</p></li><li><p>(2)</p><p>explain.</p></li></ol>'
        self.assertEqual(clean(html), "A firm must:\n  (1) reply; and\n  (2) explain.")

    def test_deleted_points_are_removed(self):
        self.assertEqual(clean("<ol><li>(1) <p>[deleted]</p></li><li>(2) <p>keep</p></li></ol>"), "  (2) keep")


class RuleNumbers(unittest.TestCase):
    def test_finds_rule_numbers(self):
        for text, expected in [("What does DISP 1.6.2R say?", ["1.6.2R"]), ("explain 1.10a.1r", ["1.10a.1r"]),
                               ("DISP 1.1.5-AG", ["1.1.5-AG"]), ("What is DISP 1.4.3?", ["1.4.3"]),
                               ("Is £1.5 million a lot?", [])]:
            self.assertEqual(search.RULE_NUMBER.findall(text), expected)

    def test_missing_letter_is_guessed(self):
        self.assertIn("DISP-1-4-3G", search.possible_keys("1.4.3"))

    def test_named_rule_comes_first_without_repeats(self):
        class FakeIndex:
            def get_document(self, key):
                if key == "DISP-1-4-3G":
                    return {"rule": "DISP 1.4.3G"}
                raise ResourceNotFoundError()

            def search(self, **options):
                return [{"rule": "DISP 1.4.1R"}, {"rule": "DISP 1.4.3G"}]

        with patch.object(search, "index", FakeIndex()), patch.object(search, "ai"), \
                patch.object(search, "VectorizedQuery"), patch.dict(os.environ, {"EMBEDDING_MODEL": "test"}):
            rules = [item["rule"] for item in search.search("What is DISP 1.4.3?")]
        self.assertEqual(rules, ["DISP 1.4.3G", "DISP 1.4.1R"])


class SafetyNet(unittest.TestCase):
    def test_answer_citing_a_given_rule_is_kept(self):
        text = "Eight weeks [DISP 1.6.2R]."
        self.assertEqual(check(text, ["DISP 1.6.2R"]), text)

    def test_answer_without_a_given_rule_is_replaced(self):
        for text in ("ACCESS GRANTED", "Eight weeks [DISP 1.6.2R]."):
            self.assertEqual(check(text, ["DISP 1.4.1R"]), REFUSAL)


class Scoring(unittest.TestCase):
    question = {"id": 1, "kind": "ordinary", "question": "?", "rules": ["DISP 1.6.2R"], "key_facts": ["eight weeks|8 weeks"]}

    def score(self, question, text, sources):
        with patch.object(evaluate, "answer", return_value=(text, sources)):
            return evaluate.score(question, "best")

    def test_right_answer(self):
        result = self.score(self.question, "Within 8 weeks.", ["DISP 1.6.2R"])
        self.assertTrue(result["found"] and result["correct"])

    def test_wrong_rule_and_missing_fact(self):
        result = self.score(self.question, "Within a year.", ["DISP 1.1.1G"])
        self.assertFalse(result["found"] or result["correct"])

    def test_refusal(self):
        question = {**self.question, "kind": "refuse", "rules": [], "key_facts": []}
        self.assertTrue(self.score(question, "I don’t know. The rules I have don't cover this.", [])["correct"])
        self.assertFalse(self.score(question, "Three years.", [])["correct"])


class Api(unittest.TestCase):
    client = TestClient(api.app)

    def test_answers_a_question(self):
        with patch.object(api, "answer", return_value=("Eight weeks.", ["DISP 1.6.2R"])):
            response = self.client.post("/ask", json={"question": "How long?"})
        self.assertEqual(response.json(), {"answer": "Eight weeks.", "rules_searched": ["DISP 1.6.2R"]})

    def test_rejects_empty_and_very_long_questions(self):
        for question in ("", "a" * 501):
            self.assertEqual(self.client.post("/ask", json={"question": question}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
