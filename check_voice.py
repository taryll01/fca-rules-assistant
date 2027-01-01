"""Check that the Azure Speech and Translator keys work: python check_voice.py"""
import os

import requests
import truststore
from dotenv import load_dotenv

load_dotenv()
truststore.inject_into_ssl()


def check(name, prefix, send):
    key, region = (os.environ.get(f"{prefix}_{part}", "").strip() for part in ("KEY", "REGION"))
    if not key or not region:
        return print(f"{name}: add {prefix}_KEY and {prefix}_REGION to .env")
    try:
        reply = send(key, region)
    except requests.RequestException as error:
        return print(f"{name}: can't connect ({type(error).__name__}). Check the region, such as uksouth")
    print(f"{name}: " + ("working" if reply.ok else f"refused ({reply.status_code}). Check the key and region"))


check("Speech", "SPEECH", lambda key, region: requests.get(
    f"https://{region}.tts.speech.microsoft.com/cognitiveservices/voices/list",
    headers={"Ocp-Apim-Subscription-Key": key}, timeout=20))
check("Translator", "TRANSLATOR", lambda key, region: requests.post(
    "https://api.cognitive.microsofttranslator.com/translate",
    params={"api-version": "3.0", "from": "en", "to": "hi"}, json=[{"Text": "Hello"}],
    headers={"Ocp-Apim-Subscription-Key": key, "Ocp-Apim-Subscription-Region": region}, timeout=20))
