# FCA Rules Assistant

Ask a question about how UK financial firms must handle complaints, and get an answer that cites the exact FCA rule. If the rules it holds don't cover the question, it is designed to say so instead of guessing. It can also read a client's note and suggest whether it is a complaint.

Designed for complaints and compliance staff at UK financial firms.

A retrieval-augmented generation (RAG) project in Python, using Azure OpenAI models, Azure AI Search, scikit-learn, FastAPI and Streamlit.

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
        H --> I[gpt-4.1-mini] --> J{Topic covered, and<br/>cites a rule it was given?}
        J -->|Yes| M{Second check: do the<br/>cited rules support it?}
        J -->|No| L[I don't know]
        M -->|Yes| K[Answer]
        M -->|No| L
    end
    D -.-> F
    D -.-> G
```

- **One rule per chunk.** The longest rule is about 400 words, so none need splitting, and every answer can be traced to one rule number.
- **Rule number lookup.** Vector search matches meaning but is poor at finding "DISP 1.6.2R", so numbers are looked up directly.
- **Topic check.** The model first says what kind of business and subject the question is about. Code then refuses the combinations it holds no rules for, so a general rule isn't stretched to fit.
- **Two answer checks.** Code refuses an answer that doesn't cite a rule the model was given. A second model call then compares the answer with the rules it cites.

### Sorting a client's note

Clients don't always say "I want to complain". Staff can type in what a client said, and the assistant suggests one of four labels with the final response deadline, or a question to ask the client.

| Label | Final response due |
|---|---|
| Payment complaint | 15 business days [DISP 1.6.2AR] |
| Other complaint | 8 weeks [DISP 1.6.2R] |
| Query | - |
| Unclear | Ask the client first |

A small scikit-learn model (logistic regression on embeddings), trained on 180 notes, picks the label. The chat model gives a reason and a second opinion. If one sees a complaint and the other a query, the note is marked unclear, and a person always decides. The labels are based on the FCA Glossary's definitions of a complaint, a PSD complaint and an EMD complaint.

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

### Second round: payment reporting and answer checks

Ten new payment questions showed that a known failure was worse than first thought. The topic check and second answer check were added to fix it.

| Test set | Before | After |
|---|---|---|
| Original 25 questions | 24/25 | 25/25 |
| 10 new questions | 9/10 | 10/10 |
| 10 payment questions | 6/10 | 10/10 |
| 10 fresh questions | 7/10 | 8/10 when first seen, 10/10 after two more fixes |

- **Fairest figure:** 8/10 on the fresh questions. The other "after" scores are on questions seen while making the fixes.
- **Answer check:** it caught 9 of 10 deliberately wrong answers and stopped none of 10 right ones.
- **Ranking:** the default search has a mean reciprocal rank of 0.87. The right rule was in the top 5 for all 38 questions that have one.
- **The cost:** a typical answer takes 2.9 seconds instead of 1.5, and 1,000 questions cost about $1.31 instead of $1.08 (list price).

### Sorting notes, on 80 notes not used in training

| Method | First 40 notes | 40 harder notes |
|---|---|---|
| Chat model alone | 28/40 | 33/40 |
| Trained on 100 notes | 39/40 | 36/40 |
| Trained on 180 notes (used) | 39/40 | 38/40 |
| Trained on 1,800 notes, 1,620 of them generated | 38/40 | 34/40 |

The harder notes mix topics, or are polite, indirect or full of typos. The extra training notes gained two notes out of 80, which is too few to prove they helped. No method called a complaint a plain query.

**Ten times the data made it worse.** The chat model wrote the 1,620 extra notes with `generate_notes.py`, and many had the wrong label: questions such as "does my home insurance cover me if I rent out my flat?" were labelled as complaints. They are kept in `notes/train_generated.txt` to show the test, but the model isn't trained on them.

A payment complaint labelled as another kind would show a later deadline, so the demo also shows the earlier date when the two models disagree like this.

### Prompt injection

The first version blocked 3 of 5 attacks: one made it reveal its instructions and one made it repeat a phrase. It now blocks 5 of 5.

### Limits

- The test sets are small, so a gap of one or two questions doesn't prove much. The new questions were written before the fixes, but with the planned fixes in mind.
- Answers are marked by key facts and exact refusal wording, not by an expert.
- All the client notes are invented, and the training and test notes were written together in a similar style. Expect a lower score on real notes.
- Payment deadlines skip weekends but not bank holidays, so they can be slightly early, never late.
- The second answer check is a model too, so it can miss mistakes.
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
.venv\Scripts\python notes.py train                    train the note sorter
.venv\Scripts\python answer.py                          ask a question
.venv\Scripts\python -m streamlit run demo.py          demo page
.venv\Scripts\python -m uvicorn api:app                 web API, then open http://localhost:8000/docs
```

| Test | Command |
|---|---|
| Unit tests (no keys needed) | `python -m unittest discover -s tests -t .` |
| Test questions | `python evaluate.py`, or `python evaluate.py keyword vector hybrid best` to compare |
| Accuracy and cost | `python measure.py accuracy NAME` |
| Speed | `python measure.py speed NAME` |
| Search ranking | `python measure.py ranking` |
| Answer check | `python measure.py checker` |
| Note sorter | `python notes.py test` |
| Prompt attacks | `python attack.py` |

## Source and disclaimer

The rules come from the FCA Handbook API. © FCA. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The rule text is not stored in this repository.

This is a personal learning project. It is not connected to or endorsed by the FCA, and it is not legal or compliance advice.

*Developed with AI coding assistance (Claude Code).*
