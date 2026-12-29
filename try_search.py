import json
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(base_url=os.environ["AZURE_ENDPOINT"], api_key=os.environ["AZURE_KEY"])

with open("data/chunks.json", encoding="utf-8") as file:
    chunks = json.load(file)

question = input("Question: ")
result = client.embeddings.create(model=os.environ["EMBEDDING_MODEL"], input=question)
question_vector = result.data[0].embedding


def similarity(chunk):
    return sum(a * b for a, b in zip(question_vector, chunk["vector"]))


for chunk in sorted(chunks, key=similarity, reverse=True)[:5]:
    print(round(similarity(chunk), 3), chunk["rule"])