"""Read a client's paper letter from photos, scans or a PDF, using Azure Document Intelligence.

The file is checked before it is sent, never opened or saved here, and Azure's copy of the result is deleted afterwards.
"""
import os
import re
import time
from urllib.parse import urlparse

import requests
import truststore
from dotenv import load_dotenv

load_dotenv()
truststore.inject_into_ssl()

# The first bytes of a file say what it really is. Its name can say anything.
KINDS = {b"%PDF-": "application/pdf", b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
MOST_FILES, MOST_PAGES, MOST_BYTES, MOST_TEXT = 5, 10, 10 * 1024 * 1024, 6000
UNSURE, UNSURE_NUMBER = 0.6, 0.9  # a wrong number does more harm, so numbers are questioned sooner


class ReadError(Exception):
    """Something the user can be told, such as a file of the wrong kind."""


def kind_of(file):
    kind = next((kind for start, kind in KINDS.items() if file.startswith(start)), None)
    if not kind:
        raise ReadError("Please upload a PDF, JPG or PNG file. Other photos can be saved as JPG first.")
    if len(file) > MOST_BYTES:
        raise ReadError("That file is too big. The limit is 10 MB.")
    return kind


def service_address():
    """The same Azure resource as the chat model, unless .env names a separate Document Intelligence one."""
    own = os.environ.get("DOCUMENT_ENDPOINT", "").strip()
    host = urlparse(own).hostname if own else \
        f"{urlparse(os.environ['AZURE_ENDPOINT']).hostname.split('.')[0]}.cognitiveservices.azure.com"
    return f"https://{host}/documentintelligence/documentModels/prebuilt-read:analyze", \
        (os.environ.get("DOCUMENT_KEY", "").strip() if own else os.environ["AZURE_KEY"])


def analyse(file, kind):
    """Send one file, wait for the result, then delete it from Azure, which would otherwise keep it for a day."""
    address, key = service_address()
    headers = {"Ocp-Apim-Subscription-Key": key}
    try:
        reply = requests.post(address, params={"api-version": "2024-11-30"}, timeout=60, data=file,
                              headers={**headers, "Content-Type": kind})
        if reply.status_code == 429:
            raise ReadError("The letter reader is busy. Please try again in a minute.")
        if reply.status_code != 202:
            raise ReadError("That file can't be read. It may be damaged or locked with a password.")
        where = reply.headers["Operation-Location"]
        try:
            for _ in range(45):
                time.sleep(1)
                result = requests.get(where, headers=headers, timeout=30).json()
                if result.get("status") == "succeeded":
                    return result["analyzeResult"]
                if result.get("status") == "failed":
                    raise ReadError("That file can't be read. It may be damaged or locked with a password.")
        finally:
            requests.delete(where, headers=headers, timeout=30)
    except requests.RequestException:
        raise ReadError("The letter reader can't be reached. Please type the letter in instead.")
    raise ReadError("Reading the letter took too long. Please try again, or type it in.")


def unsure_words(result):
    """Words Azure may have misread, so that staff know where to look."""
    words = [word for page in result["pages"] for word in page.get("words", [])]
    found = [word["content"] for word in words
             if word["confidence"] < (UNSURE_NUMBER if re.search(r"\d", word["content"]) else UNSURE)]
    return list(dict.fromkeys(found))


def guess_name(text):
    """The name under "Yours sincerely", so it can be hidden. Staff can correct it."""
    found = re.search(r"(?:yours (?:sincerely|faithfully|truly)|(?:kind|best|many)? ?regards|many thanks)[,.]?\s+"
                      r"((?:(?:Mr|Mrs|Ms|Miss|Dr)\.? )?[A-Z][\w'’-]*\.?(?: [A-Z][\w'’-]*\.?){1,3})\s*(?:\n|$)", text,
                      re.IGNORECASE)
    return found[1].strip() if found else ""


def read_letter(files):
    """files is a list of bytes, one for each photo or PDF, in page order."""
    if not files:
        raise ReadError("Please choose a file.")
    if len(files) > MOST_FILES:
        raise ReadError(f"Please upload {MOST_FILES} files at most.")
    kinds = [kind_of(file) for file in files]  # check them all before any is sent
    parts, unsure, pages, handwritten = [], [], 0, False
    for file, kind in zip(files, kinds):
        result = analyse(file, kind)
        pages += len(result["pages"])
        if pages > MOST_PAGES:
            raise ReadError(f"That letter is too long. The limit is {MOST_PAGES} pages.")
        parts += [re.sub(r" (?=[.,;:!?](?:\s|$))", "", re.sub(r"\s+", " ", part["content"])) for part in result.get("paragraphs", [])]
        unsure += unsure_words(result)
        handwritten |= any(style.get("isHandwritten") for style in result.get("styles", []))
    text = "\n".join(parts).strip()
    if len(text) < 10:
        raise ReadError("No writing was found. Please try a clearer photo, taken from straight above in good light.")
    if len(text) > MOST_TEXT:
        raise ReadError(f"That letter is too long to handle here. The limit is {MOST_TEXT:,} characters.")
    return {"text": text, "unsure": unsure, "pages": pages, "handwritten": handwritten, "name": guess_name(text)}
