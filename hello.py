import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(base_url=os.environ["AZURE_ENDPOINT"], api_key=os.environ["AZURE_KEY"])

answer = client.responses.create(
    model=os.environ["CHAT_MODEL"],
    input="In one sentence, what does the FCA do?",
)
print(answer.output_text)

vector = client.embeddings.create(
    model=os.environ["EMBEDDING_MODEL"],
    input="How long does a firm have to reply to a complaint?",
)
print(len(vector.data[0].embedding))