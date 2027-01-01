"""Ask the chat model to invent more training notes: python generate_notes.py

Saves notes/train_generated.txt. Notes that nearly copy another note, or any test note, are dropped.
"""
import json
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from measure import patiently
from notes import GUIDE, HERE, LABELS, TEST_SETS, embed, read_notes
from search import ai

PER_LABEL = 405
BATCH = 20
TOPICS = {
    "payment": ["bank transfers", "card payments and refunds", "direct debits and standing orders", "scams and fraud",
                "cash machines", "payments abroad and exchange rates", "e-money, wallets and prepaid cards",
                "wages, rent and bills paid late", "blocked or held payments"],
    "other": ["pensions and retirement income", "investment advice and funds", "ISAs and savings", "mortgages",
              "loans, debt and credit files", "car and home insurance", "life, health and travel insurance",
              "bereavement and estates", "service, delays, privacy and lost papers"],
}
ANY_TOPIC = TOPICS["payment"] + TOPICS["other"]
STYLES = ["short text messages with typos and no capitals", "polite and apologetic", "angry and blunt",
          "a worried older person", "formal, as in a letter", "chatty, with unneeded detail",
          "staff notes of a phone call, such as 'client says...'", "written for a relative or client",
          "a question rather than a statement", "one short sentence each"]
FORMAT = {"format": {"type": "json_schema", "name": "notes", "strict": True, "schema": {
    "type": "object", "properties": {"notes": {"type": "array", "items": {"type": "string"}}},
    "required": ["notes"], "additionalProperties": False}}}


def write_batch(job):
    label, topic, style, examples = job
    prompt = (f"{GUIDE}\n\nInvent {BATCH} different client notes that clearly deserve the label '{label}' and no other. "
              f"Topic: {topic}. Style: {style}. Use British English, 4 to 40 words each, and vary the situation, "
              f"opening and length. No real people or firms. Don't use the label's name.\n"
              f"Examples of '{label}':\n" + "\n".join(examples))
    result = patiently(lambda: ai.responses.create(
        model=os.environ["CHAT_MODEL"], input=prompt, text=FORMAT, temperature=1))
    return [(label, re.sub(r"\s+", " ", note).strip()) for note in json.loads(result.output_text)["notes"]]


def unit_vectors(notes):
    vectors = []
    for start in range(0, len(notes), 500):
        vectors += patiently(embed, notes[start:start + 500])
    return np.array(vectors)  # this model's vectors already have length 1


def main():
    random.seed(1)
    written = read_notes("train")
    jobs = []
    for label in LABELS:
        pairs = [(topic, style) for topic in TOPICS.get(label, ANY_TOPIC) for style in STYLES]
        random.shuffle(pairs)
        own = [note for name, note in written if name == label]
        jobs += [(label, *pair, random.sample(own, 5)) for pair in pairs[:PER_LABEL // BATCH + 6]]
    with ThreadPoolExecutor(4) as pool:
        made = [note for batch in pool.map(write_batch, jobs) for note in batch]
    random.shuffle(made)

    held_out = unit_vectors([note for name in TEST_SETS for _, note in read_notes(name)])
    vectors = unit_vectors([note for _, note in made])
    kept, kept_vectors, dropped = [], [vector for vector in unit_vectors([note for _, note in written])], 0
    counts = dict.fromkeys(LABELS, 0)
    for (label, note), vector in zip(made, vectors):
        if counts[label] == PER_LABEL:
            continue
        if max(held_out @ vector) > 0.80 or max(np.array(kept_vectors) @ vector) > 0.92:
            dropped += 1
            continue
        kept.append((label, note))
        kept_vectors.append(vector)
        counts[label] += 1
    lines = ["# Invented by the chat model with generate_notes.py. Format: label | note"]
    lines += [f"{label} | {note}" for label, note in sorted(kept)]
    (HERE / "notes/train_generated.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("made", len(made), "| dropped as near-copies", dropped, "| kept", counts)


if __name__ == "__main__":
    main()
