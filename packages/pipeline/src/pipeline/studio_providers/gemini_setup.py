"""One-time, consented installation for the local desktop owner."""

from __future__ import annotations

import json
import os
import tempfile
import time

from .. import operator_store as store
from . import gemini

_next_prompt = 0.0


def _owner_approves(project: str, client_id: str) -> bool:
    """Get consent in the worker's desktop session, outside the web page.

    Other OS users can reach a loopback port. Neither a browser checkbox nor
    the authoring bearer establishes control of the worker's OS profile.
    """
    global _next_prompt
    if time.monotonic() < _next_prompt:
        return False
    approved = False
    try:
        import tkinter as tk
        from tkinter import ttk

        window = tk.Tk()
        try:
            def approve() -> None:
                nonlocal approved
                approved = True
                window.quit()

            window.title("RealityRode · Gemini setup")
            window.resizable(False, False)
            window.protocol("WM_DELETE_WINDOW", window.quit)
            window.bind("<Escape>", lambda event: window.quit())
            panel = ttk.Frame(window, padding=18)
            panel.pack()
            ttk.Label(panel, wraplength=415, text=(
                "Install this Gemini client for all organizations on this desktop? "
                "Approve only if you started setup and recognize this Google Cloud project."
            )).pack(anchor="w")
            ttk.Label(panel, text=f"Project  {project}\nClient  {client_id}", wraplength=415).pack(anchor="w", pady=12)
            ttk.Button(panel, text="Install", command=approve).pack(side="right")
            cancel = ttk.Button(panel, text="Cancel", command=window.quit)
            cancel.pack(side="right", padx=8)
            cancel.focus_set()
            # The worker has a 75 second watchdog. A closed or unanswered
            # prompt must not reset the worker or interrupt another account.
            window.after(45_000, window.quit)
            window.mainloop()
        finally:
            window.destroy()
    except (ImportError, RuntimeError, OSError):
        raise ValueError("REFUSE_GEMINI_DESKTOP") from None
    except tk.TclError:
        raise ValueError("REFUSE_GEMINI_DESKTOP") from None
    finally:
        # Limit repeated prompts from other processes on the same host.
        _next_prompt = time.monotonic() + 15
    return approved


def install_client(org: str, payload: dict) -> dict:
    if org != "default":
        raise ValueError("REFUSE_ORGANIZATION")
    if payload.keys() != {"consent", "client"} or payload["consent"] is not True:
        raise ValueError("REFUSE_REQUEST")
    if gemini.client_managed():
        raise ValueError("REFUSE_GEMINI_MANAGED")
    # The UI forwards only the desktop registration. Never save arbitrary
    # uploaded fields, authorization endpoints, API keys or account tokens.
    client = payload["client"]
    if not isinstance(client, dict) or client.keys() != {"installed"}:
        raise ValueError("REFUSE_GEMINI_CLIENT")
    fields = client["installed"]
    if not isinstance(fields, dict) or fields.keys() - {"client_id", "project_id", "client_secret"}:
        raise ValueError("REFUSE_GEMINI_CLIENT")
    try:
        config = gemini._parse_config(client)
    except ValueError:
        raise ValueError("REFUSE_GEMINI_CLIENT") from None
    output = {"client_id": config.client_id, "project_id": config.project}
    if config.secret is not None:
        output["client_secret"] = config.secret
    raw = json.dumps({"installed": output}, separators=(",", ":")).encode("ascii")
    try:
        target = gemini._client_path()
        directory = target.parent
        store._plain_directory(directory.parent)
        if any(store._checkout_or_org(path) for path in directory.parents):
            raise ValueError("Unsafe profile")
        if os.path.lexists(target):
            raise FileExistsError
    except FileExistsError:
        raise ValueError("REFUSE_GEMINI_EXISTS") from None
    except (ValueError, OSError):
        raise ValueError("REFUSE_GEMINI_INSTALL") from None
    if not _owner_approves(config.project, config.client_id):
        raise ValueError("REFUSE_GEMINI_OWNER")
    try:
        store._plain_directory(directory.parent)
        if any(store._checkout_or_org(path) for path in directory.parents):
            raise ValueError("Unsafe profile")
        store._private_directory(directory)
        if store._checkout_or_org(directory):
            raise ValueError("Unsafe profile")
        # Write privately first. Publish atomically without replacing an
        # existing client, even if another installer wins the race.
        descriptor, temporary = tempfile.mkstemp(prefix=".gemini-", dir=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                staged = directory / os.path.basename(temporary)
                if not os.path.samestat(os.fstat(stream.fileno()), store._stat(staged, private=True)):
                    raise ValueError("Unsafe file")
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "nt":
                os.rename(staged, target)  # Windows rename fails if the target exists.
            else:
                os.link(staged, target, follow_symlinks=False)
        finally:
            if os.path.lexists(temporary):
                os.unlink(temporary)
        if os.name != "nt":
            store._sync_directory(directory)
    except FileExistsError:
        raise ValueError("REFUSE_GEMINI_EXISTS") from None
    except (ValueError, OSError):
        raise ValueError("REFUSE_GEMINI_INSTALL") from None
    return {"installed": True}
