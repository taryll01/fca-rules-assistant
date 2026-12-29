import os
import truststore
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
truststore.inject_into_ssl()

ai = OpenAI(base_url=os.environ["AZURE_ENDPOINT"], api_key=os.environ["AZURE_KEY"])
index = SearchClient(os.environ["SEARCH_ENDPOINT"], "fca-rules", AzureKeyCredential(os.environ["SEARCH_KEY"]))


def search(question, mode="hybrid", top=5):
    text = None
    vectors = None
    if mode in ("keyword", "hybrid"):
        text = question
    if mode in ("vector", "hybrid"):
        result = ai.embeddings.create(model=os.environ["EMBEDDING_MODEL"], input=question)
        vectors = [VectorizedQuery(vector=result.data[0].embedding, k_nearest_neighbors=50, fields="vector")]
    return list(index.search(search_text=text, vector_queries=vectors, top=top))


if __name__ == "__main__":
    question = input("Question: ")
    for mode in ("keyword", "vector", "hybrid"):
        print(mode.ljust(8), [found["rule"] for found in search(question, mode)])