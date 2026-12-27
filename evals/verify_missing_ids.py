"""Validate a list of 1-based row numbers against a JSON array of task IDs."""
import json
import sys

payload = json.load(sys.stdin)
expected = [i for i, value in enumerate(payload["input"], 1) if not str(value or "").strip()]
try:
    answer = json.loads(payload["answer"])
except ValueError:
    answer = None
ok = isinstance(answer, list) and all(type(i) is int for i in answer) and answer == expected
print(f"{len(payload['input'])} rows checked, {len(expected)} blank IDs. Exact match: {ok}")
sys.exit(0 if ok else 1)
