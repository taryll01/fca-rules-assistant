"""Web API for the assistant. Start it with: python -m uvicorn api:app"""
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from openai import RateLimitError
from pydantic import BaseModel, Field

import service
from auth import NotAllowed
from reader import MOST_BYTES, ReadError

app = FastAPI(title="FCA Complaints Assistant")
bearer = HTTPBearer()


class Login(BaseModel):
    name: str = Field(max_length=50)
    password: str = Field(max_length=200)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Complaint(BaseModel):
    text: str = Field(min_length=10, max_length=6000)
    received: date
    client_name: str = Field(default="", max_length=100)


class Decision(BaseModel):
    approve: bool
    letter: str = Field(max_length=5000)
    reason: str = Field(default="", max_length=500)


class Answer(BaseModel):
    answer: str
    rules_searched: list[str] = []


def call(action, *args):
    try:
        return action(*args)
    except NotAllowed as error:
        raise HTTPException(429 if "limit" in str(error) or "many" in str(error) else 401, str(error))
    except ReadError as error:
        raise HTTPException(422, str(error))
    except RateLimitError:
        raise HTTPException(503, "Too many questions at once. Please try again in a minute.")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/login")
def login(body: Login, request: Request):
    address = request.client.host if request.client else "unknown"
    return {"token": call(service.login, body.name, body.password, address)}


@app.post("/ask")
def ask(body: Question, login: HTTPAuthorizationCredentials = Depends(bearer)) -> Answer:
    text, rules = call(service.ask_rules, login.credentials, body.question)
    return Answer(answer=text, rules_searched=rules)


@app.post("/ask-case")
def ask_case(body: Question, login: HTTPAuthorizationCredentials = Depends(bearer)) -> Answer:
    return Answer(answer=call(service.ask_case, login.credentials, body.question))


@app.post("/read-letter")
async def read_letter(request: Request, login: HTTPAuthorizationCredentials = Depends(bearer)):
    """Send one PDF, JPG or PNG as the request body. Check the text it returns, then send it to /letters."""
    file = bytearray()
    async for piece in request.stream():
        file += piece
        if len(file) > MOST_BYTES:  # stop early, so a huge upload can't fill the memory
            raise HTTPException(413, "That file is too big. The limit is 10 MB.")
    return await run_in_threadpool(call, service.read_letter, login.credentials, [bytes(file)])


@app.post("/letters")
def prepare_letter(body: Complaint, login: HTTPAuthorizationCredentials = Depends(bearer)):
    """The agents draft a first letter. It takes about 15 seconds, then waits for someone else to approve it."""
    return {"id": call(service.prepare_letter, login.credentials, body.text, body.received, body.client_name)}


@app.get("/letters")
def letters(login: HTTPAuthorizationCredentials = Depends(bearer)):
    return call(service.letters, login.credentials)


@app.post("/letters/{number}/decision")
def decide(number: int, body: Decision, login: HTTPAuthorizationCredentials = Depends(bearer)):
    call(service.decide_letter, login.credentials, number, body.approve, body.letter, body.reason)
    return {"status": "approved" if body.approve else "rejected"}
