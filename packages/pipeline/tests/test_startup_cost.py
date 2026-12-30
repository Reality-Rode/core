import json
from pathlib import Path

import pytest

from pipeline.session_hook import admit_session, build_pack_text, handoff_session
from pipeline.startup_cost import VARIANTS, capture, fingerprint, measure, project


def test_project_real_workflow_receipt_preserves_every_audit_field(tmp_path):
    knowledge = Path(__file__).resolve().parents[3] / "knowledge"
    admit = admit_session("startup", "plan a new feature", knowledge_dir=knowledge, data_dir=tmp_path)
    assert admit["ok"]
    response = handoff_session(
        "startup", "Approved plan with café support.", knowledge_dir=knowledge, data_dir=tmp_path
    )
    assert response["ok"]
    pack = response["pack_text"]
    assert response["omitted_ids"]
    appendix = "\n\n## Not in Scope (Omitted)\n" + "\n".join(
        f"- {note_id}" for note_id in response["omitted_ids"]
    )
    assert pack.endswith(appendix)
    assert "\n## Handoff from Previous Step\nApproved plan with café support." in pack

    expected = pack
    for note_id in response["injected_ids"]:
        heading = f"### {note_id}\n"
        note = expected.split(heading, 1)[1]
        matching_header, delimiter, _ = note.partition("\n---\n\n")
        assert delimiter and matching_header.startswith("---\n")
        assert f"id: {note_id}" in matching_header.splitlines()
        expected = expected.replace(heading + matching_header + "\n---\n\n", heading, 1)

    assert VARIANTS == ("current", "no_front_matter", "no_appendix")
    variants = {variant: project(response, variant) for variant in VARIANTS}
    assert variants["current"] == response
    assert variants["no_front_matter"]["pack_text"] == expected
    assert variants["no_appendix"]["pack_text"] == expected.removesuffix(appendix)
    for result in variants.values():
        assert {key: value for key, value in result.items() if key != "pack_text"} == {
            key: value for key, value in response.items() if key != "pack_text"
        }
        assert result["injected_ids"] is not response["injected_ids"]
    assert response["pack_text"] == pack


def _response(body: str, omitted_ids: list[str]) -> dict:
    return {
        "role_id": "sample-role",
        "workflow_id": "sample-workflow",
        "step": 1,
        "injected_ids": ["sample-role"],
        "omitted_ids": omitted_ids,
        "handoff": None,
        "pack_text": build_pack_text(
            role_id="sample-role",
            workflow_id="sample-workflow",
            step=1,
            forbidden=["sample-forbidden"],
            output_contract="sample contract",
            injected=[{"id": "sample-role", "text": "---\nid: sample-role\ntype: role\n---\n\n" + body}],
            omitted_ids=omitted_ids,
            handoff=None,
        ),
    }


def test_project_keeps_lookalike_markdown_in_body_and_handoff():
    appendix = "\n\n## Not in Scope (Omitted)\n- none"
    example = "Example markdown:\n\n```md\n### example\n---\nid: example\n---" + appendix + "\n```"
    response = _response(example, [])
    # An archived receipt can contain a handoff with literals identical to the
    # renderer's headings. Projection should leave the whole handoff intact.
    handoff = "## Injected Notes\n\n### sample-role\n---\nid: sample-role\n---" + appendix
    rendered_handoff = "\n\n## Handoff from Previous Step\n" + handoff
    response["handoff"] = handoff
    response["pack_text"] = response["pack_text"].removesuffix(appendix) + rendered_handoff + appendix

    trimmed = project(response, "no_appendix")
    assert trimmed["pack_text"].endswith("### sample-role\n" + example + rendered_handoff)
    assert trimmed["handoff"] == handoff
    assert trimmed["omitted_ids"] == []
    assert project(response, "no_front_matter")["pack_text"] == trimmed["pack_text"] + appendix


@pytest.mark.parametrize("modification", ["unknown omitted ID", "duplicate note heading", "unknown handoff"])
def test_project_leaves_ambiguous_layout_intact(modification):
    body = "Body with a quoted-looking note.\n\n### sample-role\n---\nid: sample-role\n---"
    response = _response(body if modification == "duplicate note heading" else "Body", ["omitted"])
    if modification == "unknown omitted ID":
        response["omitted_ids"] = ["different"]
    if modification == "unknown handoff":
        response["handoff"] = "Missing from the pack"
    assert project(response, "no_appendix") == response


def test_project_rejects_unknown_variant():
    with pytest.raises(ValueError, match="Unknown startup variant"):
        project({}, "typo")


def test_capture_preserves_exact_surfaces_and_only_one_cli_json_response():
    instructions = "Instructions\r\nfor café\n"
    command = 'python -B -m pipeline.session_hook admit --task "example"'
    response = {"ok": True, "pack_text": "Café actions:\n- draft\n", "omitted_ids": ["example-id"]}
    surfaces = capture(instructions, command, response)
    stdout = json.dumps(response) + "\n"
    assert surfaces == {"startup": instructions + "\n\n" + command + "\n\n" + stdout, "pack": response["pack_text"]}
    assert json.loads(surfaces["startup"].split("\n\n" + command + "\n\n", 1)[1]) == response


def test_measure_counts_unicode_characters_and_joins_only_exact_token_receipts():
    assert fingerprint("é") == "4a99557e4033c3539de2eb65472017cad5f9557f7a0625a09f1c3f6e2ba69c4c"
    surfaces = {"startup": "é\n", "pack": "é"}
    unknown = measure(surfaces)
    assert unknown == {
        "startup": {"sha256": fingerprint("é\n"), "characters": 2, "tokens": None},
        "pack": {"sha256": fingerprint("é"), "characters": 1, "tokens": None},
    }
    counts = {fingerprint("é"): 1, fingerprint("different surface"): 7}
    assert measure(surfaces, counts) == {**unknown, "pack": {**unknown["pack"], "tokens": 1}}


@pytest.mark.parametrize("bad_count", [True, False, 0, -1, 2.0, "2", None])
def test_measure_rejects_malformed_counts(bad_count):
    with pytest.raises(ValueError, match="positive integers"):
        measure({"startup": "startup", "pack": "pack"}, {fingerprint("pack"): bad_count})


@pytest.mark.parametrize("bad_key", ["not-a-digest", "A" * 64, 123])
def test_measure_rejects_malformed_fingerprints(bad_key):
    with pytest.raises(ValueError, match="SHA-256"):
        measure({"startup": "startup", "pack": "pack"}, {bad_key: 3})
