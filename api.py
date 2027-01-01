"""Web API for the assistant. Start it with: python -m uvicorn api:app"""
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from openai import RateLimitError
from pydantic import BaseModel, Field

import service
from auth import NotAllowed

app = FastAPI(title="FCA Complaints Assistant")
bearer = HTTPBearer()


class Login(BaseModel):
    name: str = Field(max_length=50)
    password: str = Field(max_length=200)


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Answer(BaseModel):
    answer: str
    rules_searched: list[str] = []


def call(action, *args):
    try:
        return action(*args)
    except NotAllowed as error:
        raise HTTPException(429 if "limit" in str(error) or "many" in str(error) else 401, str(error))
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
