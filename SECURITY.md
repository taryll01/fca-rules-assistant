# Threat model

**What needs protecting:** invented complaint case files (personal details, health conditions, amounts), confidential compliance memos, and the Azure budget.

**Who might attack:** a member of staff looking at files they shouldn't, an outsider without a login, and a client who hides orders to the assistant in a letter.

**Main idea:** the model is never trusted to keep a secret. Files a person may not see are never fetched, so the model can't be talked into revealing them.

## OWASP Top 10 for LLM applications (2025)

| Risk | In this project | Defence |
|---|---|---|
| 1. Prompt injection | Trick questions, and orders hidden in a client's letter | Attack spotter on questions, files cleaned when loaded, access decided in code |
| 2. Sensitive information disclosure | Other people's cases, account numbers, health conditions | Role filter in the search and checked again in code, details replaced with labels such as [phone] before any model sees them, including the embedding model |
| 3. Supply chain | Python packages and Azure models | Few packages, and only model files trained here are opened. Versions aren't pinned yet |
| 4. Data and model poisoning | Bad training notes or case files | Training text is kept in Git, and generated notes with wrong labels were rejected |
| 5. Improper output handling | A dangerous link in an answer | Links are removed from files, and answers naming a file the user wasn't given are refused |
| 6. Excessive agency | The assistant acting by itself | The checking agent's three tools only read public rules and work out dates, and it may use them six times at most. The drafting agent has none. Letters need a second person's approval, and nothing is sent |
| 7. System prompt leakage | Users asking for its instructions | Attack spotter, and the instructions hold no secrets |
| 8. Vector and embedding weaknesses | Searching across files with different access | The access filter runs inside the vector search |
| 9. Misinformation | A wrong deadline or rule | Cited rules, a second check of each answer, and "I don't know" |
| 10. Unbounded consumption | Someone using up the Azure credit | Login needed, 10 questions a minute and 100 a day for each user |

## Logins and the log

- Five wrong passwords for one name from one address block that address for that name for five minutes. The real user can still log in from elsewhere. A name is blocked everywhere only after 100 wrong passwords in an hour.
- The log records each login, each refusal, and which case files the model read and the answer named for each user. It never holds the question.

## Who can see what

| Role | Case files | Compliance memos |
|---|---|---|
| Handler | Own cases | No |
| Manager | Their team's cases | No |
| Compliance | All | All |

Complaint letters follow the same rules as case files. A letter can be approved by a manager of that team or by compliance, but never by the person who submitted it. The database refuses changes to past decisions.

The role is looked up on the server for every request. It is never read from the login token.

## Streaming and reused answers

- Answers about the rules are shown as they are written, before the second answer check. The topic check comes first, and the attack tests count what a draft shows as well as the final answer. Answers about case files are never shown early.
- Only checked answers about the public rules are reused. Answers about case files never are. Saved questions have personal details hidden, and are kept in memory for a day at most.

## Uploaded letters

- The login and role are checked before a file is looked at, and the file before it is sent to Azure. Its first bytes must show it is a PDF, JPG or PNG, whatever its name says.
- At most 5 files of 10 MB, 10 pages and 6,000 characters.
- The app never opens or saves the file itself, which avoids flaws in PDF and picture software. Azure's copy of the result is deleted after reading.
- Words in a letter are treated like any other complaint: details are hidden and orders removed before the agents see them.

## Voice

- A recording is sent to Azure Speech only after the login is checked. This app doesn't save it. It must be 30 seconds or less.
- Personal details are hidden from the text before translation, but Azure Speech hears whatever is said, so the page asks users to leave out clients' details.
- A Hindi question is translated first and then goes through the same attack checks as an English one.
- The answer is escaped before it is read out, so it can't contain speech commands.

## Known gaps

- Anyone with access to the server could replace the letters database, as it is an ordinary file.
- The MCP server is given a login token when it starts and uses the same limits, but counts them separately from the app.
- Azure's reader sees the whole letter, including names and addresses. Only the agents get the hidden version.
- Street addresses and names are found by simple patterns, so unusual ones can be missed.
- The check for promises in letters is a list of phrases, so a new wording could get past it.
- A user can briefly see a draft that the second check then takes away.
- Hidden orders can still get through: the file cleaning removed 13 of 16 in testing. It also wrongly changed 5 of 16 clean files, so staff should open the file itself before deciding anything.
- The attack spotter missed 4 of 24 attacks. The access rules don't depend on it.
- Names can only be hidden if they are on the case file. A new name typed into a question or client's note goes to the model.
- Question and login limits are kept in memory, so they reset when the app restarts.
- Someone guessing from many addresses can still lock a user out for up to an hour. People behind one shared address share the five tries for a name.
- The log is an ordinary file, so anyone with access to the server could edit it.
- A token works until it expires (one hour), even after logging out.
- The index also holds the original text, so that the undefended version can be tested. A real system shouldn't keep it there.
- The attacks go through the same code as the app, but not through the web page or the web API themselves. The web API has unit tests, and the web page has none.
- GitHub checks that the saved attack results match the current code. It doesn't run the attacks itself, as that needs Azure keys.
