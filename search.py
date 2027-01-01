import os
import re
import truststore
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import ResourceNotFoundError
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
truststore.inject_into_ssl()

ai = OpenAI(base_url=os.environ["AZURE_ENDPOINT"], api_key=os.environ["AZURE_KEY"])
index = SearchClient(os.environ["SEARCH_ENDPOINT"], "fca-rules", AzureKeyCredential(os.environ["SEARCH_KEY"]))


# Matches rule numbers such as 1.6.2, 1.6.2AR, 1.10A.1R and 1.1.5-AG.
RULE_NUMBER = re.compile(r"\b\d+\.\d+[A-Z]?\.\d+(?:-?[A-Z]+)?\b", re.IGNORECASE)


def possible_keys(number):
    """The index keys a rule number could mean, as people often leave off the last letter."""
    key = "DISP-" + number.upper().replace(".", "-")
    return [key] + [key + letter for letter in "RGDE"]


def lookup(question):
    """Fetch any rule the question mentions by number."""
    found = []
    for number in RULE_NUMBER.findall(question):
        for key in possible_keys(number):
            try:
                found.append(index.get_document(key))
                break
            except ResourceNotFoundError:
                continue
    return found


def search(question, mode="best", top=10, vector=None):
    """mode is keyword, vector, hybrid, or best (rule number lookup, then vector).
    Pass the question's vector if it is already known, to save a call to Azure."""
    if mode == "best":
        found = lookup(question)
        rules = [item["rule"] for item in found]
        others = [item for item in search(question, "vector", top, vector) if item["rule"] not in rules]
        return (found + others)[:top]
    text = None
    vectors = None
    if mode in ("keyword", "hybrid"):
        text = question
    if mode in ("vector", "hybrid"):
        if vector is None:
            vector = ai.embeddings.create(model=os.environ["EMBEDDING_MODEL"], input=question).data[0].embedding
        vectors = [VectorizedQuery(vector=vector, k_nearest_neighbors=50, fields="vector")]
    return list(index.search(search_text=text, vector_queries=vectors, top=top))


if __name__ == "__main__":
    question = input("Question: ")
    for mode in ("keyword", "vector", "hybrid", "best"):
        print(mode.ljust(8), [found["rule"] for found in search(question, mode, 5)])