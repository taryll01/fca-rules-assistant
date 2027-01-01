"""Compare answering questions one by one and in batches, with vLLM on a free Google Colab GPU.

  python colab_batch.py prompts       save the 55 questions, with their rules, to data/colab_prompts.json
  (run colab/vllm_batching.ipynb in Colab, then put colab_results.json in the data folder)
  python colab_batch.py score         mark the answers with the same checks as the app
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import answer
from evaluate import QUESTION_FILES, mark
from measure import patiently
from notes import embed

HERE = Path(__file__).parent
PROMPTS, RESULTS = HERE / "data/colab_prompts.json", HERE / "data/colab_results.json"


def read_questions():
    return [q for file in QUESTION_FILES for q in json.loads((HERE / f"tests/{file}.json").read_text(encoding="utf-8"))]


def save_prompts():
    """Record exactly what the app would send to the model, without sending it."""
    questions, saved = read_questions(), []
    vectors = patiently(embed, [q["question"] for q in questions])

    def record(**request):
        saved.append({"system": request["instructions"], "user": request["input"]})
        reply = {"business": "other", "subject": "unrelated", "answer": ""}
        return SimpleNamespace(output_text=json.dumps(reply), usage=SimpleNamespace(input_tokens=0, output_tokens=0))

    with patch.object(answer, "ai", SimpleNamespace(responses=SimpleNamespace(create=record))):
        for question, vector in zip(questions, vectors):
            sources = answer.run(question["question"], vector=vector)["sources"]
            saved[-1].update(id=question["id"], sources=sources)
    PROMPTS.write_text(json.dumps({"schema": answer.ANSWER_FORMAT["format"]["schema"], "prompts": saved},
                                  ensure_ascii=False), encoding="utf-8")
    print(len(saved), "prompts saved to", PROMPTS)


def score():
    """The first check is the app's code. The second is the chat model on Azure, as in the app."""
    results = json.loads(RESULTS.read_text(encoding="utf-8"))
    prompts = json.loads(PROMPTS.read_text(encoding="utf-8"))["prompts"]
    rules = {rule["rule"]: rule for rule in json.loads((HERE / "data/chunks.json").read_text(encoding="utf-8"))}

    def check(job):
        question, prompt, text = job
        try:
            reply = json.loads(text)
        except json.JSONDecodeError:
            return {**mark(question, "best", answer.REFUSAL, prompt["sources"]), "unreadable": True}
        final = answer.REFUSAL
        if answer.is_covered(reply["business"], reply["subject"]):
            final = answer.check(reply["answer"], prompt["sources"])
        if final != answer.REFUSAL:
            found = [rules[name] for name in prompt["sources"]]
            final = answer.REFUSAL if patiently(answer.find_unsupported, final, found)[0] else final
        return {**mark(question, "best", final, prompt["sources"]), "unreadable": False}

    with ThreadPoolExecutor(2) as pool:
        rows = list(pool.map(check, zip(read_questions(), prompts, results["answers"])))
    real = [row for row in rows if row["kind"] != "refuse"]
    refuse = [row for row in rows if row["kind"] == "refuse"]
    summary = {key: value for key, value in results.items() if key != "answers"}
    summary.update(real_questions_answered=f"{sum(row['correct'] for row in real)}/{len(real)}",
                   rightly_refused=f"{sum(row['correct'] for row in refuse)}/{len(refuse)}",
                   gave_a_wrong_answer=sum(not row["correct"] and row["text"] != answer.REFUSAL for row in rows),
                   unreadable_replies=sum(row["unreadable"] for row in rows))
    (HERE / "results/vllm.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    {"prompts": save_prompts, "score": score}[sys.argv[1]]()
