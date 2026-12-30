"""Read a single team Guide request from JSON on stdin."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .guide_session import request_guide
from .org_context import resolve_org
from .org_resolver import find_code_root
from .team_directories import match_team


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        'Example stdin: {"action":"search","query":"import"} or '
        '{"action":"read","guide_id":"import","step_id":"validate"}'))
    parser.add_argument("--session", required=True)
    parser.add_argument("--assignment", required=True, help="guides.assignment from admission")
    args = parser.parse_args(argv)
    try:
        root = find_code_root(Path(__file__))
        team = match_team(root, Path.cwd())
        if not team:
            raise ValueError("No team directory")
        raw = sys.stdin.buffer.read(16385)
        if len(raw) > 16384:
            raise ValueError("Guide request exceeds 16 KiB")
        request = json.loads(raw.decode("utf-8"))
        reply = request_guide(resolve_org(root, team.org_id), args.session, args.assignment, request)
    except (ValueError, OSError, sqlite3.Error, RecursionError):
        print('{"error":"Guide request refused. Check the active assignment, IDs and checkpoint version."}')
        return 1
    sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
