"""The record of every complaint letter: what the agents did, and who approved it. Kept in a SQLite file.

Two tables. complaints holds where each one stands now. decisions holds every step, and can only be added to.
"""
import json
import sqlite3
import time
from contextlib import closing
from datetime import date
from pathlib import Path

from auth import NotAllowed
from cases import can_see

FILE = Path(__file__).parent / "data/reviews.db"
TABLES = """
CREATE TABLE IF NOT EXISTS complaints (
    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, team TEXT NOT NULL, received TEXT NOT NULL, text TEXT NOT NULL,
    label TEXT, due TEXT, rules TEXT NOT NULL, warnings TEXT NOT NULL, problems TEXT NOT NULL,
    draft TEXT NOT NULL, letter TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'approved', 'rejected', 'no letter needed')));
CREATE INDEX IF NOT EXISTS by_status ON complaints (status, team, due);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY, complaint INTEGER NOT NULL REFERENCES complaints (id), time INTEGER NOT NULL,
    who TEXT NOT NULL, outcome TEXT NOT NULL, details TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS no_changes BEFORE UPDATE ON decisions
    BEGIN SELECT RAISE(ABORT, 'decisions cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS no_deletes BEFORE DELETE ON decisions
    BEGIN SELECT RAISE(ABORT, 'decisions cannot be deleted'); END;
"""


def connect():
    FILE.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(FILE, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("PRAGMA foreign_keys = ON;" + TABLES)
    return closing(db)


def note(db, complaint, who, outcome, details=None):
    db.execute("INSERT INTO decisions (complaint, time, who, outcome, details) VALUES (?, ?, ?, ?, ?)",
               (complaint, int(time.time()), who, outcome, json.dumps(details or {}, default=str)))


def save(user, result):
    """Save the agents' work and every step they took. All of it is saved, or none of it."""
    status = "no letter needed" if result["label"] == "query" else "waiting"
    with connect() as db, db:
        number = db.execute(
            "INSERT INTO complaints (owner, team, received, text, label, due, rules, warnings, problems, draft, letter, "
            "status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user["name"], user["team"], result["received"].isoformat(), result["text"], result["label"],
             result["due"] and result["due"].isoformat(), *(json.dumps(result[key]) for key in
                                                           ("rules", "warnings", "problems")),
             result["letter"], result["letter"], status)).lastrowid
        note(db, number, user["name"], "submitted")
        for step in result["steps"]:
            note(db, number, f"agent: {step['agent']}", step["outcome"],
                 {key: value for key, value in step.items() if key not in ("agent", "outcome")})
    return number


def unpack(row):
    item = dict(row)
    for key in ("rules", "warnings", "problems"):
        item[key] = json.loads(item[key])
    for key in ("received", "due"):
        item[key] = item[key] and date.fromisoformat(item[key])
    return item


def visible(user):
    """Every complaint this person may see, most urgent first. The same rule as for case files."""
    with connect() as db:
        rows = db.execute("SELECT * FROM complaints ORDER BY status != 'waiting', due IS NULL, due, id").fetchall()
    return [unpack(row) for row in rows if can_see(user, {"kind": "case", **dict(row)})]


def history(user, number):
    if not any(item["id"] == number for item in visible(user)):
        raise NotAllowed("There is no such complaint, or you may not see it.")
    with connect() as db:
        rows = db.execute("SELECT time, who, outcome, details FROM decisions WHERE complaint = ? ORDER BY id", (number,))
        return [{**dict(row), "details": json.loads(row["details"])} for row in rows]


def may_decide(user, item):
    """A manager of that team, or compliance, but never the person who submitted it."""
    return user["role"] in ("manager", "compliance") and item["owner"] != user["name"] and \
        can_see(user, {"kind": "case", **item})


def decide(user, number, approve, letter, reason=""):
    """Approve the letter as it now stands, or reject it. Nothing is sent: that is still a person's job."""
    item = next((item for item in visible(user) if item["id"] == number), None)
    if not item or not may_decide(user, item):
        raise NotAllowed("You may not decide on this letter. It needs another person, such as the team's manager.")
    if approve and not letter.strip():
        raise NotAllowed("There is no letter to approve.")
    if not approve and not reason.strip():
        raise NotAllowed("Please say why it was rejected.")
    with connect() as db, db:
        # Checking the status in the same command means two people can't both decide.
        changed = db.execute("UPDATE complaints SET status = ?, letter = ? WHERE id = ? AND status = 'waiting'",
                             ("approved" if approve else "rejected", letter, number)).rowcount
        if not changed:
            raise NotAllowed("Someone has already decided on this letter.")
        note(db, number, user["name"], "approved" if approve else "rejected",
             {"edited": letter.strip() != item["draft"].strip(), "reason": reason, "letter": letter})
