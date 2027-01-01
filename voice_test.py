"""Check the voice assistant on 10 questions: wrong words, right answers and response time.

  python voice_test.py computer    read out by Azure voices, half with added noise
  python voice_test.py harder      more computer voices: fast, on the phone, or with people talking behind them
  python voice_test.py person      your own recordings, made with: python -m streamlit run record.py
"""
import io
import json
import re
import statistics
import sys
import time
import wave
from pathlib import Path

import jwt
import numpy as np

import service
import voice
from auth import secret
from measure import patiently

HERE = Path(__file__).parent
RECORDINGS = HERE / "data/recordings"
VOICES = {"en": ["en-GB-RyanNeural", "en-IN-NeerjaNeural", "en-GB-LibbyNeural", "en-IN-PrabhatNeural"],
          "hi": ["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"]}


def words(text):
    """Compare what was said, not how it is written: ignore punctuation, and treat "eight" and "8" as the same."""
    return re.sub(r"[?!,;:।'\"()-]|\.(?!\d)", " ", voice.with_digits(text).lower()).replace("um ", "").split()


def word_errors(said, heard):
    """The fewest words to add, remove or change to turn one into the other (edit distance)."""
    said, heard = words(said), words(heard)
    row = list(range(len(heard) + 1))
    for i, word in enumerate(said, 1):
        last, row = row, [i]
        for j, other in enumerate(heard, 1):
            row.append(min(row[-1] + 1, last[j] + 1, last[j - 1] + (word != other)))
    return row[-1]


def read_out(text, name, rate="0%"):
    """A computer voice reading the text, as numbers."""
    language = "-".join(name.split("-")[:2])
    reply = voice.post(f"https://{voice.os.environ['SPEECH_REGION'].strip()}.tts.speech.microsoft.com/"
                       "cognitiveservices/v1",
                       headers={"Content-Type": "application/ssml+xml", "User-Agent": "fca-assistant",
                                "X-Microsoft-OutputFormat": "riff-16khz-16bit-mono-pcm"},
                       data=f"<speak version='1.0' xml:lang='{language}'><voice name='{name}'><prosody rate='{rate}'>"
                            f"{text}</prosody></voice></speak>".encode())
    reply.raise_for_status()
    with wave.open(io.BytesIO(reply.content)) as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16).astype(float)


def add_behind(sound, other, gap):
    """Mix another sound in, this many decibels quieter than the speaker."""
    other = np.resize(other, len(sound))
    return sound + other * np.sqrt((sound ** 2).mean() / (other ** 2).mean()) * 10 ** (-gap / 20)


def over_the_phone(sound):
    """Keep only the pitches an old phone line carries (300 to 3,400 Hz), and add a little hiss."""
    parts, pitches = np.fft.rfft(sound), np.fft.rfftfreq(len(sound), 1 / 16000)
    parts[(pitches < 300) | (pitches > 3400)] = 0
    sound = np.fft.irfft(parts, len(sound))
    return add_behind(sound, np.random.default_rng(0).normal(0, 1, len(sound)), 20)


def computer_recording(item, number):
    """Make a recording as the page would. The first set has noise behind odd ones. The harder set says what to do."""
    path = HERE / f"data/computer_voice/{item['id']}.wav"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        name = item.get("voice") or VOICES[item["language"]][number % len(VOICES[item["language"]])]
        kind = item.get("sound", "noise" if number % 2 else "clean")
        sound = read_out(item["question"], name, "+30%" if kind == "fast" else "0%")
        if kind == "noise":
            sound = add_behind(sound, np.random.default_rng(number).normal(0, 1, len(sound)), 15)
        elif kind == "voices":  # two other people talking nearby
            others = [read_out("I told him the parcel would be here on Tuesday, but nobody rang, so we went to the shop "
                               "instead and had some lunch.", other) for other in ("en-GB-RyanNeural", "en-GB-MiaNeural")]
            length = min(map(len, others))
            sound = add_behind(sound, others[0][:length] + others[1][:length], 10)
        elif kind == "phone":
            sound = over_the_phone(sound)
        with wave.open(str(path), "wb") as file:
            file.setnchannels(1), file.setsampwidth(2), file.setframerate(16000)
            file.writeframes(np.clip(sound, -32768, 32767).astype(np.int16).tobytes())
    return path.read_bytes()


def main(source):
    name = "spoken_harder" if source == "harder" else "spoken_questions"
    items = json.loads((HERE / f"tests/{name}.json").read_text(encoding="utf-8"))
    token = jwt.encode({"sub": "amy", "exp": int(time.time()) + 3600}, secret(), algorithm="HS256")
    rows = []
    for number, item in enumerate(items):  # one at a time, so the timings are fair
        path = RECORDINGS / f"{item['id']}.wav"
        if source == "person" and not path.exists():
            print(item["id"], "not recorded yet")
            continue
        sound = path.read_bytes() if source == "person" else computer_recording(item, number)
        service.per_minute.times.clear()  # the test asks more in a minute than a user may
        start = time.perf_counter()
        heard, doubt = service.hear(token, sound, item["language"])
        listened = time.perf_counter()
        answer = patiently(service.ask_aloud, token, heard, item["language"])
        done = time.perf_counter()
        rows.append({"id": item["id"], "language": item["language"], "said": item["question"], "heard": heard,
                     "words": len(words(item["question"])), "errors": word_errors(item["question"], heard),
                     "asked_to_check": doubt, "answered": bool(re.search(item["key_fact"], answer["english"], re.I)),
                     "in_language": not answer["warning"], "warning": answer["warning"], "answer": answer["text"],
                     "question_in_english": answer["question"], "english": answer["english"],
                     "listen_seconds": round(listened - start, 2), "total_seconds": round(done - start, 2)})
        print({key: rows[-1][key] for key in ("id", "heard", "errors", "asked_to_check", "answered", "warning",
                                              "listen_seconds", "total_seconds")})
    if not rows:
        return
    summary = {"recordings": len(rows)}
    for language in voice.LANGUAGES:
        group = [row for row in rows if row["language"] == language]
        if group:
            summary[language] = {
                "wrong_words": f"{sum(row['errors'] for row in group)}/{sum(row['words'] for row in group)}",
                "right_answers": f"{sum(row['answered'] for row in group)}/{len(group)}",
                "median_seconds": round(statistics.median(row["total_seconds"] for row in group), 1),
                "slowest_seconds": round(max(row["total_seconds"] for row in group), 1)}
    summary["median_listen_seconds"] = round(statistics.median(row["listen_seconds"] for row in rows), 2)
    (HERE / f"results/voice_{source}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (HERE / f"data/voice_{source}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "computer")
