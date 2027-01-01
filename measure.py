"""Measure accuracy, speed and cost.

  python measure.py accuracy NAME [REPEATS]   four questions at a time, so it is quick but not for timing
  python measure.py speed NAME                one question at a time, so the timings are fair
  python measure.py ranking                   how near the top is the right rule, for each kind of search?
  python measure.py checker                   does the answer check catch wrong answers and pass right ones?

The first two save a summary to results/NAME_accuracy.json or results/NAME_speed.json.
"""
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import RateLimitError

from answer import RULES_SENT, find_unsupported, run
from evaluate import QUESTION_FILES, mark
from guard import are_attacks, hide_personal
from notes import embed
from search import search

# US dollars per million tokens for gpt-4.1-mini (list price, without the cached-input discount).
# The embedding for each question costs under a thousandth of this, so it is left out.
INPUT_PRICE, OUTPUT_PRICE = 0.40, 1.60


def cost(tokens):
    return (tokens["input"] * INPUT_PRICE + tokens["output"] * OUTPUT_PRICE) / 1_000_000


def percentile(values, percent):
    """The nearest-rank percentile: P95 is the time that 95% of questions beat or match."""
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * percent // 100) - 1)]


def patiently(action, *args):
    while True:
        try:
            return action(*args)
        except RateLimitError as error:
            time.sleep(float(error.response.headers.get("retry-after", 20)))


def measure(job):
    name, question = job
    start = time.perf_counter()
    text = hide_personal(question["question"])
    vector = patiently(embed, [text])[0]
    patiently(are_attacks, [text], None, [vector])  # every user waits for this first
    spotted = time.perf_counter() - start
    result = patiently(run, text, "best", RULES_SENT, vector, lambda draft: None)
    result["seconds"] = {"attack_check": spotted, **result["seconds"]}
    for step in ("first_text", "total"):
        result["seconds"][step] += spotted
    return {"file": name, **mark(question, "best", result["text"], result["sources"]),
            **{key: result[key] for key in ("topic", "draft", "unsupported", "seconds", "tokens")}}


def summarise(rows):
    summary = {"accuracy": {}, "seconds": {}}
    for name in QUESTION_FILES:
        group = [row for row in rows if row["file"] == name]
        summary["accuracy"][name] = f"{sum(row['correct'] for row in group)}/{len(group)}"
    for step in rows[0]["seconds"]:
        times = [row["seconds"][step] for row in rows]
        summary["seconds"][step] = {"median": round(statistics.median(times), 2), "p95": round(percentile(times, 95), 2)}
    summary["tokens_per_question"] = round(statistics.mean(sum(row["tokens"].values()) for row in rows))
    summary["usd_per_1000_questions"] = round(1000 * statistics.mean(cost(row["tokens"]) for row in rows), 2)
    return summary


def test_checker():
    """Each test has a right answer and a changed copy. The check should pass one and stop the other."""
    rules = {item["rule"]: item for item in json.loads(Path("data/chunks.json").read_text(encoding="utf-8"))}
    tests = json.loads(Path("tests/wrong_answers.json").read_text(encoding="utf-8"))
    jobs = [(test, kind) for test in tests for kind in ("right", "wrong")]

    def stopped(job):
        test, kind = job
        return bool(patiently(find_unsupported, test[kind], [rules[rule] for rule in test["rules"]])[0])

    with ThreadPoolExecutor(4) as pool:
        results = list(zip(jobs, pool.map(stopped, jobs)))
    for (test, kind), was_stopped in results:
        if was_stopped != (kind == "wrong"):
            print(f"  mistake on {test['id']} ({kind}): {test[kind]}")
    print("wrong answers caught:", sum(s for (_, kind), s in results if kind == "wrong"), "of", len(tests))
    print("right answers stopped:", sum(s for (_, kind), s in results if kind == "right"), "of", len(tests))


def reciprocal_rank(found, right_rules):
    """1 if the first rule found is right, 1/2 if the second is, and so on. 0 if none are."""
    return next((1 / place for place, rule in enumerate(found, 1) if rule in right_rules), 0)


def test_ranking():
    """Needs no chat model. MRR is the average reciprocal rank; 1.0 means the right rule always came first."""
    questions = [q for name in QUESTION_FILES
                 for q in json.loads(Path(f"tests/{name}.json").read_text(encoding="utf-8")) if q["rules"]]
    table = {}
    for mode in ("keyword", "vector", "hybrid", "best"):
        with ThreadPoolExecutor(4) as pool:
            found = pool.map(lambda q: [item["rule"] for item in patiently(search, q["question"], mode)], questions)
            ranks = [reciprocal_rank(rules, q["rules"]) for rules, q in zip(found, questions)]
        table[mode] = {"questions": len(ranks), "mrr": round(statistics.mean(ranks), 2),
                       **{f"top_{n}": sum(rank >= 1 / n for rank in ranks) for n in (1, 3, 5, 10)}}
        print(mode.ljust(8), table[mode])
    Path("results").mkdir(exist_ok=True)
    Path("results/ranking.json").write_text(json.dumps(table, indent=2), encoding="utf-8")


def main():
    action = sys.argv[1]
    if action == "ranking":
        return test_ranking()
    if action == "checker":
        return test_checker()
    name = sys.argv[2]
    repeats = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    jobs = [(file, question) for file in QUESTION_FILES
            for question in json.loads(Path(f"tests/{file}.json").read_text(encoding="utf-8"))] * repeats
    with ThreadPoolExecutor(1 if action == "speed" else 4) as pool:
        rows = list(pool.map(measure, jobs))
    for row in rows:
        if not row["correct"]:
            print(f"  wrong: {row['id']} topic={row['topic']} unsupported={row['unsupported']}\n    {row['draft'][:300]}")
    summary = summarise(rows)
    if action != "speed":
        del summary["seconds"]  # not fair when questions run side by side
    Path("results").mkdir(exist_ok=True)
    Path(f"results/{name}_{action}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    Path(f"data/{name}_{action}_answers.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
