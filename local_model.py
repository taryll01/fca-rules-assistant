"""Answer the test questions with a small model on this PC, to compare it with the one on Azure.

  ollama pull qwen2.5:1.5b
  python local_model.py qwen2.5:1.5b

The search still uses Azure. The prompts, rules and answer checks are the same as in the app.
"""
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openai import OpenAI

import answer
from evaluate import QUESTION_FILES, mark
from measure import patiently, percentile
from notes import embed

HERE = Path(__file__).parent


class LocalModel:
    """Takes the same requests as Azure's model and passes them to Ollama."""

    def __init__(self):
        self.client = OpenAI(base_url="http://localhost:11434/v1", api_key="not-needed", timeout=300)
        self.responses = self
        self.written, self.seconds = 0, 0.0

    def create(self, model, instructions, input, text, temperature):
        start = time.perf_counter()
        reply = self.client.chat.completions.create(
            model=model, temperature=temperature, max_tokens=700,
            messages=[{"role": "system", "content": instructions}, {"role": "user", "content": input}],
            response_format={"type": "json_schema", "json_schema": {"name": text["format"]["name"], "strict": True,
                                                                    "schema": text["format"]["schema"]}})
        self.seconds += time.perf_counter() - start
        self.written += reply.usage.completion_tokens
        return SimpleNamespace(output_text=reply.choices[0].message.content, usage=SimpleNamespace(
            input_tokens=reply.usage.prompt_tokens, output_tokens=reply.usage.completion_tokens))


def main(name):
    questions = [q for file in QUESTION_FILES
                 for q in json.loads((HERE / f"tests/{file}.json").read_text(encoding="utf-8"))]
    vectors = patiently(embed, [q["question"] for q in questions])
    local, rows, wrongly_answered, broken = LocalModel(), [], 0, 0
    with patch.object(answer, "ai", local), patch.dict(os.environ, {"CHAT_MODEL": name}):
        answer.run(questions[0]["question"], vector=vectors[0])  # the first one also loads the model, so don't time it
        local.seconds = local.written = 0
        for question, vector in zip(questions, vectors):
            try:
                result = answer.run(question["question"], vector=vector)
            except json.JSONDecodeError:  # cut off at the longest answer allowed
                broken += 1
                continue
            row = mark(question, "best", result["text"], result["sources"])
            wrongly_answered += not row["correct"] and result["text"] != answer.REFUSAL
            rows.append({**row, "draft": result["draft"], "topic": result["topic"],
                         "seconds": result["seconds"]["total"]})
    times = [row["seconds"] for row in rows]
    # A model that refuses everything gets every "refuse" question right, so count the two kinds apart.
    real = [q for q in questions if q["kind"] != "refuse"]
    facts = {q["id"]: q["key_facts"] for q in real}
    answered = [row for row in rows if row["kind"] != "refuse"]
    right_drafts = sum(all(re.search(fact, row["draft"], re.IGNORECASE) for fact in facts[row["id"]]) for row in answered)
    refused = [row["correct"] for row in rows if row["kind"] == "refuse"]
    summary = {"model": name,
               "real_questions_answered": f"{sum(row['correct'] for row in answered)}/{len(real)}",
               "drafts_with_the_right_facts": f"{right_drafts}/{len(real)}",
               "rightly_refused": f"{sum(refused)}/{len(questions) - len(real)}",
               "gave_a_wrong_answer": wrongly_answered, "unreadable_replies": broken,
               "seconds_median": round(statistics.median(times), 2), "seconds_p95": round(percentile(times, 95), 2),
               "tokens_per_second": round(local.written / local.seconds, 1)}
    (HERE / "data/local_answers.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    (HERE / "results/local_model.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main(sys.argv[1])
