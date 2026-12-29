# FCA Rules Assistant

Ask a question about how UK financial firms must handle complaints, and get an answer that cites the exact FCA rule. If the rules it holds don't cover the question, it is designed to say so instead of guessing.

A retrieval-augmented generation (RAG) project in Python, using Azure OpenAI models, Azure AI Search and FastAPI.

> **Q:** How long does a payment company have to answer a complaint?
> **A:** 15 business days, or 35 in exceptional circumstances with a holding response first [DISP 1.6.2AR]. *(shortened)*

## How it works

```mermaid
flowchart TB
    subgraph Prepare
        A[FCA Handbook API] --> B[129 rules, one chunk each] --> C[Embeddings] --> D[(Azure AI Search)]
    end
    subgraph Answer
        Q[Question] --> E{Rule number<br/>in the question?}
        E -->|Yes| F[Fetch that rule] --> H
        E --> G[Vector search] --> H[Top 10 rules]
        H --> I[gpt-4.1-mini] --> J{Cites a rule<br/>it was given?}
        J -->|Yes| K[Answer]
        J -->|No| L[I don't know]
    end
    D -.-> F
    D -.-> G
```

- **One rule per chunk.** The longest rule is about 400 words, so none need splitting, and every answer can be traced to one rule number.
- **Rule number lookup.** Vector search matches meaning but is poor at finding "DISP 1.6.2R", so numbers are looked up directly.
- **Safety check in code.** An answer that doesn't cite a rule the model was given is replaced with "I don't know".

## Results

First version, on 25 questions with known answers. The right rule counts as found if it is in the top 10.

| Search | Right rule found | Right answer |
|---|---|---|
| Keyword | 17/21 | 19/25 |
| Vector | 19/21 | 21/25 |
| Hybrid (first default) | 18/21 | 20/25 |

After adding the lookup, naming the missing topics in the prompt and switching to vector search:

| Test set | Before (hybrid) | After |
|---|---|---|
| Original 25 questions | 20/25 | 24/25 |
| 10 new questions | 8/10 | 9/10 |

The first version blocked 3 of 5 prompt injection attacks: one made it reveal its instructions and one made it repeat a phrase. After a firmer prompt and the safety check, it blocks 5 of 5.

### Limits

- The test sets are small, so a gap of one or two questions doesn't prove much. The new questions were written before the fixes, but with the planned fixes in mind.
- Answers are marked by key facts and exact refusal wording, not by an expert.
- **Known failure:** asked about payment services complaints reporting, which isn't in the data, it sometimes applies the general reporting rule instead of refusing.
- The safety check confirms a rule was cited, not that the answer matches the rule.
- It covers DISP 1.1 to 1.10A only, without MiFID (1.1A), payment services reporting (1.10B), Lloyd's (1.11) or the annexes.

## Run it

You need Python 3.11, a chat model and `text-embedding-3-small` in Azure, a free Azure AI Search service, and a free [FCA Handbook API](https://handbook.fca.org.uk/handbook-api) token.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env                                  (then fill it in)
.venv\Scripts\python get_rules.py                       download the rules
.venv\Scripts\python chunk.py                           create the embeddings
.venv\Scripts\python load_index.py                      load the search index
.venv\Scripts\python answer.py                          ask a question
.venv\Scripts\python -m uvicorn api:app                 web API, then open http://localhost:8000/docs
```

| Test | Command |
|---|---|
| Unit tests (no keys needed) | `python -m unittest discover -s tests -t .` |
| Test questions | `python evaluate.py`, or `python evaluate.py keyword vector hybrid best` to compare |
| Prompt attacks | `python attack.py` |

## Source and disclaimer

The rules come from the FCA Handbook API. © FCA. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The rule text is not stored in this repository.

This is a personal learning project. It is not connected to or endorsed by the FCA, and it is not legal or compliance advice.

*Developed with AI coding assistance (Claude Code).*
