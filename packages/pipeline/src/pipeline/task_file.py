"""Write a ready-to-send task file for an assistant that RealityRode cannot reach, such as Grok Bot.

The job is admitted here first, so it has a role and a record. The file carries the role's instructions,
because the assistant has no RealityRode hooks. Nothing is sent and no model is called.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import yaml

from . import studio_worktrees
from .claude_hook import Adapter, HookError
from .org_context import resolve_org
from .org_resolver import find_code_root, select_org
from .orgs import GAME_STUDIO_TEMPLATE
from .redaction import redact_text

_LABEL = 120
# These sections only offer RealityRode commands, which the assistant cannot run.
_COMMAND_SECTIONS = re.compile(r"\n\n## (?:Reusable role feedback|Methods)\n.*?(?=\n\n## |\Z)", re.DOTALL)


def _git(repo: Path, *arguments: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(repo), *arguments], capture_output=True, encoding="utf-8",
                              errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Git could not be run") from None
    if done.returncode:
        raise ValueError(f"Git found no answer for: git {' '.join(arguments)}")
    return done.stdout.strip()


def _new_file(path: Path, name: str, project: Path) -> Path:
    path = path.expanduser().resolve()
    if path.is_relative_to(project):
        raise ValueError(f"{name} must be outside the project folder, or the Git check counts it as a change")
    if path.exists():
        raise ValueError(f"{name} already exists: {path}")
    if not path.parent.is_dir():
        raise ValueError(f"The folder for {name} does not exist: {path.parent}")
    return path


def _check_organization(selected: str | None, repo: Path, project: Path) -> str | None:
    """A named organization checks its own repository, or a Studio project's worktree. A job elsewhere would go unchecked.

    Return a warning if the folder's team belongs to another organization than the saved one. Admission follows the team.
    """
    from .session_hook import _session_route

    root, asked = find_code_root(), selected or os.environ.get("RR_ORG")
    saved = name = select_org(selected, pointer=Path.home() / ".reality-rode" / "active-org")
    if route := _session_route(root, repo, asked):
        if asked and asked != route.org_id:
            raise ValueError(f"This folder belongs to the organization {route.org_id}, not {asked}")
        name = route.org_id
    if name == "default":
        return None
    org = resolve_org(root, name)
    target = org.target_repo_root.resolve()
    studio = org.manifest and org.manifest.template and org.manifest.template.id == GAME_STUDIO_TEMPLATE
    if target != project and not (studio and studio_worktrees.find(target, project) == project):
        places = f"{target} and its Git worktrees" if studio else target
        raise ValueError(f"The organization {name} checks edits only in {places}. Use such a folder as --repo")
    if saved not in ("default", name):
        return f"This folder belongs to the organization {name}, so the job is recorded there and not in {saved}."
    return None


def _limits(reply: dict[str, Any]) -> str:
    paths = reply.get("assigned_paths")
    if "edit-code" in reply["forbidden"] and not reply.get("docs_only") or paths == []:
        return "This job is read-only. Do not change, add or delete any project file."
    if paths:
        return "Change only these files and folders: " + ", ".join(f"`{path}`" for path in paths) + "."
    return "Change only what the task needs."


def compose(reply: dict[str, Any], *, task: str, project: Path, commit: str, base: str | None, result: Path) -> str:
    """Put the assignment first, so a cut-off file loses the end of the instructions and shows it."""
    pack = _COMMAND_SECTIONS.sub("", reply["pack_text"])
    review = f"- Review the changes from commit `{base}` to commit `{commit}`.\n" if base else ""
    text = f"""# Task

{task}

## Before you start

- This file ends with a line that starts with "End of task file" and has a code. If it is missing, the file was cut off. Stop and say so.
- Your role is `{reply['role_id']}`. Follow the role instructions below.
- You have no RealityRode commands. Skip steps that ask you to run one. All other rules still apply.
- If a rule tells you to ask the user or the lead and you can't, stop that part and write the question in your result.

## Where to work

- Project folder: `{project}`
- Commit: `{commit}`
{review}- If you can't open that folder, use your own copy at the same commit. If you can't get that commit, stop and say so.
- {_limits(reply)}
- Do not commit, push, merge, publish or send anything.

## Your result

Save it as a new file: `{result}`

- First copy the last line of this file exactly. It shows that you read the whole file.
- Then write one line that says whether the task is finished, partly finished or blocked.
- Give the file and line for each finding or change.
- Say what you checked, how you checked it and what you could not check.
- If you changed files in your own copy, include the complete `git diff`.
- If you can't save the file, put the complete result in your last message and say that it was not saved.

# Role instructions

{pack}

"""
    # The assistant can only know this code from the end of the file.
    return f"{text}End of task file {hashlib.sha256(text.encode()).hexdigest()[:8]}\n"


def pointer(file: Path, result: Path) -> str:
    """The message to send, short enough for an application that cuts off long ones."""
    return (f'Read the whole file `{file}` on this computer and do the task in it. '
            'It ends with a line that starts with "End of task file". If you can\'t open it or that line is missing, stop and say so. '
            f"Save your result as a new file, starting with an exact copy of that last line: `{result}`")


def write(args: argparse.Namespace) -> dict[str, Any]:
    task = args.task
    if task == "-":
        try:
            task = sys.stdin.buffer.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Send the task as UTF-8 text") from None
    task = task.strip()
    if not task:
        raise ValueError("The task is empty")
    if redact_text(task) != task:
        raise ValueError("The task seems to contain a password or key. Remove it, because the file leaves this computer")
    if args.limit is not None and args.limit < 1:
        raise ValueError("--limit must be at least 1")

    project = Path(_git(args.repo, "rev-parse", "--show-toplevel")).resolve()
    commit = _git(project, "rev-parse", "--verify", "HEAD")
    base = None
    if args.base:
        base = _git(project, "rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}")
        # Commits added to that branch since the work started are not part of the work.
        base = _git(project, "merge-base", base, commit)
    out, result = _new_file(args.out, "--out", project), _new_file(args.result, "--result", project)
    if os.path.normcase(out) == os.path.normcase(result):
        raise ValueError("--out and --result must be different files")
    other_organization = _check_organization(args.org, args.repo, project)

    adapter = Adapter(SimpleNamespace(
        org=args.org, data_dir=args.data_dir, knowledge_dir=args.knowledge_dir, launcher=None))
    if adapter.harness("show", f"--session={args.session}", f"--repo={args.repo}").get("ok"):
        raise ValueError("This session name is in use. Choose a new one for each task file")
    options = [f"--{name.replace('_', '-')}={value}" for name in ("assigned_paths", "reviews", "work_item", "submission")
               if (value := getattr(args, name)) is not None]
    label = args.label or task.splitlines()[0][:_LABEL]
    reply = adapter.harness("admit", f"--session={args.session}", f"--provider={args.provider}", f"--task={task}",
                            f"--label={label}", f"--repo={args.repo}", "--auto-role", *options)
    if not reply.get("ok"):
        raise ValueError(str(reply.get("error") or "The job was not admitted"))
    if reply.get("managed") or not reply.get("pack_text"):
        raise ValueError("This organization uses managed workflows, which cannot be sent to another assistant")

    # A team directory can also choose the repository, and only admission knows which.
    state = json.loads(Path(reply["session_file"]).read_text(encoding="utf-8"))
    checked = (state.get("git_baseline") or {}).get("worktree_root")
    if not checked or Path(checked).resolve() != project:
        raise ValueError(f"The job was admitted, but its edits would be checked in {checked or 'no folder'}, not in "
                         "--repo. No file was written. Use that folder and a new session name")

    text = compose(reply, task=task, project=project, commit=commit, base=base, result=result)
    try:
        with out.open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except OSError as exc:
        raise ValueError(f"The job was admitted, but the file was not saved: {exc.strerror}. "
                         "Try again with a new session name") from None

    warnings = [other_organization] if other_organization else []
    if args.limit is not None and len(text) > args.limit:
        warnings.append(f"The file has {len(text)} characters, over your limit of {args.limit}. It may be cut off. "
                        "Send the short `message` instead of its text.")
    if _git(project, "status", "--porcelain"):
        warnings.append("The project has uncommitted changes. An assistant that uses its own copy will not see them.")
    if "edit-code" not in reply["forbidden"] and "assigned_paths" not in reply:
        warnings.append("This role may edit any file in the project. Use --assigned-paths to limit it.")
    if note := reply.get("shared_checkout_note"):
        warnings.append(note)
    return {"session": args.session, "org_id": reply["org_id"], "role_id": reply["role_id"], "model_hint": reply.get("model_hint"),
            "message": pointer(out, result), "file": str(out), "characters": len(text),
            "last_line": text.splitlines()[-1], "result": str(result), "commit": commit, "warnings": warnings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.task_file", description=__doc__)
    parser.add_argument("--session", required=True, help="A new name for this job")
    parser.add_argument("--provider", required=True, help="The assistant's model provider, such as xai")
    parser.add_argument("--task", required=True, help="The task text, or - to read it from standard input")
    parser.add_argument("--label", help="Name to save in the record. Defaults to the first line of the task")
    parser.add_argument("--repo", type=Path, required=True, help="A Git worktree used only for this job")
    parser.add_argument("--base", help="Ask for a review of the changes made since the work left this branch or commit")
    parser.add_argument("--assigned-paths", help="Files or folders the assistant may change, separated by commas")
    parser.add_argument("--result", type=Path, required=True, help="Where the assistant must save its result")
    parser.add_argument("--out", type=Path, required=True, help="Where to save the task file")
    parser.add_argument("--limit", type=int, help="Warn if the task file has more characters than this")
    parser.add_argument("--reviews", metavar="AUTHOR_SESSION", help="Review this session's latest recorded turn")
    parser.add_argument("--work-item", help="Job name shared by every review of the same work")
    parser.add_argument("--submission", help="Files or folders to review")
    parser.add_argument("--org")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--knowledge-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        out = write(args)
    except (HookError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": redact_text(str(exc))}))
        return 1
    except yaml.YAMLError:
        print(json.dumps({"ok": False, "error": "An organization's settings file is not valid YAML"}))
        return 1
    print(json.dumps({"ok": True, **out}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
