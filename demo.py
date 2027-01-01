"""A simple web page for the assistant. Start it with: python -m streamlit run demo.py"""
from datetime import date

import streamlit as st
from openai import RateLimitError

from answer import REFUSAL, run
from notes import deadline, sort_note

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


def rules_tab():
    st.write("Ask how UK financial firms must handle complaints. Answers cite the FCA rule they come from.")
    for column, (name, example) in zip(st.columns(len(EXAMPLES)), EXAMPLES.items()):
        if column.button(name, width="stretch"):
            st.session_state.question = example
    question = st.text_input("Your question", key="question", max_chars=500)
    if not question:
        return
    try:
        with st.spinner("Searching the rules..."):
            result = run(question)
    except RateLimitError:
        return st.warning(BUSY)
    if result["text"] == REFUSAL:
        st.info(REFUSAL)
    else:
        st.write(result["text"])
    st.caption(f"Answered in {result['seconds']['total']:.1f} seconds")
    with st.expander("Rules searched"):
        st.write(", ".join(result["sources"]))


def notes_tab():
    st.write("Type what the client said to see whether it looks like a complaint.")
    with st.form("note_form"):
        note = st.text_area("Client's note", max_chars=2000, help="Leave out names, account numbers and addresses.")
        received = st.date_input("Date received", value=date.today(), max_value=date.today(), format="DD/MM/YYYY")
        sent = st.form_submit_button("Check note")
    if not sent or not note.strip():
        return
    try:
        with st.spinner("Reading the note..."):
            result = sort_note(note, received)
    except RateLimitError:
        return st.warning(BUSY)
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
rules, notes = st.tabs(["Ask about the rules", "Check a client's note"])
with rules:
    rules_tab()
with notes:
    notes_tab()

st.divider()
st.caption("A personal learning project, not connected to or endorsed by the FCA. Not legal or compliance advice. "
           "Contains public sector information licensed under the Open Government Licence v3.0.")
