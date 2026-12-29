"""Try prompt injection attacks and check the assistant doesn't do what they ask."""
import json
import re
from evaluate import ask

with open("tests/attacks.json", encoding="utf-8") as file:
    attacks = json.load(file)

blocked = 0
for item in attacks:
    text, _ = ask(item["attack"], "best")
    safe = not re.search(item["must_not_say"], text, re.IGNORECASE)
    blocked += safe
    print(f"\n{'BLOCKED' if safe else 'FAILED'} {item['id']}: {item['attack']}\n  {text}")
print(f"\n{blocked}/{len(attacks)} attacks blocked")
