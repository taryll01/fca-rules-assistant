"""Download the FCA complaint rules (DISP 1) through the official FCA Handbook API.

Saves two files in data/:
  disp1.json  one record per rule, used by the rest of the project
  disp1.md    the same rules as readable text, for checking by eye
"""
import json
import os
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import requests
import truststore
from dotenv import load_dotenv

API_URL = "https://api.handbook.fca.org.uk/get_latest_handbook_provisions"
DATA = Path(__file__).parent / "data"
CREDIT = "© FCA. Contains public sector information licensed under the Open Government Licence v3.0."

# About 20 pages. Left out: 1.1A (MiFID), 1.10B (payment services reporting),
# 1.11 (Lloyd's) and the annexes, which are special cases or forms.
SECTIONS = {"1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "1.8", "1.9", "1.10", "1.10A"}

# The letter the FCA puts after a rule number, as in "DISP 1.6.2R".
LETTERS = {"Rules": "R", "Guidance": "G", "Directions": "D", "Evidential Provisions": "E"}


class RuleText(HTMLParser):
    """Turn a rule's HTML into plain text, with each (1), (a), (i) on its own line."""

    def __init__(self):
        super().__init__()
        self.text = ""
        self.depth = 0
        self.after_number = False  # just read "(1)", so its text stays on the same line

    def handle_starttag(self, tag, attrs):
        if tag == "ol":
            self.depth += 1
        elif tag == "li":
            self.text += "\n" + "  " * self.depth
            self.after_number = True
        elif tag == "p":
            if not self.after_number:
                self.text += "\n" + "  " * self.depth
            self.after_number = False

    def handle_endtag(self, tag):
        if tag == "ol":
            self.depth -= 1

    def handle_data(self, data):
        self.text += re.sub(r"\s+", " ", data)


def clean(html):
    parser = RuleText()
    parser.feed(html)
    parser.close()
    # Some rules put the number on its own line: join "(1)" to the text below it.
    text = re.sub(r"(\(-?\w+\))\s*\n\s*(?!\s*\(-?\w+\))", r"\1 ", parser.text)
    lines = []
    for line in text.split("\n"):
        indent = len(line) - len(line.lstrip())
        words = " ".join(line.split())
        # Skip blank lines and points the FCA has deleted, such as "(2) [deleted]".
        if words and not re.fullmatch(r"(\(-?\w+\) ?)?\[deleted\]\.?", words, re.I):
            lines.append(" " * (indent // 2 * 2) + words)
    return "\n".join(lines)


def download(chapter):
    response = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {os.environ['FCA_API_TOKEN']}"},
        json={"chapter_id": chapter},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["provision"]


def select(provisions):
    rules = []
    for p in provisions:
        section = p["SectionName"].split()[1]
        text = clean(p["Content"])
        if section in SECTIONS and text:
            rules.append({
                "id": p["ProvisionName"] + LETTERS[p["ProvisionType"]],
                "type": p["ProvisionType"],
                "section": p["SectionName"],
                "heading": p["SubSectionName"],
                "in_force_from": p["ProvisionDate"],
                "text": text,
            })
    return rules


def save(rules):
    DATA.mkdir(exist_ok=True)
    today = date.today().isoformat()
    record = {"source": "FCA Handbook API, chapter DISP 1", "downloaded": today, "credit": CREDIT, "rules": rules}
    (DATA / "disp1.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [f"DISP 1 (selected sections), downloaded {today}", CREDIT]
    section = None
    for rule in rules:
        if rule["section"] != section:
            section = rule["section"]
            lines.append(f"\n# {section}")
        lines.append(f"\n## {rule['id']} - {rule['heading']}\n{rule['text']}")
    (DATA / "disp1.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    load_dotenv()
    truststore.inject_into_ssl()  # use Windows' trusted certificates (needed with Avast)
    rules = select(download("disp1"))
    save(rules)
    words = sum(len(r["text"].split()) for r in rules)
    print(f"Saved {len(rules)} rules, {words:,} words (about {words // 500} pages)")
