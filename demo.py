"""A simple web page for the assistant. Start it with: python -m streamlit run demo.py"""
from datetime import date

import streamlit as st
from openai import RateLimitError

import service
from auth import USERS, NotAllowed
from notes import deadline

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
    except NotAllowed as error:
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


st.set_page_config(page_title="FCA Complaints Assistant")
st.title("FCA Complaints Assistant")
if "token" not in st.session_state:
    login_page()
else:
    st.caption(f"Logged in as {st.session_state.user.title()}")
    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()
    rules, notes, cases = st.tabs(["Ask about the rules", "Check a client's note", "Case files"])
    with rules:
        rules_tab()
    with notes:
        notes_tab()
    with cases:
        cases_tab()

st.divider()
st.caption("A personal learning project, not connected to or endorsed by the FCA. Not legal or compliance advice. "
           "Contains public sector information licensed under the Open Government Licence v3.0.")
