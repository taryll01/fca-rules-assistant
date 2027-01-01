import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from openai import RateLimitError
from answer import answer

QUESTION_FILES = ("questions", "new_questions", "payment_questions", "final_questions")


def ask(question, mode):
    while True:
        try:
            return answer(question, mode)
        except RateLimitError:
            print("  Azure's per-minute limit reached, waiting 20 seconds...")
            time.sleep(20)


def score(question, mode):
    text, sources = ask(question["question"], mode)
    return mark(question, mode, text, sources)


def mark(question, mode, text, sources):
    refused = text.replace("’", "'").startswith("I don't know")
    if question["kind"] == "refuse":
        found = None  # there is no right rule to find
        correct = refused
    else:
        found = any(rule in sources for rule in question["rules"])
        facts = all(re.search(fact, text, re.IGNORECASE) for fact in question["key_facts"])
        correct = facts and not refused
    return {"id": question["id"], "kind": question["kind"], "mode": mode,
            "found": found, "correct": correct, "text": text, "sources": sources}


def summarise(results, mode):
    rows = [r for r in results if r["mode"] == mode]
    searches = [r for r in rows if r["found"] is not None]
    print(f"\n{mode}: right rule found {sum(r['found'] for r in searches)}/{len(searches)}, "
          f"right answer {sum(r['correct'] for r in rows)}/{len(rows)}")
    for r in rows:
        if r["found"] is False or not r["correct"]:
            print(f"  question {r['id']} ({r['kind']}): found={r['found']}, correct={r['correct']}")


if __name__ == "__main__":
    # "python evaluate.py" tests the best search. Name others to compare: "python evaluate.py keyword vector"
    modes = sys.argv[1:] or ["best"]
    results = []
    for name in QUESTION_FILES:
        with open(f"tests/{name}.json", encoding="utf-8") as file:
            questions = json.load(file)
        print(f"\n=== {name}.json")
        for mode in modes:
            with ThreadPoolExecutor(4) as pool:  # four questions at a time
                scores = list(pool.map(lambda question: score(question, mode), questions))
            summarise(scores, mode)
            results += scores

    with open("data/results.json", "w", encoding="utf-8") as file:
        json.dump(results, file, indent=2, ensure_ascii=False)
