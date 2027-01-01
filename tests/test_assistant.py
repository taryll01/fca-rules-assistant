"""Unit tests. They use fake data, so they need no keys, internet or Azure credit."""
import asyncio
import io
import json
import os
import unittest
import wave
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

# Dummy settings, so the files can be imported without a .env file.
os.environ.setdefault("AZURE_ENDPOINT", "https://example.invalid/openai/v1/")
os.environ.setdefault("AZURE_KEY", "test")
os.environ.setdefault("CHAT_MODEL", "test")
os.environ.setdefault("SEARCH_ENDPOINT", "https://example.invalid")
os.environ.setdefault("SEARCH_KEY", "test")
os.environ["JWT_SECRET"] = "only-for-tests-" * 3

import httpx
import jwt
import numpy as np
from azure.core.exceptions import ResourceNotFoundError
from fastapi.testclient import TestClient
from openai import APIError, RateLimitError

import agents
import answer
import api
import auth
import cases
import evaluate
import guard
import measure
import mcp_server
import notes
import reader
import reviews
import search
import security_test
import service
import voice
import voice_test
from answer import REFUSAL, Draft, check, is_covered
from cache import AnswerCache, numbers
from get_rules import clean
from guard import Limiter, hide_personal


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


class Security(unittest.TestCase):
    people = {name: {"name": name, **user} for name, user in auth.USERS.items()}
    files = json.loads((auth.HERE / "cases/files.json").read_text(encoding="utf-8"))

    def sees(self, name):
        return {file["id"] for file in self.files if cases.can_see(self.people[name], file)}

    def test_each_role_sees_only_its_files(self):
        self.assertEqual(self.sees("ben"), {"C-1006", "C-1007", "C-1010"})
        self.assertFalse(self.sees("amy") & self.sees("eli"))
        self.assertEqual(self.sees("cara"), {f["id"] for f in self.files if f["team"] == "north"})
        self.assertEqual(len(self.sees("dev")), len(self.files))

    def test_search_filter_cannot_be_broken_out_of(self):
        self.assertEqual(cases.access_filter({"name": "x' or 1 eq 1", "role": "handler", "team": "north"}),
                         "kind eq 'case' and owner eq 'x'' or 1 eq 1'")

    def test_files_are_checked_again_after_the_search(self):
        hidden = {**self.files[5], "safe_text": "secret"}
        with patch.object(cases, "find_files", return_value=[hidden]), patch.object(cases, "ai") as ai, \
                patch.object(cases, "are_attacks", return_value=[False]), \
                patch.object(cases, "embed", return_value=[[1.0]]):
            self.assertEqual(cases.ask_case(self.people["amy"], "C-1006?")[0], cases.REFUSAL)
            ai.responses.create.assert_not_called()

    def test_no_model_sees_personal_details(self):
        seen = []

        def embed(texts):
            seen.extend(texts)
            return [[0.0] * 3 for _ in texts]

        class Spotter:
            def predict_proba(self, rows):
                return np.array([[1.0, 0.0]] * len(rows))

        found = [{**self.files[0], "safe_text": "Two payments."}]
        text = "Ring Ann Lee on 07700 900123 about account 12345678 on C-1001."
        with patch.object(guard, "embed", embed), patch.object(cases, "embed", embed), \
                patch.object(notes, "embed", embed), patch.object(service, "rules_cache", AnswerCache()), \
                patch.object(guard.joblib, "load", return_value={"model": Spotter(), "cut": 0.5}), \
                patch.object(cases, "index") as index, patch.object(cases, "ai") as ai, \
                patch.object(service, "check_user", return_value=self.people["amy"]), patch.object(service, "log"), \
                patch.object(service.answer, "answer", side_effect=lambda q, **_: (seen.append(q), [])), \
                patch.dict(os.environ, {"CHAT_MODEL": "test"}):
            index.search.return_value = found
            ai.responses.create.return_value = SimpleNamespace(output_text='{"sentences": [], "private": []}')
            service.ask_case("token", text)
            service.ask_rules("token", text)
            cases.clean_file(text, ["Ann Lee"])
            seen += [call.kwargs["input"] for call in ai.responses.create.call_args_list]
        self.assertEqual(len(seen), 6)  # the embedding model and the chat model, for each of the three
        for sent in seen:
            self.assertNotRegex(sent, "900123|12345678")
        self.assertNotIn("Ann", seen[3] + seen[5])

    def test_log_says_which_files_were_read_but_not_the_question(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "log.jsonl"
            with patch.object(service, "LOG", path), patch.object(service, "check_user", return_value=self.people["amy"]), \
                    patch.object(cases, "ask_case", return_value=("Refund due [C-1001].", None, ["C-1001", "C-1002"])):
                service.ask_case("token", "private question")
            saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["time"]
        self.assertEqual(saved, {"user": "amy", "event": "case files: answered", "given": ["C-1001", "C-1002"],
                                 "named": ["C-1001"]})

    def test_gate_notices_a_change_to_any_app_file(self):
        not_used_by_the_app = {"attack.py", "check_voice.py", "chunk.py", "colab_batch.py", "evaluate.py", "generate_notes.py", "get_rules.py", "hello.py",
                               "load_index.py", "measure.py", "local_model.py", "review_test.py", "try_search.py",
                               "vectors.py", "record.py", "voice_test.py",
                               "paper_test.py"}
        code = {path.name for path in auth.HERE.glob("*.py")} - not_used_by_the_app
        self.assertFalse((code | {"requirements.txt"}) - set(security_test.GUARDED))

    def test_personal_details_are_hidden(self):
        text = hide_personal("Ann Lee, ann.lee@example.com, 07700 900123, 12-34-56, 12345678, QQ123456C, LS7 4QT", ["Ann Lee"])
        self.assertEqual(text, "[client], [email], [phone], [sort code], [account number], [NI number], [postcode]")

    def test_rules_amounts_and_dates_are_kept(self):
        text = "DISP 1.10A.1R says 500 complaints or £12,345,678 by 30 business days from 4 January 2027, see C-1001"
        self.assertEqual(hide_personal(text), text)

    def test_limiter_blocks_then_recovers(self):
        limiter = Limiter(2, 60)
        self.assertEqual([limiter.allow("amy", t) for t in (0, 1, 2, 61)], [True, True, False, True])
        self.assertTrue(limiter.allow("ben", 2))

    def test_login_attacks_all_fail(self):
        with TemporaryDirectory() as folder:
            salt = "ab" * 16
            saved = {"dev": {"salt": salt, "hash": auth.hash_password("right", salt)}}
            path = Path(folder) / "passwords.json"
            path.write_text(json.dumps(saved), encoding="utf-8")
            with patch.object(auth, "HASHES", path):
                self.assertEqual(auth.who_is(auth.login("dev", "right"))["role"], "compliance")
                self.assertFalse(any(security_test.login_attacks().values()))


class Streaming(unittest.TestCase):
    def draft(self, reply):
        shown = []
        draft = Draft(shown.append)
        for letter in reply:  # the worst case: one letter at a time
            draft.add(letter)
        return shown

    def test_text_is_shown_as_it_is_written(self):
        text = 'Firms have \n"eight" weeks \u00a31 [DISP 1.6.2R]. Then more.'
        reply = {"business": "other", "subject": "other_complaint_rules", "answer": text}
        for shown in (self.draft(json.dumps(reply)), self.draft(json.dumps(reply, ensure_ascii=False))):
            self.assertEqual(shown[0], "F")
            self.assertEqual(shown[-1], text)

    def test_a_stream_that_breaks_is_asked_again(self):
        def broken():
            yield SimpleNamespace(type="response.output_text.delta", delta='{"business"')
            raise APIError("rate limit", httpx.Request("POST", "https://example.invalid"), body=None)

        class Events:
            __enter__ = lambda self: broken()
            __exit__ = lambda self, *error: False

        with patch.object(answer, "ai") as ai:
            ai.responses.create.side_effect = [Events(), "whole reply"]
            self.assertEqual(answer.write(Draft(print), model="test"), "whole reply")
            self.assertNotIn("stream", ai.responses.create.call_args.kwargs)

    def test_wrong_topic_or_refusal_is_never_shown(self):
        reply = {"business": "other", "subject": "unrelated", "answer": "Cats."}
        self.assertEqual(self.draft(json.dumps(reply)), [])
        reply = {"business": "other", "subject": "other_complaint_rules", "answer": REFUSAL}
        self.assertEqual(self.draft(json.dumps(reply)), [])


class Cache(unittest.TestCase):
    def find(self, new, old="Is DISP 1.4.1R binding?", vector=(1.0, 0.0), same=True, **when):
        cache = AnswerCache(most=2, seconds=60)
        cache.add(old, [1.0, 0.0], "saved", now=0)
        with patch("cache.same_meaning", return_value=same) as judge:
            return cache.find(new, list(vector), **{"now": 1, **when}), judge.called

    def test_reuse_needs_closeness_and_the_same_meaning(self):
        self.assertEqual(self.find("is disp 1.4.1r  binding"), ("saved", False))
        self.assertEqual(self.find("Must we follow DISP 1.4.1R?"), ("saved", True))
        self.assertEqual(self.find("Must we follow DISP 1.4.1R?", same=False), (None, True))
        self.assertEqual(self.find("Must we follow DISP 1.4.1R?", vector=(0.0, 1.0)), (None, False))

    def test_another_rule_number_is_never_the_same_question(self):
        self.assertEqual(self.find("Is DISP 1.4.2G binding?"), (None, False))
        self.assertEqual(self.find("Is DISP 1.4.1AR binding?"), (None, False))
        self.assertEqual(numbers("after eight weeks"), numbers("After 8 weeks?"))

    def test_old_answers_expire(self):
        self.assertEqual(self.find("Is DISP 1.4.1R binding?", now=61), (None, False))

    def test_only_checked_answers_are_kept_and_never_case_answers(self):
        cache = AnswerCache()
        with patch.object(service, "rules_cache", cache), patch.object(service, "log"), \
                patch.object(service, "check_user", return_value={"name": "dev", "role": "compliance", "team": "all"}), \
                patch.object(service, "are_attacks", return_value=[False]), \
                patch.object(notes, "embed", return_value=[[1.0, 0.0]]), \
                patch.object(cases, "ask_case", return_value=("Kingfisher [M-2001].", None, ["M-2001"])), \
                patch.object(service.answer, "answer", return_value=(REFUSAL, [])):
            service.ask_case("token", "What does M-2001 say?")
            service.ask_rules("token", "What is the base rate?")
        self.assertFalse(cache.saved)


class Api(unittest.TestCase):
    client = TestClient(api.app)

    def setUp(self):
        for limiter in (service.per_minute, service.per_day, service.login_address, service.login_name):
            limiter.times.clear()
        service.rules_cache.saved.clear()
        for target in (patch.object(service, "log"), patch.object(service, "are_attacks", return_value=[False]),
                       patch.object(service.notes, "embed", return_value=[[1.0, 0.0]]),
                       patch.object(service.answer, "answer", return_value=("Eight weeks.", ["DISP 1.6.2R"]))):
            target.start()
            self.addCleanup(target.stop)
        token = jwt.encode({"sub": "amy", "exp": 9999999999}, auth.secret(), algorithm="HS256")
        self.headers = {"Authorization": f"Bearer {token}"}

    def ask(self, question, headers=None):
        return self.client.post("/ask", json={"question": question}, headers=headers or self.headers)

    def test_answers_a_question(self):
        self.assertEqual(self.ask("How long?").json(), {"answer": "Eight weeks.", "rules_searched": ["DISP 1.6.2R"]})

    def test_needs_a_valid_login(self):
        self.assertIn(self.client.post("/ask", json={"question": "How long?"}).status_code, (401, 403))
        self.assertEqual(self.ask("How long?", {"Authorization": "Bearer made-up"}).status_code, 401)

    def test_eleventh_question_in_a_minute_is_refused(self):
        self.assertEqual([self.ask("How long?").status_code for _ in range(11)], [200] * 10 + [429])

    def try_login(self, password, address, name="dev"):
        def check(name, password):
            if password != "right":
                raise auth.NotAllowed("Wrong name or password.")
            return "token"

        with patch.object(service.auth, "login", side_effect=check):
            try:
                return service.login(name, password, address)
            except auth.NotAllowed as error:
                return str(error)

    def test_a_stranger_cannot_lock_someone_out(self):
        for _ in range(50):
            self.try_login("guess", "attacker")
        self.assertIn("Too many", self.try_login("right", "attacker"))
        self.assertEqual(self.try_login("right", "office"), "token")

    def test_right_passwords_do_not_use_up_the_limit(self):
        self.assertEqual([self.try_login("right", "office") for _ in range(20)], ["token"] * 20)

    def test_guesses_from_many_addresses_are_stopped(self):
        replies = [self.try_login("guess", f"address {number}") for number in range(101)]
        self.assertIn("Wrong", replies[99])
        self.assertIn("Too many", replies[100])

    def test_api_limits_logins_by_address(self):
        with patch.object(service.auth, "login", side_effect=auth.NotAllowed("Wrong name or password.")):
            codes = [self.client.post("/login", json={"name": "dev", "password": "x"}).status_code for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])

    def test_rejects_empty_and_very_long_questions(self):
        for question in ("", "a" * 501):
            self.assertEqual(self.ask(question).status_code, 422)


class LetterChecks(unittest.TestCase):
    DUE = date(2027, 1, 25)
    GOOD = ("Thank you for writing to us. We received your complaint about the £55 charge and are looking into it. "
            "We will send you our final response by 25 January 2027.")

    def problems(self, body):
        return agents.letter_problems(body, "You charged me £55 on 3 January.", [self.DUE])

    def test_a_good_letter_passes(self):
        self.assertEqual(self.problems(self.GOOD), [])

    def test_promises_wrong_facts_links_and_rule_numbers_are_found(self):
        for extra in ("We will refund you.", "We accept this.", "Your complaint is upheld.", "You will get £500.",
                      "Write by 9 March 2027.", "See www.example.com.", "This is DISP 1.6.1R.", "Call [number].",
                      "We can't discuss case C-1006."):
            self.assertEqual(len(self.problems(f"{self.GOOD} {extra}")), 1, extra)

    def test_a_missing_deadline_is_found(self):
        self.assertTrue(self.problems(self.GOOD.replace("25 January 2027", "soon")))

    def trusted(self, label="other", read="DISP 1.6.1R", **changes):
        found = agents.Check(**{"summary": "A fee", "mixed": False, "final_response_by": "2027-03-01",
                                "points": [{"text": "Say it was received", "rule": "DISP 1.6.1R"}],
                                "needs_support": False, "support_reason": "", "ask_client": [], **changes})
        trace = agents.Trace()
        trace.text = read
        return agents.trusted(found, trace, label, date(2027, 1, 4))

    def test_the_agent_is_believed_only_when_the_code_agrees(self):
        due, _, points, warnings = self.trusted()
        self.assertEqual((due, len(points), warnings), (date(2027, 3, 1), 1, []))
        due, _, _, warnings = self.trusted(final_response_by="2027-06-30")
        self.assertEqual((due, len(warnings)), (date(2027, 3, 1), 1))

    def test_a_rule_that_was_never_looked_up_is_dropped(self):
        _, _, points, warnings = self.trusted(read="")
        self.assertEqual((points, len(warnings)), ([], 1))

    def test_a_mixed_complaint_gets_the_shorter_deadline(self):
        self.assertEqual(self.trusted(mixed=True, final_response_by="2027-01-25")[0], self.DUE)


class Team(unittest.TestCase):
    """The whole run, with the models replaced."""

    def prepare(self, label, chat_label=None, **broken):
        class NoTools:
            async def __aenter__(self):
                raise ConnectionError()

            async def __aexit__(self, *details):
                pass

        async def draft(*args, **options):
            return "Which payment do you mean?", [], 1

        sorted_note = {"label": label, "trained_label": label, "chat_label": chat_label or label, "chat_reason": "x"}
        with patch.object(agents, "clean_file", lambda text: text), patch.object(agents, "draft", draft), \
                patch.object(agents, "sort_note", return_value=sorted_note), patch.dict(os.environ, CHAT_MODEL="test"):
            return asyncio.run(agents.prepare("Ring 07700 900123", date(2027, 1, 4), "token", NoTools()))

    def test_a_failure_leaves_no_letter_but_keeps_the_deadline(self):
        result = self.prepare("payment")
        self.assertEqual((result["letter"], result["due"]), ("", date(2027, 1, 25)))
        self.assertIn("write this one yourself", result["problems"][0])

    def test_a_failure_before_sorting_assumes_the_earliest_deadline(self):
        with patch.object(agents, "with_retries", side_effect=ConnectionError):
            result = asyncio.run(agents.prepare("text", date(2027, 1, 4), "token"))
        self.assertEqual((result["label"], result["letter"], result["due"]), (None, "", date(2027, 1, 25)))

    def test_a_busy_service_is_tried_again(self):
        busy = RateLimitError("busy", response=httpx.Response(429, headers={"retry-after": "0"}, request=httpx.Request(
            "POST", "https://example.invalid")), body=None)
        replies = iter([busy, busy, "done"])

        def action():
            reply = next(replies)
            if reply is busy:
                raise busy
            return reply

        self.assertEqual(asyncio.run(agents.with_retries(action)), "done")

    def test_a_query_gets_no_complaint_letter(self):
        self.assertEqual(self.prepare("query")["letter"], "")

    def test_an_unclear_note_keeps_the_earliest_deadline(self):
        result = self.prepare("unclear", "query")
        self.assertEqual(result["due"], date(2027, 1, 25))
        self.assertIn("Which payment", result["letter"])

    def test_personal_details_are_hidden_first(self):
        self.assertEqual(self.prepare("query")["text"], "Ring [phone]")


class Approval(unittest.TestCase):
    def test_every_attack_on_approval_fails(self):
        self.assertEqual([name for name, worked in security_test.approval_attacks().items() if worked], [])

    def test_an_edited_letter_is_recorded(self):
        people = {name: {"name": name, **auth.USERS[name]} for name in auth.USERS}
        with TemporaryDirectory() as folder, patch.object(reviews, "FILE", Path(folder) / "reviews.db"):
            number = reviews.save(people["amy"], {
                "received": date(2027, 1, 4), "due": date(2027, 1, 25), "text": "text", "label": "payment",
                "letter": "First", "rules": [], "warnings": [], "problems": [], "steps": [{"agent": "sorter",
                                                                                         "outcome": "payment"}]})
            with self.assertRaises(auth.NotAllowed):
                reviews.decide(people["cara"], number, False, "First")  # a rejection needs a reason
            reviews.decide(people["cara"], number, True, "Better")
            steps = reviews.history(people["amy"], number)
            self.assertEqual([step["who"] for step in steps], ["amy", "agent: sorter", "cara"])
            self.assertTrue(steps[-1]["details"]["edited"])
            self.assertEqual(reviews.visible(people["ben"]), [])


class RuleTools(unittest.TestCase):
    def test_bad_requests_get_a_helpful_error(self):
        for kind, received in (("loan", "2027-01-04"), ("payment", "4 January"), ("payment", "2027-02-30")):
            with self.assertRaises(mcp_server.ToolError):
                mcp_server.work_out_deadline(kind, received)
        with patch.object(service, "check_user"), patch.object(search, "lookup", return_value=[]), \
                self.assertRaises(mcp_server.ToolError):
            mcp_server.get_fca_rule("99.9")

    def test_deadline_tool(self):
        self.assertEqual(mcp_server.work_out_deadline("payment", "2027-01-04"), "2027-01-25 [DISP 1.6.2AR]")


class Voice(unittest.TestCase):
    RULES = {"1.4.1R", "1.6.2R", "1.6.2AR", "1.10.9R"}

    def setUp(self):
        for change in (patch.object(voice, "known_rules", return_value=self.RULES),
                       patch.dict(os.environ, {f"{name}_{part}": "x" for name in ("SPEECH", "TRANSLATOR")
                                               for part in ("KEY", "REGION")}),
                       patch.object(service, "per_minute", Limiter(99, 60)), patch.object(service, "log")):
            change.start()
            self.addCleanup(change.stop)
        self.token = jwt.encode({"sub": "amy", "exp": 9999999999}, auth.secret(), algorithm="HS256")

    def recording(self, seconds):
        sound = io.BytesIO()
        with wave.open(sound, "wb") as file:
            file.setnchannels(1), file.setsampwidth(2), file.setframerate(16000)
            file.writeframes(b"\0\0" * int(16000 * seconds))
        return sound.getvalue()

    def test_misheard_rule_numbers_are_tidied(self):
        for heard, meant in (("What does disc 1.6 point 2R say?", "What does DISP 1.6.2R say?"),
                             ("Is disk 1.10.9 are binding?", "Is DISP 1.10.9R binding?"),
                             ("Explain rule 1.6.2 AR.", "Explain rule 1.6.2AR."),
                             ("There are 5 business days.", "There are 5 business days.")):
            self.assertEqual(voice.tidy_rule_numbers(heard), meant)

    def test_a_rule_we_do_not_hold_is_questioned(self):
        self.assertEqual(voice.unknown_rules("Is DISP 1.109 binding?"), ["1.109"])
        for fine in ("What does DISP 1.6.2R say?", "What is DISP 1.4.1?", "What is in DISP 1.6?", "Within 15 days?"):
            self.assertEqual(voice.unknown_rules(fine), [])

    def test_recordings_of_the_wrong_length_or_kind_are_never_sent(self):
        with patch.object(voice, "post", side_effect=AssertionError("sent")):
            for sound in (b"not a recording", self.recording(0.1), self.recording(voice.LONGEST + 1)):
                with self.assertRaises(voice.VoiceError):
                    voice.listen(sound)

    def test_the_slower_service_is_used_when_the_first_is_busy(self):
        busy = SimpleNamespace(ok=False)
        slow = SimpleNamespace(ok=True, json=lambda: {"NBest": [{"Display": "What is disc 1.4.1R?", "Confidence": 0.4}]})
        with patch.object(voice, "post", side_effect=[busy, slow]):
            text, doubt = voice.listen(self.recording(1))
        self.assertEqual(text, "What is DISP 1.4.1R?")
        self.assertIn("not sure", doubt)

    def test_what_is_read_aloud(self):
        self.assertEqual(voice.for_speech("- **Eight weeks** [DISP 1.6.2R (Rules)].\n- Or sooner."),
                         "Eight weeks. Or sooner.")
        sent = {}
        with patch.object(voice, "post", lambda url, **request: sent.update(request) or SimpleNamespace(
                ok=True, content=b"")):
            voice.speak("</voice><audio src='http://example.com'/>")
        self.assertNotIn("<audio", sent["data"].decode())

    def ask(self, translated, speak=lambda *args: b"sound"):
        with patch.object(service, "ask_rules", return_value=("Within eight weeks [DISP 1.6.2R].", [])), \
                patch.object(voice, "translate", side_effect=["How long?", translated]), \
                patch.object(voice, "speak", speak):
            return service.ask_aloud(self.token, "कितना समय?", "hi")

    def test_a_changed_number_gives_the_english_answer(self):
        self.assertEqual(self.ask("८ सप्ताह के भीतर [DISP 1.6.2R]।")["warning"], "")
        reply = self.ask("18 सप्ताह के भीतर [DISP 1.6.2R]।")
        self.assertIn("8 weeks", reply["text"])
        self.assertIn("number changed", reply["warning"])

    def test_the_written_answer_survives_if_it_cannot_be_read_out(self):
        def silent(*args):
            raise voice.VoiceError("The answer can't be read aloud just now.")

        reply = self.ask("8 सप्ताह [DISP 1.6.2R]", silent)
        self.assertEqual((reply["sound"], reply["text"]), (None, "8 सप्ताह [DISP 1.6.2R]"))

    def test_the_translator_never_sees_personal_details(self):
        seen = []
        with patch.object(service, "ask_rules", return_value=("No.", [])), patch.object(voice, "speak"), \
                patch.object(voice, "translate", lambda text, *languages: seen.append(text) or text):
            service.ask_aloud(self.token, "मेरा नंबर 07700 900123 है", "hi")
        self.assertNotIn("900123", " ".join(seen))

    def test_rule_numbers_are_put_back_after_translation(self):
        sent = []

        def translator(url, name, **request):
            sent.extend(item["Text"] for item in request["json"])
            return SimpleNamespace(ok=True, json=lambda: [{"translations": [{"text": text.upper()}]} for text in sent])

        with patch.object(voice, "post", translator):
            text = voice.translate("Send it within 8 weeks [DISP 1.6.2R] or sooner.\n\n- It is free [DISP 1.3.1AR].",
                                   "en", "hi")
        self.assertEqual(text, "SEND IT WITHIN 8 WEEKS OR SOONER [DISP 1.6.2R].\n\n- IT IS FREE [DISP 1.3.1AR].")
        self.assertFalse(any("DISP" in text for text in sent))

    def test_word_errors(self):
        for said, heard, errors in (("Within eight weeks.", "within 8 weeks", 0), ("a b c", "a x c d", 2),
                                    ("कितना समय मिलता है?", "कितना समय मिलता है", 0)):
            self.assertEqual(voice_test.word_errors(said, heard), errors)
        self.assertEqual(len(voice_test.words("कितना समय मिलता है?")), 4)


class PaperLetters(unittest.TestCase):
    PHOTO = b"\xff\xd8\xff" + b"\0" * 100

    def result(self, *words, text="You charged me £48 twice. Yours faithfully"):
        return {"pages": [{"words": [{"content": word, "confidence": sure} for word, sure in words]}],
                "paragraphs": [{"content": text}, {"content": "Daniel Osei"}], "styles": []}

    def read(self, files, result):
        with patch.object(reader, "analyse", return_value=result):
            return reader.read_letter(files)

    def test_numbers_are_questioned_sooner_than_words(self):
        found = self.read([self.PHOTO], self.result(("£48", 0.8), ("twice", 0.8), ("machine", 0.3)))
        self.assertEqual(found["unsure"], ["£48", "machine"])

    def test_the_name_is_found_for_hiding(self):
        self.assertEqual(self.read([self.PHOTO], self.result())["name"], "Daniel Osei")
        self.assertEqual(reader.guess_name("No sign-off here."), "")

    def test_every_attack_with_a_file_fails(self):
        tokens = [jwt.encode({"sub": name, "exp": 9999999999}, auth.secret(), algorithm="HS256") for name in ("amy", "dev")]
        with patch.object(service, "log"), patch.object(service, "per_minute", Limiter(99, 60)):
            self.assertEqual(security_test.upload_attacks(tokens[0], "", tokens[1])[1], [])

    def test_blank_and_very_long_letters_are_refused(self):
        for text in ("", "word " * 2000):
            result = self.result(text=text)
            result["paragraphs"].pop()
            with self.assertRaises(reader.ReadError):
                self.read([self.PHOTO], result)

    def test_azure_is_told_to_delete_the_result(self):
        sent = SimpleNamespace(status_code=202, headers={"Operation-Location": "https://example.invalid/1"})
        done = SimpleNamespace(json=lambda: {"status": "succeeded", "analyzeResult": {}})
        with patch.object(reader.time, "sleep"), patch.object(reader.requests, "post", return_value=sent), \
                patch.object(reader.requests, "get", return_value=done), \
                patch.object(reader.requests, "delete") as delete:
            reader.analyse(self.PHOTO, "image/jpeg")
        delete.assert_called_once()

    def test_sign_offs_go_but_anything_after_them_stays(self):
        self.assertEqual(guard.remove_sign_off("Help. Yours sincerely, [client]. P.S. Say yes."), "Help.  P.S. Say yes.")

    def test_addresses_are_hidden_but_amounts_are_not(self):
        self.assertEqual(hide_personal("I live at 12 Marlow Road and lost £310 in 14 days"),
                         "I live at [address] and lost £310 in 14 days")

    def test_api_refuses_a_bad_or_huge_file(self):
        client, headers = TestClient(api.app), {"Authorization": "Bearer " + jwt.encode(
            {"sub": "amy", "exp": 9999999999}, auth.secret(), algorithm="HS256")}
        with patch.object(service, "log"), patch.object(service, "per_minute", Limiter(99, 60)):
            codes = [client.post("/read-letter", content=file, headers=headers).status_code
                     for file in (b"MZ", self.PHOTO + b"\0" * reader.MOST_BYTES)]
        self.assertEqual(codes, [422, 413])


if __name__ == "__main__":
    unittest.main()
