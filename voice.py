"""Speech to text, translation and text to speech, using Azure Speech and Translator.

Sound is sent to Azure and never saved here. The question itself is answered by service.ask_rules, like a typed one.
"""
import io
import json
import os
import re
import wave
from functools import lru_cache
from html import escape
from pathlib import Path

import requests
import truststore
from dotenv import load_dotenv

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")
truststore.inject_into_ssl()

LANGUAGES = {"en": {"name": "English", "speech": "en-GB", "voice": "en-GB-SoniaNeural"},
             "hi": {"name": "Hindi", "speech": "hi-IN", "voice": "hi-IN-SwaraNeural"}}
LONGEST = 30  # seconds
UNSURE = 0.5  # below this, the user is asked to check what was heard
CITATION = re.compile(r"\s*\[(?:DISP[^\]]*|[^\]]*DISP \d[^\]]*)\]")


class VoiceError(Exception):
    """Something the user can be told, such as a recording that is too long."""


@lru_cache
def known_rules():
    """Every rule number we hold, such as 1.6.2R. They are also given to Azure as words to expect."""
    rules = json.loads((HERE / "data/chunks.json").read_text(encoding="utf-8"))
    return {item["rule"].removeprefix("DISP ") for item in rules}


def check_recording(sound):
    try:
        with wave.open(io.BytesIO(sound)) as file:
            seconds = file.getnframes() / file.getframerate()
    except (wave.Error, EOFError, ZeroDivisionError):
        raise VoiceError("That recording can't be read. Please try again.")
    if not 0.5 <= seconds <= LONGEST:
        raise VoiceError(f"Please record between 1 and {LONGEST} seconds.")


def tidy_rule_numbers(text):
    """Azure can hear "DISP 1.6.2R" as "disc 1.6 point 2 are"."""
    text = re.sub(r"(?<=\d)(?:\s+point\s+|\s*\.\s*)(?=\d)", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:disp|disc|disk|disps|dis|desp)\b\.?\s*(?=\d+\.\d)", "DISP ", text, flags=re.IGNORECASE)
    text = re.sub(r"(\d+\.\d+[A-Z]?\.\d+)\s*(?:are|our)\b", r"\1R", text)
    return re.sub(r"(\d+\.\d+[A-Z]?\.\d+)\s+([A-Z]?[RGDE])\b", r"\1\2", text)


def unknown_rules(text):
    """Rule numbers in the text that we don't hold, which usually means they were misheard."""
    bases = {re.sub(r"-?[A-Z]+$", "", rule) for rule in known_rules()}
    numbers = re.findall(r"(?:DISP|rule) (\d+(?:\.\d+[A-Z]?)*(?:-?[A-Z]+)?)\b", text)
    return [number for number in numbers if number not in known_rules() and number not in bases
            and not any(rule.startswith(number + ".") for rule in known_rules())]


def post(url, name="SPEECH", **request):
    headers = {"Ocp-Apim-Subscription-Key": os.environ[f"{name}_KEY"].strip(), **request.pop("headers", {})}
    try:
        return requests.post(url, headers=headers, timeout=30, **request)
    except requests.RequestException:
        raise VoiceError("The voice service can't be reached. Please type your question instead.")


def listen(sound, language="en"):
    """Turn speech into text. Returns the text, and a reason to check it or an empty string."""
    check_recording(sound)
    region, speech = os.environ["SPEECH_REGION"].strip(), LANGUAGES[language]["speech"]
    expect = ["DISP", "PSD complaint", "EMD complaint", "final response", "holding response"]
    expect += [f"DISP {rule}" for rule in sorted(known_rules())]
    options = {"locales": [speech], "phraseList": {"phrases": expect, "biasingWeight": 1.5}}
    reply = post(f"https://{region}.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe",
                 params={"api-version": "2025-10-15"},
                 files={"audio": ("question.wav", sound, "audio/wav"), "definition": (None, json.dumps(options))})
    if reply.ok:
        found = reply.json()
        text = " ".join(part["text"] for part in found["combinedPhrases"])
        sure = min((part.get("confidence", 1) for part in found["phrases"]), default=0)
    else:  # the free tier limits this service, so fall back to the slower one, which takes no hints
        reply = post(f"https://{region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1",
                     params={"language": speech, "format": "detailed"}, data=sound,
                     headers={"Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000"})
        if not reply.ok:
            raise VoiceError("The voice service is busy. Please type your question, or try again in a minute.")
        best = (reply.json().get("NBest") or [{}])[0]
        text, sure = best.get("Display", ""), best.get("Confidence", 0)
    text = tidy_rule_numbers(text.strip())
    if not text:
        raise VoiceError("No words were heard. Please try again, closer to the microphone.")
    wrong = unknown_rules(text)
    if wrong:
        return text, f"I don't hold a rule numbered {', '.join(wrong)}, so I may have misheard it."
    return text, "I'm not sure I heard that correctly." if sure < UNSURE else ""


def translate(text, source, target):
    """Translate each sentence without its rule numbers, then put them back at the end of it.

    Left in place, even marked as not for translation, they made the translator drop the verb next to them."""
    lines = [re.split(r"(?<=[.!?।])\s+", line.strip()) for line in text.split("\n")]
    sentences = [sentence for line in lines for sentence in line if sentence]
    reply = post("https://api.cognitive.microsofttranslator.com/translate", "TRANSLATOR",
                 params={"api-version": "3.0", "from": source, "to": target},
                 json=[{"Text": CITATION.sub("", sentence)} for sentence in sentences],
                 headers={"Ocp-Apim-Subscription-Region": os.environ["TRANSLATOR_REGION"].strip()})
    if not reply.ok:
        raise VoiceError("The translator is busy. Please try again in a minute, or ask in English.")
    results = iter(zip(sentences, reply.json()))

    def rebuild(line):
        done = []
        for _ in filter(None, line):
            sentence, result = next(results)
            words, end = re.fullmatch(r"(.*?)([.!?।]*)", result["translations"][0]["text"].strip(), re.DOTALL).groups()
            done.append(words + "".join(f" {rule.strip()}" for rule in CITATION.findall(sentence)) + end)
        return " ".join(done)

    return "\n".join(rebuild(line) for line in lines)


WORDS = {word: str(number) for number, word in enumerate(
    "two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split(), 2)}


def with_digits(text):
    """Write number words as digits, so that the numbers can be compared after translation."""
    return re.sub(rf"\b({'|'.join(WORDS)})\b", lambda match: WORDS[match[0].lower()], text, flags=re.IGNORECASE)


def same_numbers(first, second):
    """Translation must not change a number. \\d also matches Hindi digits, and int() reads them."""
    def numbers(text):
        return sorted(int(digits) for digits in re.findall(r"\d+", text))
    return numbers(first) == numbers(second)


def for_speech(text):
    """Leave out what sounds odd aloud: rule numbers in brackets, bullets and bold marks."""
    text = re.sub(r"[*#`]|^\s*[-•]\s+", "", CITATION.sub("", text), flags=re.MULTILINE)
    return re.sub(r"\s+", " ", re.sub(r"\s+([.,;:।])", r"\1", text)).strip()


def speak(text, language="en"):
    """Returns an MP3 of the text. The text is escaped, so nothing in it can act as a speech command."""
    chosen = LANGUAGES[language]
    reply = post(f"https://{os.environ['SPEECH_REGION'].strip()}.tts.speech.microsoft.com/cognitiveservices/v1",
                 headers={"Content-Type": "application/ssml+xml", "User-Agent": "fca-assistant",
                          "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3"},
                 data=f"<speak version='1.0' xml:lang='{chosen['speech']}'><voice name='{chosen['voice']}'>"
                      f"{escape(for_speech(text)[:3000])}</voice></speak>".encode())
    if not reply.ok:
        raise VoiceError("The answer can't be read aloud just now.")
    return reply.content
