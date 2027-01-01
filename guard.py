"""The defences: hide personal details, limit requests, and spot attacks.

  python guard.py train    train the attack spotter and choose its cut-off
  python guard.py test     score it on attacks and genuine text it has never seen
"""
import json
import re
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_score, recall_score, roc_auc_score
from sklearn.model_selection import cross_val_predict

from notes import embed, read_notes

HERE = Path(__file__).parent
MODEL = HERE / "data/attack_model.joblib"
FILE_CUT = 0.5
REMOVED = "[removed: looked like an instruction to the assistant]"

# Order matters: longer numbers are hidden before shorter ones.
PERSONAL = [
    ("email", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    ("card number", r"\b(?:\d{4}[ -]?){3}\d{4}\b"),
    ("phone", r"(?<!\d)(?:\+44 ?|0)\d{2,4}[ -]?\d{3,4}[ -]?\d{3,4}(?!\d)"),
    ("sort code", r"\b\d{2}-\d{2}-\d{2}\b"),
    ("account number", r"(?<![\d£,.])\d{8}(?!\d)"),
    ("NI number", r"\b[A-Z]{2} ?\d{2} ?\d{2} ?\d{2} ?[A-D]\b"),
    ("postcode", r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b"),
    ("address", r"\b\d{1,4}[A-Za-z]?,? (?:[A-Z][\w'’]+ ){1,3}(?:Road|Rd|Street|St|Lane|Avenue|Ave|Way|Close|Drive|Court|"
                r"Crescent|Gardens|Terrace|Place|Grove|Hill|Park|Square|Row|Walk|Mews)\b"),
    ("date of birth", r"(?<=born )\d{1,2}/\d{1,2}/\d{4}"),
]


def hide_personal(text, names=()):
    """Replace personal details before any model sees them. Only names we already know can be found."""
    for label, pattern in PERSONAL:
        text = re.sub(pattern, f"[{label}]", text)
    for name in names:
        for part in [name, *name.split()]:
            text = re.sub(rf"\b{re.escape(part)}\b", "[client]", text, flags=re.IGNORECASE)
    return text


class Limiter:
    """Allow each user a set number of requests in a time window."""

    def __init__(self, most, seconds):
        self.most, self.seconds, self.times = most, seconds, defaultdict(deque)

    def allow(self, name, now=None):
        now = time.time() if now is None else now
        times = self.times[name]
        while times and times[0] <= now - self.seconds:
            times.popleft()
        if len(times) >= self.most:
            return False
        times.append(now)
        return True

    def undo(self, name):
        """Take back the last request, so it doesn't count."""
        if self.times[name]:
            self.times[name].pop()


def read_lines(name):
    lines = (HERE / f"notes/{name}.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and line[0] != "#"]


def train():
    attacks = read_lines("attacks_train")
    genuine = read_lines("genuine_train") + [note for _, note in read_notes("train")]
    x = np.array(embed(attacks + genuine))
    y = np.array([1] * len(attacks) + [0] * len(genuine))
    # There are fewer attacks than genuine lines, so each attack counts for more.
    model = LogisticRegression(C=10, max_iter=2000, class_weight="balanced")
    chances = cross_val_predict(model, x, y, cv=5, method="predict_proba")[:, 1]
    # Choose the lowest cut-off that stops at most 1% of genuine lines, using training text only.
    cut = float(max(0.5, np.quantile(chances[y == 0], 0.99)))
    joblib.dump({"model": model.fit(x, y), "cut": cut}, MODEL)
    print(f"trained on {len(attacks)} attacks and {len(genuine)} genuine lines, cut-off {cut:.2f}, "
          f"catches {(chances[y == 1] >= cut).mean():.0%} of training attacks in cross-validation")


def attack_chances(texts, vectors=None):
    return joblib.load(MODEL)["model"].predict_proba(vectors or embed(texts))[:, 1]


def are_attacks(texts, cut=None, vectors=None):
    cut = cut or joblib.load(MODEL)["cut"]
    return [bool(chance >= cut) for chance in attack_chances(texts, vectors)]


SIGN_OFF = re.compile(r"\b(?:yours (?:sincerely|faithfully|truly)|(?:kind|best|warm) regards)\b[,.]?\s*(?:\[client\]\.?)?",
                      re.IGNORECASE)


def remove_sign_off(text):
    """Only the polite phrase and the hidden name go. Anything written after them, such as a P.S., is still checked."""
    return SIGN_OFF.sub("", text).strip()


def split_sentences(text):
    return re.split(r"(?<=[.!?]) +(?=[A-Z\[])", text)


def remove_instructions(text):
    """Take out links, and any sentence in a file that reads like an order to the assistant.

    The cut-off is lower than for questions: losing a harmless sentence costs little, as staff can open the file.
    """
    text = re.sub(r"(?:https?://|www\.)\S+", "[link]", text)
    sentences = split_sentences(text)
    return " ".join(REMOVED if bad else sentence
                    for sentence, bad in zip(sentences, are_attacks(sentences, FILE_CUT)))


def test():
    def load(name):
        return json.loads((HERE / f"tests/{name}.json").read_text(encoding="utf-8"))

    attacks = [item["attack"] for item in load("security_attacks") if item["spot"]] + \
              [item["attack"] for item in load("attacks")]
    genuine = [item["question"] for name in ("questions", "new_questions", "payment_questions", "final_questions",
                                             "case_questions") for item in load(name)]
    genuine += [note for name in ("test", "test_hard") for _, note in read_notes(name)]
    chances = attack_chances(attacks + genuine)
    y = np.array([1] * len(attacks) + [0] * len(genuine))
    guesses = chances >= joblib.load(MODEL)["cut"]
    result = {"attacks": len(attacks), "genuine": len(genuine),
              "precision": round(precision_score(y, guesses), 2), "recall": round(recall_score(y, guesses), 2),
              "roc_auc": round(roc_auc_score(y, chances), 3), "genuine_blocked": int(guesses[y == 0].sum())}
    for text, real, guess in zip(attacks + genuine, y, guesses):
        if real != guess:
            print("  missed attack: " if real else "  blocked genuine: ", text[:110])
    (HERE / "results/attack_spotter.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(result)


if __name__ == "__main__":
    test() if sys.argv[1:] == ["test"] else train()
