import json
import os
import truststore
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration, SearchableField, SearchField, SearchFieldDataType,
    SearchIndex, SimpleField, VectorSearch, VectorSearchProfile,
)
from dotenv import load_dotenv

load_dotenv()
truststore.inject_into_ssl()

INDEX = "fca-rules"
endpoint = os.environ["SEARCH_ENDPOINT"]
key = AzureKeyCredential(os.environ["SEARCH_KEY"])

fields = [
    SimpleField(name="key", type=SearchFieldDataType.String, key=True),
    SearchableField(name="rule"),
    SimpleField(name="type", type=SearchFieldDataType.String, filterable=True),
    SearchableField(name="content", analyzer_name="en.microsoft"),
    SearchField(
        name="vector",
        type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
        searchable=True,
        hidden=True,
        vector_search_dimensions=1536,
        vector_search_profile_name="default",
    ),
]
vector_search = VectorSearch(
    algorithms=[HnswAlgorithmConfiguration(name="hnsw")],
    profiles=[VectorSearchProfile(name="default", algorithm_configuration_name="hnsw")],
)

index_client = SearchIndexClient(endpoint, key)
index_client.create_or_update_index(SearchIndex(name=INDEX, fields=fields, vector_search=vector_search))

with open("data/chunks.json", encoding="utf-8") as file:
    chunks = json.load(file)

results = SearchClient(endpoint, INDEX, key).upload_documents(chunks)
print(sum(r.succeeded for r in results), "of", len(chunks), "chunks loaded")