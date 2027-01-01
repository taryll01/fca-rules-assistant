"""Logins. Every request carries a signed token (JWT) that proves who is asking.

  python auth.py    make a signing secret, a demo password and the password hashes
"""
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

import jwt
from dotenv import load_dotenv

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")
USERS = json.loads((HERE / "cases/users.json").read_text(encoding="utf-8"))
HASHES = HERE / "data/passwords.json"
TOKEN_MINUTES = 60


class NotAllowed(Exception):
    """The login, token or request was refused."""


def secret():
    value = os.environ.get("JWT_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("JWT_SECRET is missing or too short. Run: python auth.py")
    return value


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def login(name, password):
    """Return a token, or refuse without saying whether the name or the password was wrong."""
    hashes = json.loads(HASHES.read_text(encoding="utf-8"))
    saved = hashes.get(name, {"salt": "00" * 16, "hash": ""})  # do the same work for unknown names
    if not hmac.compare_digest(hash_password(password, saved["salt"]), saved["hash"]):
        raise NotAllowed("Wrong name or password.")
    return jwt.encode({"sub": name, "exp": int(time.time()) + TOKEN_MINUTES * 60}, secret(), algorithm="HS256")


def who_is(token):
    """Check the token. The role comes from our own list, never the token, so it can't be edited."""
    try:
        name = jwt.decode(token, secret(), algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"]
    except jwt.InvalidTokenError:
        raise NotAllowed("Please log in again.")
    if name not in USERS:
        raise NotAllowed("Please log in again.")
    return {"name": name, **USERS[name]}


def setup():
    env = HERE / ".env"
    text = env.read_text(encoding="utf-8") if env.exists() else ""
    for key in ("JWT_SECRET", "DEMO_PASSWORD"):
        if not os.environ.get(key):
            os.environ[key] = secrets.token_urlsafe(32 if key == "JWT_SECRET" else 9)
            text = text.rstrip("\n") + f"\n{key}={os.environ[key]}\n"
    env.write_text(text, encoding="utf-8")
    hashes = {}
    for name in USERS:
        salt = secrets.token_hex(16)
        hashes[name] = {"salt": salt, "hash": hash_password(os.environ["DEMO_PASSWORD"], salt)}
    HASHES.parent.mkdir(exist_ok=True)
    HASHES.write_text(json.dumps(hashes), encoding="utf-8")
    print("Logins ready:", ", ".join(USERS), "| the demo password is DEMO_PASSWORD in .env")


if __name__ == "__main__":
    setup()
