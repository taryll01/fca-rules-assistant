import json
import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(base_url=os.environ["AZURE_ENDPOINT"], api_key=os.environ["AZURE_KEY"])

with open("data/disp1.json", encoding="utf-8") as file:
    rules = json.load(file)["rules"]

chunks = []
for rule in rules:
    chunks.append({
        "key": rule["id"].replace(" ", "-").replace(".", "-"),
        "rule": rule["id"],
        "type": rule["type"],
        "content": f"{rule['id']} ({rule['type']})\n{rule['section']} - {rule['heading']}\n{rule['text']}",
    })

result = client.embeddings.create(
    model=os.environ["EMBEDDING_MODEL"],
    input=[chunk["content"] for chunk in chunks],
)

for chunk, item in zip(chunks, result.data):
    chunk["vector"] = item.embedding

with open("data/chunks.json", "w", encoding="utf-8") as file:
    json.dump(chunks, file)

print(len(chunks), "chunks saved,", result.usage.total_tokens, "tokens used")