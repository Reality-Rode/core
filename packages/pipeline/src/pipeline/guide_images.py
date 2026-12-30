"""Bounded Guide stills. Do not fetch the links in imported material."""
from __future__ import annotations

import base64
import binascii
import re
from pathlib import PureWindowsPath

from knowledge.guides import json_size

from .workflow_media import convert_media

PNG_LIMIT = 220 * 1024


def normalize_png(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 4 * ((PNG_LIMIT + 2) // 3):
        raise ValueError("A Guide image must be a PNG of at most 220 KiB.")
    try:
        raw = base64.b64decode(value, validate=True)
        clean = convert_media("reference.png", raw)
    except (binascii.Error, ValueError):
        raise ValueError("Choose a valid static PNG that fits the Guide image limit.") from None
    return base64.b64encode(clean).decode("ascii")


def draft_from_sources(sources: list[dict], *, guide_id: str, team_id: str) -> dict:
    from knowledge.guide_import import build_guide

    text = [source for source in sources if source["kind"] != "image"]
    doc = (build_guide(text, guide_id=guide_id, team_id=team_id) if text else {
        "guide_id": guide_id, "team_id": team_id, "owner": team_id, "tags": [], "links": [],
        "title": "Visual inspection", "description": "Compare the work against the reference images.",
        "steps": [], "sections": [],
    })
    for number, source in enumerate((s for s in sources if s["kind"] == "image"), 1):
        name = PureWindowsPath(source["name"]).name
        if not name or len(name.encode()) > 512 or any(ord(c) < 32 for c in name):
            raise ValueError("Give the uploaded image a descriptive filename.")
        label = re.sub(r"[_-]+", " ", PureWindowsPath(name).stem).strip() or f"Image {number}"
        label = label.encode()[:120].decode("utf-8", "ignore")
        section_id = f"visual-{number}"
        # Associate a local still with the exact file mentioned in the lesson.
        # A single image can support several steps, without copying its pixels.
        filename = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\w)")
        named = {s["section_id"] for s in doc["sections"]
                 if "image_png" not in s and filename.search(s["body"])}
        linked = [step for step in doc["steps"] if named.intersection(step["section_ids"])]
        doc["sections"].append({
            "section_id": section_id, "title": label, "image_png": normalize_png(source["text"]),
            "body": f"Uploaded reference image: {name}\nInspect the image alongside the current work.",
        })
        for step in linked:
            step["section_ids"].append(section_id)
        if not linked:
            doc["steps"].append({
                "step_id": f"compare-{number}", "title": f"Compare {label}",
                "action": f"Inspect {name} and compare the corresponding view of the work.",
                "success_check": "Identify the visual features that match and record any differences.",
                "failure_guidance": "Mark this step blocked if the view or comparison criteria are missing.",
                "section_ids": [section_id],
            })
    if json_size(doc) > 8 * 1024 * 1024:
        raise ValueError("The generated draft exceeds 8 MiB. Import fewer sources at a time.")
    return doc
