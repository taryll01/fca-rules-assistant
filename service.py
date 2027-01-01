"""What the app and the API both use. Every request is checked, limited and logged here."""
import json
import time
from pathlib import Path

from openai import BadRequestError

import answer
import auth
import cases
import notes
from cache import AnswerCache
from guard import Limiter, are_attacks, hide_personal

LOG = Path(__file__).parent / "data/security_log.jsonl"
per_minute, per_day = Limiter(10, 60), Limiter(100, 24 * 60 * 60)
# Failed logins. The tight limit is for one name from one address, so a stranger guessing elsewhere doesn't lock
# the real person out. The loose one is for a name from anywhere, in case the guesses come from many addresses.
login_address, login_name = Limiter(5, 5 * 60), Limiter(100, 60 * 60)
rules_cache = AnswerCache()  # shared by all staff, so only ever holds answers about the public rules


def log(name, event, **details):
    """Keep who and why, but never the question itself, as it may hold personal details."""
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps({"time": int(time.time()), "user": name, "event": event, **details}) + "\n")


def login(name, password, address):
    """Each try is counted before the password is checked, and taken back if it was right."""
    if not (login_address.allow((name, address)) and login_name.allow(name)):
        log(name, "too many login attempts")
        raise auth.NotAllowed("Too many attempts. Please wait five minutes.")
    try:
        token = auth.login(name, password)
    except auth.NotAllowed:
        log(name, "failed login")
        raise
    login_address.undo((name, address))
    login_name.undo(name)
    log(name, "logged in")
    return token


def check_user(token):
    """Who is asking, if their token is valid and they are within their limits."""
    user = auth.who_is(token)
    if not (per_minute.allow(user["name"]) and per_day.allow(user["name"])):
        log(user["name"], "over the limit")
        raise auth.NotAllowed("You've reached the question limit. Please try again later.")
    return user


def ask_rules(token, question, show=None):
    """Pass show, a function, to be given the answer as it is written. The returned answer is the checked one."""
    user = check_user(token)
    question = hide_personal(question)  # first, as the attack spotter uses an Azure model too
    vector = notes.embed([question])[0]  # used three times: to spot attacks, find a saved answer and search
    if are_attacks([question], vectors=[vector])[0]:
        log(user["name"], "rules: looked like an attack")
        return answer.REFUSAL, []
    saved = rules_cache.find(question, vector)
    if saved:
        return saved
    try:
        text, rules = answer.answer(question, vector=vector, show=show)
    except BadRequestError as error:
        if "content management policy" not in str(error):
            raise
        log(user["name"], f"rules: {cases.AZURE_BLOCKED}")
        return answer.REFUSAL, []
    if text != answer.REFUSAL:  # a refusal can be bad luck, so it is worth trying again next time
        rules_cache.add(question, vector, (text, rules))
    return text, rules


def ask_case(token, question):
    user = check_user(token)
    text, why, given = cases.ask_case(user, question)
    # "given" is every file the model read for this person. "named" is the ones its answer told them about.
    named = [] if why else [file for file in given if file in text.upper()]
    log(user["name"], f"case files: {why or 'answered'}", given=given, named=named)
    return text


def sort_note(token, note, received=None):
    check_user(token)
    return notes.sort_note(hide_personal(note), received)
