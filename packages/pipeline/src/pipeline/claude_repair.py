"""Repair the token setup of Claude Code, one agreed change at a time.

It shows every change first. In a terminal it then asks about each one. Anywhere else it changes
nothing until `--apply` names a change, so an agent has to show the list and ask its user.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from typing import Any, Callable

from . import claude_doctor, claude_hook, claude_receiver, claude_usage

_ENDPOINT = "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"


class Refused(Exception):
    """A gap that this command must leave to the owner."""


@dataclass
class Change:
    name: str
    text: str
    apply: Callable[[], str]


def _read(path: Path) -> tuple[bytes | None, dict[str, Any]]:
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return None, {}
    saved = json.loads(content.decode("utf-8-sig"))
    if not isinstance(saved, dict) or not isinstance(saved.get("env", {}), dict):
        raise ValueError("not a settings file")
    return content, saved


def _add(path: Path, before: bytes | None, saved: dict[str, Any], lines: dict[str, str]) -> str:
    """Add the lines and keep everything else. The old file stays beside the new one."""
    path = Path(os.path.realpath(path))  # The settings may be a link to a file elsewhere.
    text = json.dumps({**saved, "env": {**saved.get("env", {}), **lines}}, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    try:
        backup = None
        if before is not None:
            backup = path.with_name(f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}.bak")
            shutil.copy2(path, backup)
            shutil.copymode(path, stream.name)
        if _read(path)[0] != before:
            raise Refused("The settings changed in the meantime. Nothing was saved. Run the repair again.")
        os.replace(stream.name, path)
    except BaseException:
        Path(stream.name).unlink(missing_ok=True)
        raise
    kept = f" The old file is {backup}." if backup else ""
    return f"Added {len(lines)} lines to {path}.{kept} Start a new Claude Code session to use them."


def _settings() -> tuple[int, Change | None]:
    """Return the receiver's port and the change to the personal settings, if one is needed."""
    try:
        path, found = claude_doctor._telemetry()
        before, saved = _read(path)
    except (OSError, ValueError, AttributeError, TypeError):
        raise Refused("Your personal Claude Code settings cannot be read. Correct settings.json first.") from None
    endpoint = found.get(_ENDPOINT)
    port = claude_doctor.local_port(endpoint) if endpoint else claude_usage.PORT
    if port is None:
        raise Refused("Claude Code's telemetry already goes somewhere else. Change that yourself if you own the setting.")
    wanted = claude_usage.settings(port)
    if endpoint:
        wanted[_ENDPOINT] = endpoint
    if other := [name for name in claude_doctor.NEEDED if name in found and found[name] != wanted[name]]:
        raise Refused(f"You already use another value for {', '.join(other)}. Change that yourself if you own the setting.")
    if all(name in found for name in claude_doctor.NEEDED):
        return port, None
    lines = {name: value for name, value in wanted.items() if name not in saved.get("env", {}) and name not in found}
    listed = "\n".join(f"    {name}={value}" for name, value in lines.items())
    return port, Change(
        "settings", f"Add these lines to the env section of {path}, after saving a copy of the file:\n{listed}\n"
        "  Claude Code then reports token counts to this computer only, for every project.",
        lambda: _add(path, before, saved, lines))


def _receiver(org: str, data: Path, data_dir: Path | None, port: int) -> list[Change]:
    ident = claude_receiver.folder_id(data)
    serving = claude_receiver.serving(port)
    if serving == "":
        raise Refused(f"Port {port} is used by another program or an older receiver. If it is the receiver, stop it and try again.")
    if serving not in (None, ident):
        raise Refused(f"A receiver for another organization uses port {port}. One receiver serves one organization. To change "
                      f"it, run this command with that organization and --stop, then run it again for {org}.")
    changes = []
    if serving is None:
        def run() -> str:
            claude_receiver.start(org, port, data_dir)
            if not claude_receiver.wait_until(port, ident):
                raise Refused("The receiver did not start. Start it in a terminal to see why: "
                              f"python -m pipeline.claude_usage --org {org} receive --port {port}")
            return "The receiver is running."

        changes.append(Change("receiver", f"Start the token receiver for {org} in the background, on 127.0.0.1:{port}. It runs "
                              "until the computer restarts or you stop it.", run))
    if claude_receiver.approved_port(data) != port:
        def allow() -> str:
            claude_receiver.approve(data, port)
            return "The receiver may now start by itself."

        changes.append(Change("autostart", f"Let the receiver start by itself when a Claude Code session of {org} begins and it is "
                              "not running. Undo this with --stop.", allow))
    return changes


def _stop(data: Path, port: int) -> int:
    allowed = claude_receiver.approved_port(data)
    claude_receiver.withdraw(data)
    print("The receiver no longer starts by itself.")
    port = allowed or port
    serving = claude_receiver.serving(port)
    if serving is None:
        print("The receiver is not running.")
        return 0
    if serving != claude_receiver.folder_id(data):
        print(f"The program on port {port} is not this organization's receiver, so it was left running.", file=sys.stderr)
        return 1
    claude_receiver.stop(port)
    if not claude_receiver.wait_until(port, None):
        print("The receiver did not stop.", file=sys.stderr)
        return 1
    print("The receiver stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="realityrode.py repair", description="Repair the token setup of Claude Code")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="append", choices=("settings", "receiver", "autostart"), default=[],
                       help="Make this change without a question. Use it only after the user agreed to it")
    group.add_argument("--stop", action="store_true", help="Stop the receiver and no longer start it by itself")
    args = parser.parse_args(argv)
    args.knowledge_dir = args.launcher = None
    try:
        org, data = claude_doctor._records(claude_hook.Adapter(args))
        if args.stop:
            try:
                port = _settings()[0]
            except Refused:
                port = claude_usage.PORT
            return _stop(data, port)
        port, change = _settings()
        changes, refused = [change] if change else [], None
        try:
            changes += _receiver(org, data, args.data_dir, port)
        except Refused as exc:
            refused = str(exc)  # The settings can still be repaired.
        # After a refusal, "Nothing to repair" would say the opposite.
        failed = bool(changes or args.apply or not refused) and _make(changes, args.apply)
        if refused:
            print(f"Not repaired: {refused}", file=sys.stderr)
        return 1 if refused or failed else 0
    except (Refused, OSError, ValueError) as exc:
        print(f"RealityRode: {exc}", file=sys.stderr)
        return 1


def _make(changes: list[Change], agreed: list[str]) -> bool:
    """Show each change and make the ones that the user agrees to. Return whether one failed."""
    asking = not agreed and sys.stdin.isatty()
    open_changes = [change for change in changes if not agreed or change.name in agreed]
    for name in sorted(set(agreed) - {change.name for change in changes}):
        print(f"{name}: Nothing to change.")
    if not changes and not agreed:
        print("Nothing to repair. Run /realityrode:check in a session to confirm that its use is saved.")
    failed = False
    for change in open_changes:
        if not agreed:
            print(f"{change.name}: {change.text}")
        if asking and input("Make this change? [y/N] ").strip().casefold() not in ("y", "yes"):
            print("Left as it is.\n")
        elif asking or agreed:
            try:
                print(change.apply())
            except (Refused, OSError, ValueError) as exc:
                failed = True
                print(f"{change.name} failed: {exc}", file=sys.stderr)
    if open_changes and not asking and not agreed:
        print("\nNothing was changed. To make a change that the user agreed to, add --apply and its name, such as "
              f"--apply {open_changes[0].name}.")
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
