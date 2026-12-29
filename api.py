"""Web API for the assistant. Start it with: python -m uvicorn api:app"""
from fastapi import FastAPI, HTTPException
from openai import RateLimitError
from pydantic import BaseModel, Field

from answer import answer

app = FastAPI(title="FCA Rules Assistant")


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class Answer(BaseModel):
    answer: str
    rules_searched: list[str]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask")
def ask(body: Question) -> Answer:
    try:
        text, rules = answer(body.question)
    except RateLimitError:
        raise HTTPException(503, "Too many questions at once. Please try again in a minute.")
    return Answer(answer=text, rules_searched=rules)
