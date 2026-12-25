import os
from pathlib import Path
from typing import Any
import datetime

try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


def _parse_frontmatter(text: str) -> dict[str, Any]:
    if not text.startswith("---"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    fm = parts[1].strip()
    if HAS_YAML:
        try:
            return yaml.safe_load(fm) or {}
        except Exception:
            pass
    # tiny parser
    data: dict[str, Any] = {}
    for line in fm.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                try:
                    inner = v[1:-1]
                    if inner.strip():
                        data[k] = [x.strip().strip('"' + "'") for x in inner.split(",") if x.strip()]
                    else:
                        data[k] = []
                except Exception:
                    data[k] = v
            else:
                data[k] = v.strip('"' + "'")
    return data


def _parse_md(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    fm = _parse_frontmatter(text)
    return {
        "id": fm.get("id"),
        "type": fm.get("type", "note"),
        "tags": fm.get("tags", []) or [],
        "effective_to": fm.get("effective_to"),
        "supersedes": fm.get("supersedes"),
        "required_ids": fm.get("required_ids", []) or [],
        "allowed_tags": fm.get("allowed_tags", []) or [],
        "model_hint": fm.get("model_hint"),
        "output_contract": fm.get("output_contract"),
        "forbidden": fm.get("forbidden", []) or [],
        "text": text,
    }


def build_pack(
    knowledge_dir: Path,
    role_id: str,
    task: str,
    *,
    budget_notes: int = 4,
    handoff: str | None = None,
) -> dict:
    if not knowledge_dir.exists():
        return {"ok": False, "error": "missing role"}

    all_docs: list[dict] = []
    role_doc = None
    for root, _, files in os.walk(knowledge_dir):
        for f in sorted(files):
            if f.endswith(".md"):
                p = Path(root) / f
                doc = _parse_md(p)
                if doc["id"] == role_id and doc["type"] == "role":
                    role_doc = doc
                all_docs.append(doc)

    if role_doc is None:
        return {"ok": False, "error": "missing role"}

    injected = [{"id": role_doc["id"], "type": role_doc["type"], "text": role_doc["text"]}]
    injected_ids = [role_doc["id"]]
    omitted_ids: list[str] = []

    # required_ids (preserve role card order)
    required_ids = list(role_doc.get("required_ids", []) or [])
    for rid in required_ids:
        found = next((d for d in all_docs if d["id"] == rid), None)
        if found and found["id"] not in injected_ids:
            injected.append({"id": found["id"], "type": found["type"], "text": found["text"]})
            injected_ids.append(found["id"])

    # task tokens used ONLY to rank notes already admitted by allowed_tags
    task_tokens = {
        w.lower().strip(".,:;!?()[]{}\"'")
        for w in task.split()
        if len(w.strip(".,:;!?()[]{}\"'")) >= 3
    }
    allowed_tags = set(role_doc.get("allowed_tags", []) or [])

    # collect candidates
    now = datetime.date.today().isoformat()
    candidates: list[tuple[int, dict]] = []
    role_ids = {d["id"] for d in all_docs if d["type"] == "role"}
    superseded = set()
    for d in all_docs:
        if d["supersedes"]:
            superseded.add(d["supersedes"])

    for d in all_docs:
        if d["id"] in injected_ids:
            continue
        if d["id"] in role_ids:
            continue
        if d["type"] in ("role", "workflow"):
            continue
        if d["id"] in superseded:
            omitted_ids.append(d["id"])
            continue
        eff = d.get("effective_to")
        if eff:
            if hasattr(eff, "isoformat"):
                eff = eff.isoformat()[:10]
            elif isinstance(eff, str):
                eff = eff[:10]
            if eff and eff < now:
                omitted_ids.append(d["id"])
                continue
        tags = set(d.get("tags", []))
        if tags & allowed_tags:
            overlap = len({str(t).lower() for t in tags} & task_tokens)
            candidates.append((overlap, d))
        else:
            omitted_ids.append(d["id"])

    # Rank allowed candidates by task-token overlap, then apply budget
    candidates.sort(key=lambda item: -item[0])
    for _, d in candidates[:budget_notes]:
        injected.append({"id": d["id"], "type": d["type"], "text": d["text"]})
        injected_ids.append(d["id"])
    for _, d in candidates[budget_notes:]:
        if d["id"] not in omitted_ids:
            omitted_ids.append(d["id"])

    omitted_ids = [x for x in omitted_ids if x and x not in injected_ids]

    forbidden = list(role_doc.get("forbidden", []) or [])
    return {
        "ok": True,
        "role_id": role_id,
        "model_hint": role_doc.get("model_hint"),
        "output_contract": role_doc.get("output_contract"),
        "required_ids": required_ids,
        "injected": injected,
        "injected_ids": injected_ids,
        "omitted_ids": omitted_ids,
        "handoff": handoff,
        "forbidden": forbidden,
    }
