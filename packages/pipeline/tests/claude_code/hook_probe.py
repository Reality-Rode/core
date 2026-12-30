"""Test hook: save the input, then print a canned reply. Usage: hook_probe.py <log folder> <reply file>"""
import json
from pathlib import Path
import sys
import time
import uuid

event = json.loads(sys.stdin.buffer.read())
# One file per run. Hooks run in parallel, and shared appends can lose entries on Windows.
name = f"{time.time_ns():020}-{uuid.uuid4().hex}.json"
(Path(sys.argv[1]) / name).write_text(json.dumps(event), encoding="utf-8")
setup = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
if setup["reply"] is not None and setup["only_agent"] in (None, event.get("agent_type")):
    print(json.dumps(setup["reply"]))
