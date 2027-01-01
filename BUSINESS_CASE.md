# Business case: what would it cost to run?

**Recommendation:** pay for the model by use on Azure. Running our own GPU only looks cheaper above roughly 550,000 questions a month, and the model we tested on a low-cost GPU answered only about half the questions.

## Who it helps

Complaints and compliance staff who need to find the right FCA rule, check whether a client's note is a complaint, or look up a case they are allowed to see. It suggests; a person decides.

## Cost of 1,000 questions

| Version | Cost | First words | Right answers |
|---|---|---|---|
| Stage 2 | $1.31 | 2.45 s | 165/165 |
| **Now** | **$0.97** | **0.73 s** | **163/165** |
| Reused answer | $0.15 | about 1 s | same as the saved answer |

About $0.82 of the $0.97 is for writing the answer. The rest is for the second check.

## Monthly cost

| Questions a month | Model | Azure AI Search (Basic) | Total |
|---|---|---|---|
| 1,000 | $1 | $74 | $75 |
| 10,000 | $10 | $74 | $84 |
| 100,000 | $97 | $74 | $171 |

At these sizes the search service costs more than the model until about 76,000 questions a month. This project uses the free search tier, which has no service guarantee. Hosting, support and staff time are left out.

## Our own GPU instead?

Writing step only, with Qwen2.5 7B compressed to 4 bits on an NVIDIA T4, run with vLLM on free Google Colab. Costs use Azure's UK South price for the same GPU, $0.615 an hour, and assume it is never idle.

| Questions at once | Wait for an answer | Cost of 1,000 | Tokens a second |
|---|---|---|---|
| 1 | 11 s | $2.74 | 14 |
| 4 | 20 s | $1.13 | 25 |
| 16 | 56 s | $0.66 | 41 |
| 55 | 147 s | $0.46 | 61 |
| Azure's gpt-4.1-mini | about 1 s | $0.82 | - |

- **Batching works:** the cost fell by 83%, but each person waits for the whole batch.
- **Idle time is the real cost:** a GPU left on costs about $449 a month, however few questions are asked.
- **Quality:** it answered 19 of 38 real questions, and answered one it should have refused. Azure's model answered at least 37 of the same 38 in each of three runs.

A bigger GPU and model would do better, but an A100 in the same region costs $4.59 an hour, about $3,350 a month.

## Risks

- **The model retires:** Azure lists gpt-4.1-mini as ending on 14 April 2027. The tests here make it quick to check a replacement.
- **Small tests:** 55 questions, marked by key facts. Real staff questions will be harder.
- **Not measured:** time saved for staff, so no savings are claimed. A short trial with real users would be the next step.

*Prices are US list prices checked on 1 January 2027: gpt-4.1-mini at $0.40 per million tokens in and $1.60 out, and Azure's public price list for the GPU and search. A month is 730 hours.*
