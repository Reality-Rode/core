"""Regression tests for Studio policy previews with YAML and JSON frontmatter."""

import io
import json
from textwrap import indent

import pytest
import yaml

from pipeline.authoring import main

POLICY_ID = "policy-preview-format"
POLICY_FIELDS = {
    "id": POLICY_ID,
    "type": "policy",
    "title": "Preview format",
    "source": "internal",
    "owner": "team",
    "confidence": 0.9,
    "effective_from": "2026-01-01",
    "tags": ["catalog"],
}
BODY = "\n## Policy\n\nKeep the Markdown body, including this `}` character.  \n"


@pytest.fixture
def preview(tmp_path, monkeypatch, capsys):
    knowledge_dir = tmp_path / "knowledge"
    knowledge_dir.mkdir()
    target = knowledge_dir / f"{POLICY_ID}.md"

    def run(header, *, live=None, newline="\n"):
        if live is not None:
            target.write_bytes(live.encode("utf-8"))
        payload = {
            "kind": "policy",
            "target_id": POLICY_ID,
            "artifact_markdown": f"---\n{header}\n---\n{BODY}".replace("\n", newline),
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        status = main(["--knowledge-dir", str(knowledge_dir), "--evals-dir", str(tmp_path / "evals"), "preview"])
        result = json.loads(capsys.readouterr().out)
        assert status == 0 and result["ok"], result
        assert not (knowledge_dir / "proposals").exists()
        if live is None:
            assert not target.exists()
        else:
            assert target.read_bytes() == live.encode("utf-8")
        diff = result["diffs"][target.name]
        # The small fixtures fit within a single unified diff hunk.
        lines = diff.splitlines(keepends=True)[3:]
        assert not any(line.startswith("@@") for line in lines)
        return "".join(line[1:] for line in lines if line.startswith((" ", "+")))

    return run


def test_preview_new_policy_with_json_header(preview):
    header = json.dumps(POLICY_FIELDS)
    result = preview(header, newline="\r\n")

    assert result == f'---\n{header[:-1]}, "injection_tags": []}}\n---\n{BODY}'
    assert json.loads(result.split("\n---\n")[0][4:]) == {**POLICY_FIELDS, "injection_tags": []}


def test_preview_new_policy_with_block_header(preview):
    header = yaml.safe_dump(POLICY_FIELDS, sort_keys=False).rstrip() + " # keep the catalog tag comment"

    assert preview(header) == f"---\n{header}\ninjection_tags: []\n---\n{BODY}"


def test_preview_preserves_indented_block_header(preview):
    header = indent(yaml.safe_dump(POLICY_FIELDS, sort_keys=False).rstrip(), "  ")

    assert preview(header) == f"---\n{header}\n  injection_tags: []\n---\n{BODY}"


@pytest.mark.parametrize("flow", [False, True], ids=["block", "flow"])
def test_preview_preserves_explicit_yaml_document_end(preview, flow):
    if flow:
        header = json.dumps(POLICY_FIELDS)
        expected_header = f'{header[:-1]}, "injection_tags": []}}'
    else:
        header = yaml.safe_dump(POLICY_FIELDS, sort_keys=False).rstrip()
        expected_header = f"{header}\ninjection_tags: []"
    document_end = "... # explicit YAML document end"

    assert preview(f"{header}\n{document_end}") == f"---\n{expected_header}\n{document_end}\n---\n{BODY}"


@pytest.mark.parametrize("trailing_comma", ["", ","])
def test_preview_flow_header_preserves_comments_and_inherits_tags(preview, trailing_comma):
    live_fields = {**POLICY_FIELDS, "injection_tags": ["zebra", "ant"]}
    live = f"---\n{yaml.safe_dump(live_fields, sort_keys=False)}---\n\nOld body.\n"
    first_fields = json.dumps({key: value for key, value in POLICY_FIELDS.items() if key != "tags"})[:-1]
    header = f"{first_fields},\n  tags: [catalog]{trailing_comma} # catalog tags\n}} # end of policy header"
    result = preview(header, live=live)
    separator = " " if trailing_comma else ", "
    expected_header = header.replace("} # end", f'{separator}"injection_tags": ["ant", "zebra"]}} # end')

    assert result == f"---\n{expected_header}\n---\n{BODY}"
    assert yaml.safe_load(expected_header) == {**POLICY_FIELDS, "injection_tags": ["ant", "zebra"]}


def test_preview_flow_header_preserves_explicit_injection_tags(preview):
    header = json.dumps({**POLICY_FIELDS, "injection_tags": ["zebra", "ant"]})

    assert preview(header) == f"---\n{header}\n---\n{BODY}"
