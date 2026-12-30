"""One still should follow its relevant step without leaking into JSON prompts."""
import base64
import json
import struct
import zlib
from types import SimpleNamespace

import pytest

from knowledge import mcp_server
from pipeline import guide_fetch
from pipeline.guide_images import draft_from_sources
from pipeline.guide_session import request_guide
from pipeline.session_hook import admit_session
from test_guide_session import scope
from test_studio_guides import studio
from test_workflow_guides import setup, managed, FixtureConnection, provider_binding, submit


def _chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data)))


def still():
    raw = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
           + _chunk(b"tEXt", b"Note\0private-editor-data")
           + _chunk(b"IDAT", zlib.compress(b"\0\xff\x00\x80")) + _chunk(b"IEND", b""))
    return {"name": "gasket-fit.jpg", "kind": "image", "text": base64.b64encode(raw).decode("ascii")}


def test_similarly_named_images_are_not_attached_to_the_wrong_step():
    lesson = {"name": "manual.md", "kind": "markdown",
              "text": "# Damaged\n1. Inspect broken-gasket-fit.jpg and gasket-fit.jpg.bak.\n"
                      "# Correct\n1. Compare with stills/gasket-fit.jpg."}
    doc = draft_from_sources([lesson, still()], guide_id="fit", team_id="review")
    assert "visual-1" not in doc["steps"][0]["section_ids"]
    assert "visual-1" in doc["steps"][1]["section_ids"]


def test_combined_web_lesson_captions_and_visual(studio, monkeypatch):
    _, request = studio
    url = "https://example.org/lesson/"
    page = {"name": "lesson", "url": url, "kind": "html",
            "text": '<article><h1>Seat gasket</h1><ol><li>Inspect the rim.</li></ol>'
                    '<img src="gasket-fit.jpg" alt="Front view"></article>'}
    monkeypatch.setattr(guide_fetch, "_fetch", lambda *a: page)
    caption = {"name": "fit.vtt", "kind": "captions",
               "text": "WEBVTT\n\n00:00.000 --> 00:02.000\nAlign the outer ring."}
    doc = request("import", guide_id="ref", urls=[url], sources=[caption, still()])["document"]
    assert doc["sections"][-1]["section_id"] in doc["steps"][0]["section_ids"]
    assert "outer ring" in json.dumps(doc["steps"])
    clean = base64.b64decode(doc["sections"][-1]["image_png"])
    assert clean.startswith(b"\x89PNG") and b"private-editor-data" not in clean
    assert not request("list")["guides"]
    doc["sections"][-1]["image_png"] = base64.b64encode(b"not an image").decode("ascii")
    with pytest.raises(ValueError, match="PNG"):
        request("save", document=doc, expected_version=0)


@pytest.mark.asyncio
async def test_mcp_returns_the_still_only_for_the_current_assignment(scope, monkeypatch):
    org, args, lib = scope
    doc = draft_from_sources([still()], guide_id="reference", team_id="catalog")
    lib.publish("reference", lib.save(doc, 0)["version"])
    admission = admit_session("visual", "compare gasket fit", **args)
    assert admission["guide_context"]["image_section_id"] == "visual-1"
    assert "iVBOR" not in json.dumps(admission)
    assignment = admission["guides"]["assignment"]
    arguments = {"action": "read", "guide_id": "reference", "section_id": "visual-1"}
    text_only = request_guide(org, "visual", assignment, arguments)
    assert "image_png" not in text_only
    monkeypatch.setattr(mcp_server, "_BOUND_ORG", org)
    params = SimpleNamespace(name="guide", arguments={**arguments, "assignment": assignment, "session": "visual"})
    reply = await mcp_server.on_call_tool(None, params)
    assert reply.content[1].type == "image"
    assert reply.content[1].data == doc["sections"][0]["image_png"]
    assert "iVBOR" not in reply.content[0].text
    lib.withdraw("reference", 2)
    denied = await mcp_server.on_call_tool(None, params)
    assert denied.is_error and len(denied.content) == 1


def test_managed_context_delivers_one_still_out_of_band(setup):
    controller, lib, run = setup
    doc = draft_from_sources([still()], guide_id="a-visual", team_id="catalog")
    doc["links"] = [{"workflow_id": "managed", "step_id": "first"}]
    lib.publish(doc["guide_id"], lib.save(doc, 0)["version"])

    class Connection(FixtureConnection):
        def run_turn(self, *, validate_result, task_input, before_send, images, **kwargs):
            before_send()
            assert len(images) == 1 and images[0].startswith(b"\x89PNG")
            assert json.loads(task_input)["guide_image"]["section_id"] == "visual-1"
            assert "iVBOR" not in task_input + kwargs["role_pack"]
            return {"result": validate_result(submit("verified")),
                    "usage": {"status": "available", "input_tokens": 11, "output_tokens": 2}}
    controller.codex_connection = lambda binding: Connection(True)
    controller.dispatch("job", expected_version=run["version"],
                        provider=provider_binding("default", "codex-local", "fixture"))
    assert "iVBOR" not in json.dumps(controller.inspect("job"))
