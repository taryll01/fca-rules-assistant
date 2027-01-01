"""A simple web page for the assistant. Start it with: python -m streamlit run demo.py"""
from datetime import date, datetime

import streamlit as st
from openai import RateLimitError

import service
import voice
from auth import USERS, NotAllowed
from notes import deadline
from reader import MOST_FILES, MOST_TEXT, ReadError

EXAMPLES = {
    "Reply deadline": "How long does a firm have to reply to a complaint?",
    "Holding response": "What must a payment firm's holding response say?",
    "Not in the rules": "What is the current Bank of England base rate?",
}
RESULTS = {
    "payment": "Payment complaint",
    "other": "Complaint (not about a payment)",
    "query": "Query, not a complaint",
    "unclear": "Unclear: ask the client",
}
BUSY = "Too many requests at once. Please try again in a minute."


def ask(action, *args):
    """Run a request, or explain why it was refused."""
    try:
        with st.spinner("Checking..."):
            return action(st.session_state.token, *args)
    except RateLimitError:
        st.warning(BUSY)
    except (NotAllowed, ReadError, voice.VoiceError) as error:
        st.warning(str(error))


def login_page():
    st.write("Log in to ask about the FCA's complaint rules, check a client's note or look up a case file.")
    with st.form("login"):
        name = st.selectbox("User", list(USERS), format_func=lambda name: f"{name.title()} ({USERS[name]['role']})")
        password = st.text_input("Password", type="password", max_chars=200)
        sent = st.form_submit_button("Log in")
    if sent:
        try:
            st.session_state.token = service.login(name, password, st.context.ip_address or "this computer")
            st.session_state.user = name
            st.rerun()
        except NotAllowed as error:
            st.error(str(error))


def rules_tab():
    st.write("Ask how UK financial firms must handle complaints. Answers cite the FCA rule they come from.")
    for column, (name, example) in zip(st.columns(len(EXAMPLES)), EXAMPLES.items()):
        if column.button(name, width="stretch"):
            st.session_state.question = example
    with st.form("rules_form"):
        question = st.text_input("Your question", key="question", max_chars=500)
        sent = st.form_submit_button("Ask")
    if not sent or not question.strip():
        return
    space = st.empty()
    note = "*Draft. Checking it against the rules...*"
    result = ask(service.ask_rules, question, lambda draft: space.markdown(f"{draft}\n\n{note}"))
    space.empty()  # the draft always goes, whether or not it passed
    if result:
        text, rules = result
        space.write(text)
        if rules:
            with st.expander("Rules searched"):
                st.write(", ".join(rules))


def voice_tab():
    st.write("Record a question about the FCA's complaint rules and hear the answer. Your recording goes to "
             "Microsoft Azure and isn't saved by this app, so leave out clients' details.")
    names = {code: language["name"] for code, language in voice.LANGUAGES.items()}
    language = st.radio("Language", list(names), format_func=names.get, horizontal=True)
    if language != "en":
        st.caption("For a question about a rule number, use English. Numbers are often misheard in Hindi.")
    recording = st.audio_input("Your question", sample_rate=16000, key=f"recording_{language}")
    if not recording:
        return
    sound = recording.getvalue()
    if st.session_state.get("heard_from") != (language, sound):  # the page reruns on every click
        st.session_state.heard_from = (language, sound)
        st.session_state.spoken_answer = None
        st.session_state.heard, doubt = ask(service.hear, sound, language) or ("", "")
        if doubt:
            st.session_state.doubt = doubt
        elif st.session_state.heard:
            st.session_state.doubt = ""
            st.session_state.spoken_answer = ask(service.ask_aloud, st.session_state.heard, language)
    if not st.session_state.heard:
        return
    if st.session_state.doubt:
        st.warning(f"{st.session_state.doubt} Please check the question below.")
    with st.form("heard_form"):
        question = st.text_input("What I heard. Change it if it's wrong", st.session_state.heard, max_chars=500)
        again = st.form_submit_button("Ask this")
    if again and question.strip():
        st.session_state.spoken_answer = ask(service.ask_aloud, question, language)
    answer = st.session_state.spoken_answer
    if not answer:
        return
    if answer["warning"]:
        st.warning(answer["warning"])
    st.write(answer["text"])
    if answer["sound"]:
        st.audio(answer["sound"], format="audio/mpeg", autoplay=True)
    if answer["text"] != answer["english"]:
        with st.expander("In English"):
            st.write(f"**{answer['question']}**")
            st.write(answer["english"])
            st.caption("The English answer is the one that was checked against the rules.")


def cases_tab():
    user = USERS[st.session_state.user]
    sees = {"handler": "your own cases", "manager": f"cases in the {user['team']} team",
            "compliance": "all cases and compliance memos"}[user["role"]]
    st.write(f"Ask about a case file. You can see {sees}. Personal details are hidden.")
    with st.form("case_form"):
        question = st.text_input("Your question", max_chars=500, placeholder="What is the next step on C-1001?")
        sent = st.form_submit_button("Ask")
    if sent and question.strip():
        text = ask(service.ask_case, question)
        if text:
            st.write(text)


def notes_tab():
    st.write("Type what the client said to see whether it looks like a complaint.")
    with st.form("note_form"):
        note = st.text_area("Client's note", max_chars=2000, help="Leave out names, account numbers and addresses.")
        received = st.date_input("Date received", value=date.today(), max_value=date.today(), format="DD/MM/YYYY")
        sent = st.form_submit_button("Check note")
    if not sent or not note.strip():
        return
    result = ask(service.sort_note, note, received)
    if not result:
        return
    st.subheader(RESULTS[result["label"]])
    if result["chat_label"] == result["label"]:
        st.write(result["chat_reason"])
    if result["due"]:
        due, rule = result["due"]
        st.write(f"**Final response due by {due:%d %B %Y}** [{rule}]")
        if result["label"] == "payment":
            st.caption("15 business days. Bank holidays aren't counted, so the real date may be slightly later.")
    if result["label"] == "other" and result["chat_label"] == "payment":
        due, rule = deadline("payment", received)
        st.write(f"**If it is about a payment, the deadline is earlier: {due:%d %B %Y}** [{rule}]")
    if result["question"]:
        st.write(f"**Ask the client:** {result['question']}")
    if result["chat_label"] != result["trained_label"]:
        second = RESULTS[result["chat_label"]].split(":")[0]
        st.warning(f"The two models disagreed, so check this note carefully. The second opinion was "
                   f"**{second}**: {result['chat_reason']}")
    st.caption("This is a suggestion. A member of staff must make the decision.")


def show_letter(item):
    """One complaint: what the client wrote, what the agents found, the letter and the decision."""
    left, right = st.columns(2)
    left.markdown("**What the client wrote**")
    left.text(item["text"])
    right.markdown(f"**{RESULTS.get(item['label'], 'Not sorted')}**")
    right.write(f"Received {item['received']:%d %B %Y}")
    if item["due"]:
        right.write(f"{'Could be due' if item['label'] == 'unclear' else 'Final response due'} by "
                    f"**{item['due']:%d %B %Y}**")
    if item["rules"]:
        right.write(f"Rules: {', '.join(item['rules'])}")
    for warning in item["warnings"]:
        st.warning(warning)
    for problem in item["problems"]:
        st.error(problem)
    if item["status"] == "no letter needed":
        st.write("This looks like a query, so it needs an answer rather than a complaint letter.")
    elif item["status"] == "waiting" and item["can_decide"]:
        with st.form(f"decide_{item['id']}"):
            letter = st.text_area("Letter", item["letter"], height=340, max_chars=5000)
            reason = st.text_input("Reason, if you reject it", max_chars=500)
            approve, reject = st.columns(2)
            approved = approve.form_submit_button("Approve letter", type="primary", width="stretch")
            rejected = reject.form_submit_button("Reject letter", width="stretch")
        if approved or rejected:
            try:
                service.decide_letter(st.session_state.token, item["id"], approved, letter, reason)
                st.rerun()
            except NotAllowed as error:
                st.error(str(error))
    else:
        if item["letter"]:
            st.markdown("**Letter**")
            st.text(item["letter"])
        if item["status"] == "waiting":
            st.info("Waiting for a manager or compliance to approve it.")
    with st.expander("Every step"):
        for step in service.letter_history(st.session_state.token, item["id"]):
            st.write(f"{datetime.fromtimestamp(step['time']):%d %b %H:%M} · **{step['who']}**: {step['outcome']}")
            for tool in step["details"].get("tools", []):
                given = ", ".join(str(value) for value in tool["arguments"].values())
                st.caption(f"Used {tool['tool']}: {given}{'' if tool['ok'] else ' (failed)'}")


def upload_tab():
    st.write("Upload a photo, scan or PDF of a client's letter. Check the text, then the agents prepare a reply for "
             "someone else to approve.")
    if USERS[st.session_state.user]["role"] == "compliance":
        st.info("Compliance can review letters in the next tab but not submit complaints.")
        return
    with st.form("upload_form"):
        files = st.file_uploader("The letter", type=["pdf", "jpg", "jpeg", "png"], accept_multiple_files=True,
                                 max_upload_size=10, help=f"Up to {MOST_FILES} files, in page order, 10 MB each.")
        sent = st.form_submit_button("Read the letter")
    st.caption("The file is sent to Microsoft Azure to be read and isn't saved by this app, so keep the original.")
    if sent:
        st.session_state.paper = ask(service.read_letter, [file.getvalue() for file in files])
        st.session_state.paper_done = None
    paper = st.session_state.get("paper")
    if paper:
        st.subheader("Check the text")
        if paper["unsure"]:
            st.warning(f"These may have been misread: **{', '.join(paper['unsure'][:20])}**")
        if paper["handwritten"]:
            st.info("This looks handwritten, so compare it with the letter carefully.")
        with st.form("paper_form"):
            text = st.text_area("What the letter says", paper["text"], height=300, max_chars=MOST_TEXT)
            name = st.text_input("Client's name", paper["name"], max_chars=100,
                                 help="It is hidden from the text before the agents see it, and isn't saved.")
            received = st.date_input("Received", value=date.today(), max_value=date.today(), format="DD/MM/YYYY",
                                     help="The day it arrived, not the date written on it.")
            checked = st.checkbox("I have compared this with the letter, including every amount and date")
            ready = st.form_submit_button("Prepare reply")
        if ready and not checked:
            st.warning("Please compare the text with the letter first, then tick the box.")
        elif ready and len(text.strip()) >= 10:
            number = ask(service.prepare_letter, text, received, name)
            if number:
                st.session_state.paper, st.session_state.paper_done = None, number
                st.rerun()
    done = st.session_state.get("paper_done")
    item = done and next((item for item in service.letters(st.session_state.token) if item["id"] == done), None)
    if item:
        st.success(f"Complaint {done} is ready. It is also in the Complaint letters tab.")
        show_letter(item)


def letters_tab():
    st.write("Three agents sort a complaint, check the rules and draft the first letter to the client. "
             "Someone else must approve it, and nothing is sent.")
    if USERS[st.session_state.user]["role"] != "compliance":
        with st.form("letter_form", clear_on_submit=True):
            text = st.text_area("What the client wrote", max_chars=MOST_TEXT, help="Leave out the client's name.")
            received = st.date_input("Received", value=date.today(), max_value=date.today(), format="DD/MM/YYYY")
            sent = st.form_submit_button("Prepare letter")
        if sent and len(text.strip()) >= 10:
            number = ask(service.prepare_letter, text, received)
            if number:
                st.success(f"Complaint {number} is ready below.")
    items = service.letters(st.session_state.token)
    if not items:
        st.caption("No complaints yet.")
    for item in items:
        due = f", due {item['due']:%d %b}" if item["due"] and item["status"] == "waiting" else ""
        with st.expander(f"Complaint {item['id']}: {item['status']}{due}"):
            show_letter(item)


st.set_page_config(page_title="FCA Complaints Assistant")
st.title("FCA Complaints Assistant")
if "token" not in st.session_state:
    login_page()
else:
    st.caption(f"Logged in as {st.session_state.user.title()}")
    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()
    rules, spoken, notes, cases, upload, letters = st.tabs(
        ["Ask about the rules", "Ask aloud", "Check a client's note", "Case files", "Upload a letter",
         "Complaint letters"])
    with rules:
        rules_tab()
    with spoken:
        voice_tab()
    with notes:
        notes_tab()
    with cases:
        cases_tab()
    with upload:
        try:
            upload_tab()
        except NotAllowed as error:
            st.warning(str(error))
    with letters:
        try:
            letters_tab()
        except NotAllowed as error:
            st.warning(str(error))

st.divider()
st.caption("A personal learning project, not connected to or endorsed by the FCA. Not legal or compliance advice. "
           "Contains public sector information licensed under the Open Government Licence v3.0.")
