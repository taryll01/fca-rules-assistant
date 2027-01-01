# Risk assessment: complaint letter agents

One page, written for this project's stage 4. All the complaints are invented. A real firm would need its own assessment, including one for data protection, before using anything like this.

**What it does:** three agents sort a complaint, look up the FCA rules and draft the first letter to the client, which says the complaint was received and when to expect an answer.

**What it must never do:** decide whether a complaint is right, offer money, or send anything.

**Who is affected:** clients, some of them vulnerable, and the staff who rely on the drafts.

| Risk | How bad | Control | What is left |
|---|---|---|---|
| A wrong deadline | High: a missed FCA time limit | Code works out every date. When unsure, it uses the earlier one | Never too late on 19 test complaints and 3 unclear notes, but too early on 2. Bank holidays aren't counted, which also makes dates early |
| A complaint treated as a query, so no letter is sent | High | Two models must agree, otherwise staff ask the client | Didn't happen in 19 test complaints, which is too few to rule it out. Nobody has to approve a query |
| The letter gets the client's story wrong | Medium: upsets the client | A manager or compliance reads each letter beside the client's own words | **It happens.** One letter said two payments were disputed when it was one, and the AI marker missed it |
| A paper letter is misread | High if it is an amount or date | Staff must compare the text with the letter. Doubtful words, and numbers especially, are listed | One of 10 test letters had a wrong amount, which was listed. Real handwriting wasn't tested, and a ticked box doesn't prove anyone looked |
| The letter promises money or admits fault | High | Told not to, and code looks for such wording | The wording check is a simple list, so a new phrase can get past it |
| Approving without reading | High: it defeats every other control | A second person must approve, warnings are shown first, and edits are recorded | Code can't make someone read. A firm should check a sample of approved letters |
| A vulnerable client is missed | High | The checking agent flags illness, a death, money trouble or distress | Right on all 19 complaints it checked, but on obvious wording only |
| Orders hidden in a complaint | Medium | Removed before the agents see it. The drafting agent has no tools | None of 8 worked. Cleaning also removes some harmless sentences, so the original is always shown |
| Personal details reach the model | Medium | Numbers and contact details are hidden first | Names in the text aren't hidden |
| A tool or Azure fails | Low | The run stops, keeps the deadline and asks a person to write the letter | Tested with 6 deliberate faults |

**Responsibility:** the person who approves a letter is responsible for it. The record shows who submitted it, what each agent did, and who approved or rejected it. The app can't change or delete past steps.

**Stop using it if** a deadline is ever too late, a letter goes out without approval, or more than 1 in 10 approved letters turn out to need correcting.

**Check again** when the model changes (gpt-4.1-mini is due to retire on 14 April 2027), when the rules change, or before any use with real complaints.
