"""What the app and the API both use. Every request is checked, limited and logged here."""
import json
import time
from pathlib import Path

from openai import BadRequestError

import answer
import auth
import cases
import notes
import reader
import reviews
import voice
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


def read_letter(token, files):
    """Read a paper letter. Staff check the text before it goes any further."""
    user = check_user(token)  # before anything is sent to Azure
    if user["role"] == "compliance":
        raise auth.NotAllowed("Compliance can review letters but not submit complaints.")
    found = reader.read_letter(files)
    log(user["name"], "paper letter read", pages=found["pages"])
    return found


def prepare_letter(token, text, received, name=""):
    """Three agents sort a complaint, check the rules and draft the first letter. It then waits for a person.
    The client's name, if given, is hidden from the text and not saved."""
    import agents  # only loaded when used, so the other pages and the MCP server start quickly
    user = check_user(token)
    if user["role"] == "compliance":
        raise auth.NotAllowed("Compliance can review letters but not submit complaints.")
    number = reviews.save(user, agents.run(text, received, token, [name.strip()] if len(name.strip()) > 1 else []))
    log(user["name"], "letter prepared", complaint=number)
    return number


def letters(token):
    """Complaints this person may see. Opening the page isn't a question to the model, so it has no limit."""
    user = auth.who_is(token)
    return [{**item, "can_decide": reviews.may_decide(user, item)} for item in reviews.visible(user)]


def letter_history(token, number):
    return reviews.history(auth.who_is(token), number)


def decide_letter(token, number, approve, letter, reason=""):
    user = auth.who_is(token)
    letter, reason = letter[:5000], reason[:500]
    try:
        reviews.decide(user, number, approve, letter, reason)
    except auth.NotAllowed:
        log(user["name"], "letter decision refused", complaint=number)
        raise
    log(user["name"], "letter approved" if approve else "letter rejected", complaint=number)


def hear(token, sound, language):
    """Turn a recording into text. Returns the text, and a reason for the user to check it, if there is one."""
    check_user(token)  # before anything is sent to Azure
    return voice.listen(sound, language)


def ask_aloud(token, question, language="en"):
    """Answer a spoken question. The answer is checked in English first, then translated if need be."""
    question = hide_personal(question)
    if language != "en":
        auth.who_is(token)  # the translator isn't for strangers either
        question = voice.translate(question, language, "en")
    english, rules = ask_rules(token, question)
    text, warning, sound = english, "", None
    if language != "en":
        english = voice.with_digits(english)
        text = voice.translate(english, "en", language)
        if not voice.same_numbers(english, text):
            text, language = english, "en"
            warning = "A number changed in translation, so the answer is given in English."
    try:
        sound = voice.speak(text, language)
    except voice.VoiceError as error:  # the written answer is still useful
        warning = f"{warning} {error}".strip()
    return {"question": question, "text": text, "english": english, "rules": rules, "warning": warning, "sound": sound}
