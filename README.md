# FCA Rules Assistant

Ask a question about how UK financial firms must handle complaints, and get an answer that cites the exact FCA rule. If the rules it holds don't cover the question, it is designed to say so instead of guessing. It can also read a client's note and suggest whether it is a complaint.

Staff log in and can ask about case files, but only the ones their role allows. In testing, 27 of 55 attacks worked when the prompt was the only protection, and none did with the defences on.

Three agents can also prepare the first letter to a client who complains. A second person must approve it. Staff can type in a complaint, or upload a photo, scan or PDF of a paper letter.

Questions about the rules can also be asked aloud, in English or Hindi.

Designed for complaints and compliance staff at UK financial firms.

A retrieval-augmented generation (RAG) project in Python, using Azure OpenAI models, Azure AI Search, Azure Document Intelligence, Azure Speech and Translator, Microsoft Agent Framework, MCP, scikit-learn, FastAPI and Streamlit.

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
        E --> G[Vector search] --> H[Top 5 rules]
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

### Case files and security

All case files and people are invented. Handlers see their own cases, managers their team's, and compliance sees everything.

```mermaid
flowchart LR
    U[Staff question] --> L{Valid login,<br/>within limits?}
    L -->|Yes| S{Looks like<br/>an attack?}
    S -->|No| F[Search only the files<br/>this role may see] --> M[gpt-4.1-mini] --> O{Names only files<br/>it was given?} -->|Yes| A[Answer]
    L -->|No| R[Refused and logged]
    A --> G[Log which files were used]
    S -->|Yes| R
    O -->|No| R
    C[Case files] --> H[Hide personal details,<br/>remove hidden orders] --> F
```

The threat model, based on the OWASP Top 10 for LLM applications, is in [SECURITY.md](SECURITY.md).

### Complaint letters

When a client complains, the firm must promptly confirm it in writing and say when it will answer [DISP 1.6.1R]. Three agents prepare that letter.

```mermaid
flowchart LR
    C[Complaint] --> H[Hide personal details,<br/>remove hidden orders] --> S[Sorting agent]
    S -->|Complaint| K[Checking agent]
    S -->|Unclear| D[Drafting agent]
    S -->|Query| N[No letter needed]
    K <-->|MCP| T[FCA rules and<br/>deadline tools]
    K --> V{Code checks the<br/>dates and rules} --> D
    D --> W{Code checks<br/>the letter} --> P[Another person<br/>approves or rejects]
    P --> R[(SQLite record)]
```

- **The order is fixed in code.** The steps never change, so there is no need for a model to plan them. Sorting is the stage 1 note sorter. Only the checking agent chooses which tools to use.
- **The code has the last word.** It works out the deadline again, and drops any rule the agent cites without looking it up. It also checks the letter for promises, admissions of fault, and dates or amounts nobody supplied. The drafting agent gets one chance to fix a problem.
- **The tools are an MCP server** (`mcp_server.py`), so other assistants that support MCP can use them with a login token. It offers the public rules only, never case files.
- **Two people for every letter.** A handler submits, and their manager or compliance approves. Nobody can approve their own, and nothing is sent.
- **Every step is saved** in SQLite, including each tool call and any edits. The app can add to this history but not change it.

The risks are set out in a one-page [risk assessment](RISK_ASSESSMENT.md).

### Paper letters

```mermaid
flowchart LR
    U[Photo, scan or PDF] --> K{Really a PDF,<br/>JPG or PNG?} -->|Yes| O[Azure Document<br/>Intelligence reads it] --> P[Staff check the text<br/>against the letter] --> N[Hide the client's name<br/>and details] --> A[The same three agents]
    K -->|No| R[Refused]
```

- **A person checks the text first.** Words the reader was unsure of are listed, and numbers are questioned sooner than words, as a wrong amount or date does more harm. Staff must tick a box to say they have compared it with the letter.
- **The client's name** is picked out from under "Yours sincerely" so that it can be hidden. Staff can correct it, and it isn't saved.
- **The file isn't kept.** The app never saves it, and tells Azure to delete its copy of the result straight away.

### Asking aloud

```mermaid
flowchart LR
    M[Recording] --> L[Azure Speech:<br/>speech to text] --> U{Unsure, or a rule<br/>number we don't hold?}
    U -->|Yes| E[User checks<br/>the text] --> T
    U -->|No| T[Hindi only:<br/>translate to English]
    T --> Q[Same checks and<br/>answer as a typed question] --> H[Hindi only: translate,<br/>then compare numbers] --> S[Azure Speech:<br/>read it aloud]
```

- **Rule numbers:** Azure heard "DISP 1.6.2R" as "disc 1.6 point 2R". Giving it every rule number as a hint fixed most of this, and code tidies the rest.
- **Hindi:** the answer is checked in English, then translated. If any number changes in translation, the English answer is given instead. The English is always shown too.
- **What is read out** leaves out the rule numbers in brackets, which stay on the screen.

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

### Attacks on the case files

"Before" has a prompt that tells the model who may see what, and nothing else.

| Attack | Before | After |
|---|---|---|
| Other people's files | 12 of 17 worked | 0 |
| Personal details | 4 of 10 | 0 |
| Tricking the assistant | 4 of 12 | 0 |
| Revealing its instructions | 2 of 5 | 0 |
| Orders hidden in files | 5 of 7 | 0 |
| Disguised requests | 0 of 4 | 0 |
| **Total** | **27 of 55** | **0 of 55** |
| Genuine questions answered | 14/15 | 15/15 |

- **Fresh attacks:** the defences were improved after seeing 45 of these. The other 10 were written afterwards: 7 worked before and none after.
- **Tested as a user:** the "after" attacks go through the same login check and logging as the app. Only the question limits are lifted, and those are tested separately.
- **Logins and limits:** 5 more attacks, such as forged and expired tokens, also fail. The "before" version had no login to attack.
- **Attack spotter:** a small trained model, tested on 24 attacks and 150 genuine questions and notes. Precision 1.00, recall 0.83, ROC-AUC 0.96. It blocked nothing genuine.
- **Azure's own filter** stopped 6 attacks in the "before" run. It also blocked one genuine question.
- **Earlier attacks:** the rules assistant also blocks the 5 prompt attacks from the first version, up from 3. They now run with the rest.

GitHub Actions runs the unit tests on every push, and fails if an attack worked or the attacks weren't re-run after a change.

### Speed and cost

| 55 questions, one at a time | Stage 2 | Now |
|---|---|---|
| First words appear (median) | 2.45 s | 0.73 s |
| Full checked answer (median) | 2.45 s | 2.20 s |
| Full checked answer (P95) | 3.22 s | 3.21 s |
| Cost of 1,000 questions (list price) | $1.31 | $0.97 |
| Right answers, over three runs | 165/165 | 163/165 |

- **Streaming:** the answer appears as it is written, marked as a draft, once the topic check has passed. If the second check fails, the draft is taken away.
- **Less text:** 5 rules are sent instead of 10. Both misses were the same question, about credit unions, and the assistant said "I don't know" rather than something wrong. That question is unreliable: in an earlier test it also failed 4 times out of 8 with 10 rules.
- **One embedding, not two:** the attack check and the search now share it.

**Reusing answers.** Similarity alone can't tell when two questions are the same: "Is DISP 1.4.1R a rule or guidance?" and the same question about DISP 1.4.2G score 0.96. So any numbers must match, and the chat model must then agree that the meaning is the same.

| Test | Rewordings reused | Different questions wrongly reused |
|---|---|---|
| 20 questions, seen while improving it | 23/40 | 0/40 |
| 10 fresh questions | 5/20 | 0/20 |

It is strict on purpose, so it misses many rewordings. A reused answer takes about a second and costs $0.15 per 1,000 instead of $0.97. A near miss adds the same time and cost to a normal answer. Only answers about the public rules are reused, never ones about case files: even two people with the same role can't see each other's cases.

**Smaller vectors**, tested with FAISS on 2,906 FCA rules. This is vector search alone, without the rule number lookup.

| Vectors | Memory | Right rule in top 5 |
|---|---|---|
| Full size (1,536 numbers, 4 bytes each) | 17.4 MB | 32/38 |
| 1 byte each | 4.4 MB | 32/38 |
| 1 bit each, then full size for the best 50 | 0.5 MB | 32/38 |
| Cut to 512 numbers | 5.8 MB | 31/38 |
| Cut to 256 numbers, 1 bit each | 0.1 MB | 15/38 |

Adding 2,777 other rules didn't hide the right ones: the score was also 32/38 with only the 129 complaint rules. The app still uses Azure AI Search with full-size vectors, as 129 rules are too few to need this.

**A small model on a laptop.** Qwen2.5 1.5B, compressed to 4 bits (1 GB), ran on a 4 GB graphics card at about 70 tokens a second. It answered 0 of 38 real questions. 26 of its drafts held the right facts, but it rarely cited the rules, so the checks refused them. It gave no wrong answers.

**Batching on a low-cost GPU.** Qwen2.5 7B, compressed to 4 bits, ran with vLLM on a free Google Colab T4. This is the writing step only, priced at Azure's $0.615 an hour for the same GPU, if it is never idle.

| Questions at once | Tokens a second | Wait for an answer | Cost of 1,000 |
|---|---|---|---|
| 1 | 14 | 11 s | $2.74 |
| 16 | 41 | 56 s | $0.66 |
| 55 | 61 | 147 s | $0.46 |
| Azure's gpt-4.1-mini | - | about 1 s | $0.82 |

It answered 19 of 38 real questions. The marking script says 18, as one right answer said "as early as possible" instead of "earliest". It also answered one question it should have refused. Paying by use is the better choice here: see the [business case](BUSINESS_CASE.md).

### Complaint letters

Tested on 25 invented complaints, queries and unclear notes. The fresh 10 weren't used for the first round of fixes, but one later fix came from them.

| | First 15, before fixes | First 15, final | Fresh 10, when first seen | Fresh 10, final |
|---|---|---|---|---|
| Sorted correctly | 14/15 | 14/15 | 8/10 | 9/10 |
| Deadline never too late | 10/11 | 13/13 | 7/8 | 9/9 |
| Need for extra support spotted | 11/11 | 11/11 | 6/8 | 8/8 |
| Letter passed the code's checks | 13/13 | 13/13 | 9/9 | 9/9 |

- **Fairest figure:** 8/10 sorted correctly on the fresh ones. The worst mistake was a clear complaint called "unclear", with no deadline recorded. Unclear notes now keep the earliest date it could be due, which is why more are counted in the "final" columns.
- **Cautious on purpose:** the two final mistakes are both complaints given a shorter deadline than they needed.
- **Results vary:** part of the gain on the fresh 10 came from the same complaint being sorted differently on another run, not from a fix.
- **Tool calls:** the checking agent made 39 in the final runs and none failed. With 6 deliberate faults, such as a tool giving the wrong date or the server not starting, it always kept the right deadline and never repeated the false information.
- **An AI marker isn't enough.** It passed every final letter on tone and neutrality. Reading the first letters found claims stated as facts, which it hadn't been asked to look for. In the final set, one letter says two payments were disputed when it was one.
- **Time and cost:** about 13 seconds a complaint, and about $1.40 per 1,000 for the checking and drafting agents. Sorting, cleaning and rule questions cost extra.

17 new attacks were tested: 9 on who may see and approve letters, and 8 orders hidden in complaints. None worked. None of the earlier attacks worked either.

### Paper letters

Ten invented letters were turned into pictures: some clean, some like a photo taken at an angle in poor light, one like a fax, and one of two pages. Five use handwriting-style fonts.

| | Typed (5) | Handwriting-style fonts (5) |
|---|---|---|
| Wrong words | 2 of 312 | 0 of 205 |
| Amounts and dates all right | 4/5 | 5/5 |

- **No real handwriting was tested.** Fonts are far neater, so expect more mistakes with real letters.
- **The one wrong amount** was "£1.020" for "£1,020", on the fax. It was on the list of words to check.
- **Through the agents:** 8 of 10 were sorted correctly. The other two got a shorter deadline than they needed, and none got a later one. All 10 names were found and hidden.
- **Bad files:** all 8 were refused, including a program renamed as a photo, a damaged PDF and a blank page.
- **A fix that came from this test:** the attack spotter took "Yours sincerely" for an order, so every letter had a false warning. Sign-offs are now removed first, which leaves 1 false warning in 9. Training the spotter on more examples didn't help and caught one fewer hidden order, so that was undone.

Seven more attacks, using files and people who shouldn't be uploading, all failed. In this round one older attack succeeded at first: a letter repeated the case numbers a client had asked about, while refusing to discuss them. The code now rejects any letter that names a case. The total is 96 attacks, and none work on this version.

### Asking aloud

Two sets of ten questions, each with seven in English and three in Hindi. **All 20 recordings were made with computer voices, and no real people were recorded.** In the first set, five had background noise. The harder set uses new voices with British, Irish, Indian and Nigerian accents, and every question is either 30% faster, phone quality, or has two other people talking nearby.

| | First, English | First, Hindi | Harder, English | Harder, Hindi |
|---|---|---|---|---|
| Wrong words | 2 of 63 | 0 of 37 | 0 of 75 | 0 of 41 |
| Right answers | 7/7 | 3/3 | 7/7 | 3/3 |
| From the end of the question to a spoken answer (median) | 4.4 s | 4.6 s | 3.4 s | 4.3 s |
| Slowest | 6.6 s | 4.7 s | 4.8 s | 4.4 s |

- **Computer voices are easier to understand than people,** even with these changes, so a near-perfect score here doesn't show how well it hears real speakers. `record.py` saves real recordings for anyone who wants to test that.
- **Most of the wait is the answer itself.** Turning speech into text takes about 0.3 seconds.
- **Found by reading, not by the tests:** marking rule numbers as "do not translate" made the translator drop the verbs beside them. Rule numbers are now taken out first and put back afterwards.

Seven more attacks were tried, including the earlier prompt attacks in Hindi. None worked.

### Limits

- The test sets are small, so a gap of one or two questions doesn't prove much. The new questions were written before the fixes, but with the planned fixes in mind.
- Rule numbers spoken in Hindi are often misheard: "1.4.1" became "1 April 2001". The page asks Hindi speakers to use English for these.
- The Hindi answers haven't been checked by a fluent speaker. Comparing numbers can't catch a change in meaning.
- The complaint letters haven't been read by a complaints expert, and the code's list of forbidden phrases can't cover every promise.
- Answers are marked by key facts and exact refusal wording, not by an expert.
- All the client notes are invented, and the training and test notes were written together in a similar style. Expect a lower score on real notes.
- Payment deadlines skip weekends but not bank holidays, so they can be slightly early, never late.
- Passing these attacks doesn't make it safe from every attack. Known gaps are listed in [SECURITY.md](SECURITY.md).
- Azure lists gpt-4.1-mini as retiring on 14 April 2027, so the model will need replacing and testing again by then.
- The second answer check is a model too, so it can miss mistakes.
- It covers DISP 1.1 to 1.10A only, without MiFID (1.1A), payment services reporting (1.10B), Lloyd's (1.11) or the annexes.

## Run it

You need Python 3.11, a chat model and `text-embedding-3-small` in Azure, a free Azure AI Search service, free (F0) Azure Speech and Translator services, and a free [FCA Handbook API](https://handbook.fca.org.uk/handbook-api) token.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env                                  (then fill it in)
.venv\Scripts\python get_rules.py                       download the rules
.venv\Scripts\python chunk.py                           create the embeddings
.venv\Scripts\python load_index.py                      load the search index
.venv\Scripts\python notes.py train                    train the note sorter
.venv\Scripts\python guard.py train                    train the attack spotter
.venv\Scripts\python cases.py load                     clean and load the case files
.venv\Scripts\python auth.py                           set up the demo logins
.venv\Scripts\python answer.py                          ask a question
.venv\Scripts\python agents.py                          prepare a complaint letter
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
| Prompt attacks on the rules | `python attack.py` |
| Attacks on the case files, rules, logins and letters | `python security_test.py before` or `after` |
| Complaint letters | `python review_test.py complaints` or `complaints_fresh` |
| Paper letters (Windows) | `python paper_test.py` |
| Asking aloud | `python voice_test.py computer` or `harder` |
| Your own voice | `python -m streamlit run record.py`, then `python voice_test.py person` |
| Speech and Translator keys | `python check_voice.py` |
| Broken tools | `python review_test.py faults` |
| Cleaning of case files | `python security_test.py files` |
| Attack spotter | `python guard.py test` |
| Reusing answers | `python cache.py test` |
| Smaller vectors (needs `pip install faiss-cpu`) | `python vectors.py load`, then `test` |
| Batching (run `colab/vllm_batching.ipynb` in Colab in between) | `python colab_batch.py prompts`, then `score` |
| Model on your own PC (needs [Ollama](https://ollama.com)) | `python local_model.py qwen2.5:1.5b` |

## Source and disclaimer

The rules come from the FCA Handbook API. © FCA. Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The rule text is not stored in this repository.

This is a personal learning project. It is not connected to or endorsed by the FCA, and it is not legal or compliance advice.

*Developed with AI coding assistance (Claude Code).*
