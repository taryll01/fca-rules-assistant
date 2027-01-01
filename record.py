"""Record the 10 test questions in your own voice: python -m streamlit run record.py

They are saved in data/recordings on this computer, which Git ignores. Then run: python voice_test.py person
"""
import json
from pathlib import Path

import streamlit as st

HERE = Path(__file__).parent
FOLDER = HERE / "data/recordings"

st.title("Record the test questions")
st.write("Read each one as you normally speak. To redo one, record it again.")
for item in json.loads((HERE / "tests/spoken_questions.json").read_text(encoding="utf-8")):
    recording = st.audio_input(item["question"], sample_rate=16000, key=item["id"])
    path = FOLDER / f"{item['id']}.wav"
    if recording:
        FOLDER.mkdir(parents=True, exist_ok=True)
        path.write_bytes(recording.getvalue())
    st.caption("Saved" if path.exists() else "Not recorded yet")
