"""Project and measure the user-visible session hook startup receipt."""

from copy import deepcopy
from hashlib import sha256
import json
import re


VARIANTS = ("current", "no_front_matter", "no_appendix")

_NOTES = "\n\n## Injected Notes\n"
_HANDOFF = "\n\n## Handoff from Previous Step\n"
_OMITTED = "\n\n## Not in Scope (Omitted)\n"
_NOTE_HEADING = re.compile(r"(?:^|(?<=\n\n))### ([^\n]+)\n")
_METADATA_LINE = re.compile(r"(?:[A-Za-z_][\w-]*:|[ \t]+|-[ \t]+|#).*")
_FINGERPRINT = re.compile(r"[a-f0-9]{64}")


def _strip_front_matter(note: str, note_id: str) -> str:
    header, closing_delimiter, body = note.partition("\n---\n")
    lines = header.split("\n")
    if (
        closing_delimiter
        and lines[0] == "---"
        and [line for line in lines[1:] if line.startswith("id:")] == [f"id: {note_id}"]
        and all(not line or _METADATA_LINE.fullmatch(line) for line in lines[1:])
    ):
        return body.removeprefix("\n")
    return note


def project(response: dict, variant: str) -> dict:
    """Copy the receipt and change only renderer metadata in its rendered pack.

    Leave unfamiliar layouts alone. The audited IDs and handoff delimit the
    renderer's sections, even when note bodies or handoffs contain examples.
    """
    if variant not in VARIANTS:
        raise ValueError(f"Unknown startup variant: {variant}")
    result = deepcopy(response)
    if variant == "current":
        return result

    pack = response.get("pack_text")
    injected = response.get("injected_ids")
    omitted = response.get("omitted_ids")
    if (
        not isinstance(pack, str)
        or not isinstance(injected, list)
        or not injected
        or not isinstance(omitted, list)
        or any(not isinstance(note_id, str) or "\n" in note_id for note_id in injected + omitted)
    ):
        return result

    header, notes_marker, notes = pack.partition(_NOTES)
    role_line = (
        f"Role: {response.get('role_id')} | Workflow: {response.get('workflow_id')}"
        f" | Step: {response.get('step')}"
    )
    header_lines = header.split("\n")
    if (
        not notes_marker
        or header_lines[0] != role_line
        or len(header_lines) < 3
        or not header_lines[1].startswith("Forbidden actions: ")
        or not header_lines[2].startswith("Output contract: ")
    ):
        return result

    appendix = _OMITTED + "\n".join(f"- {note_id}" for note_id in (omitted or ["none"]))
    if not notes.endswith(appendix):
        return result
    notes = notes.removesuffix(appendix)

    handoff = ""
    handoff_value = response.get("handoff")
    step = response.get("step")
    if type(step) is int and step > 0 and isinstance(handoff_value, str) and handoff_value.strip():
        handoff = _HANDOFF + handoff_value.strip()
        if not notes.endswith(handoff):
            return result
        notes = notes.removesuffix(handoff)
    elif _HANDOFF in notes:
        return result

    headings = [match for match in _NOTE_HEADING.finditer(notes) if match[1] in injected]
    if [match[1] for match in headings] != injected or headings[0].start() != 0:
        return result

    parts = [header, notes_marker]
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(notes)
        parts.extend((heading[0], _strip_front_matter(notes[heading.end():end], heading[1])))
    parts.append(handoff)
    if variant == "no_front_matter":
        parts.append(appendix)
    result["pack_text"] = "".join(parts)
    return result


def capture(instructions: str, command: str, response: dict) -> dict[str, str]:
    """Join instructions, visible command, and session hook stdout with blank lines.

    Preserve each supplied string as-is and include the CLI's JSON line once.
    The pack surface is the rendered text by itself.
    """
    return {
        "startup": f"{instructions}\n\n{command}\n\n{json.dumps(response)}\n",
        "pack": response["pack_text"],
    }


def fingerprint(text: str) -> str:
    """Return the lowercase SHA-256 digest of the exact UTF-8 surface."""
    return sha256(text.encode("utf-8")).hexdigest()


def measure(
    surfaces: dict[str, str], counts: dict[str, int] | None = None
) -> dict[str, dict[str, str | int | None]]:
    """Measure each surface with optional token counts for exact fingerprints."""
    if counts is None:
        counts = {}
    for digest, count in counts.items():
        if not isinstance(digest, str) or not _FINGERPRINT.fullmatch(digest):
            raise ValueError("Token count keys must be lowercase SHA-256 fingerprints")
        if type(count) is not int or count <= 0:
            raise ValueError("Token counts must be positive integers")

    measurements = {}
    for surface in ("startup", "pack"):
        text = surfaces[surface]
        digest = fingerprint(text)
        measurements[surface] = {
            "sha256": digest,
            "characters": len(text),
            "tokens": counts.get(digest),
        }
    return measurements
