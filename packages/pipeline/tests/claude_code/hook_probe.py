"""Test hook: log the input, then print a canned reply. Usage: hook_probe.py <log> <reply file>"""
import json
from pathlib import Path
import sys

event = json.loads(sys.stdin.buffer.read())
with open(sys.argv[1], "a", encoding="utf-8") as log:
    log.write(json.dumps(event) + "\n")
setup = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
if setup["reply"] is not None and setup["only_agent"] in (None, event.get("agent_type")):
    print(json.dumps(setup["reply"]))
