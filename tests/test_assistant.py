"""Unit tests. They use fake data, so they need no keys, internet or Azure credit."""
import json
import os
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

# Dummy settings, so the files can be imported without a .env file.
os.environ.setdefault("AZURE_ENDPOINT", "https://example.invalid/openai/v1/")
os.environ.setdefault("AZURE_KEY", "test")
os.environ.setdefault("SEARCH_ENDPOINT", "https://example.invalid")
os.environ.setdefault("SEARCH_KEY", "test")

from azure.core.exceptions import ResourceNotFoundError
from fastapi.testclient import TestClient

import answer
import api
import evaluate
import measure
import notes
import search
from answer import REFUSAL, check, is_covered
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


class FakeReply:
    def __init__(self, reply):
        self.output_text = json.dumps(reply)
        self.usage = SimpleNamespace(input_tokens=10, output_tokens=5)


class TopicAndSupport(unittest.TestCase):
    def ask(self, *replies):
        """Run one question with made-up model replies: first the answer, then the check."""
        found = [{"rule": "DISP 1.6.2R", "content": "Eight weeks."}]
        with patch.object(answer, "search", return_value=found), patch.object(answer, "ai") as ai, \
                patch.dict(os.environ, {"CHAT_MODEL": "test"}):
            ai.responses.create.side_effect = [FakeReply(reply) for reply in replies]
            return answer.run("?")

    def test_only_payment_reporting_is_refused_for_payment_firms(self):
        self.assertFalse(is_covered("payment_or_emoney", "report_to_fca"))
        self.assertTrue(is_covered("payment_or_emoney", "other_complaint_rules"))
        self.assertTrue(is_covered("other", "report_to_fca"))

    def test_topics_not_held_are_refused(self):
        for business, subject in (("mifid", "other_complaint_rules"), ("lloyds", "other_complaint_rules"),
                                  ("other", "unrelated")):
            self.assertFalse(is_covered(business, subject))

    def test_supported_answer_is_kept_and_tokens_are_added_up(self):
        reply = {"business": "other", "subject": "other_complaint_rules", "answer": "Eight weeks [DISP 1.6.2R]."}
        result = self.ask(reply, {"unsupported": []})
        self.assertEqual(result["text"], reply["answer"])
        self.assertEqual(result["tokens"], {"input": 20, "output": 10})

    def test_unsupported_answer_is_replaced(self):
        reply = {"business": "other", "subject": "other_complaint_rules", "answer": "Ten weeks [DISP 1.6.2R]."}
        self.assertEqual(self.ask(reply, {"unsupported": ["Ten weeks"]})["text"], REFUSAL)


class Measures(unittest.TestCase):
    def test_reciprocal_rank(self):
        self.assertEqual(measure.reciprocal_rank(["a", "b"], ["b"]), 0.5)
        self.assertEqual(measure.reciprocal_rank(["a"], ["b"]), 0)

    def test_percentile(self):
        self.assertEqual(measure.percentile(range(1, 101), 95), 95)
        self.assertEqual(measure.percentile([3], 95), 3)


class Notes(unittest.TestCase):
    def test_no_test_note_was_trained_on(self):
        trained = {note for _, note in notes.read_notes("train")}
        for name in notes.TEST_SETS:
            self.assertFalse(trained & {note for _, note in notes.read_notes(name)})

    def test_every_label_is_known(self):
        for name in ("train", *notes.TEST_SETS):
            self.assertEqual({label for label, _ in notes.read_notes(name)}, set(notes.LABELS))

    def test_complaint_or_query_disagreement_goes_to_a_person(self):
        self.assertEqual(notes.combine("query", "payment"), "unclear")
        self.assertEqual(notes.combine("other", "query"), "unclear")
        self.assertEqual(notes.combine("payment", "other"), "payment")
        self.assertEqual(notes.combine("unclear", "query"), "unclear")
        self.assertEqual(notes.combine("query", "query"), "query")

    def test_deadlines(self):
        friday = date(2027, 1, 8)
        self.assertEqual(notes.deadline("payment", friday), (date(2027, 1, 29), "DISP 1.6.2AR"))
        self.assertEqual(notes.deadline("other", friday), (date(2027, 3, 5), "DISP 1.6.2R"))
        self.assertIsNone(notes.deadline("query", friday))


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
