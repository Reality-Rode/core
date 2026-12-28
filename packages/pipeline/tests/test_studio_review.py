import base64
import hashlib
import json
import re
import struct
import zlib
from copy import deepcopy

import pytest

from pipeline.studio_review import make_review, read_review, validate_frame

PLAN = "8" * 64


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(pixel=b"\x12\x34\x56", *, width=1, color=2, extra=b"", filter_type=0, stream=None):
    header = struct.pack(">IIBBBBB", width, 1, 8, color, 0, 0, 0)
    stream = zlib.compress(bytes([filter_type]) + pixel) if stream is None else stream
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + extra + chunk(b"IDAT", stream) + chunk(b"IEND", b"")


def attempt(index, frames):
    return {
        "plan_id": PLAN,
        "job_id": f"private-job-{index}",
        "run_id": f"{index:032x}",
        "workspace_id": f"{100 + index:032x}",
        "evidence_sha256": digest(f"private-evidence-{index}".encode()),
        "revision": f"{index:040x}",
        "build_sha256": digest(f"private-build-{index}".encode()),
        "frames": [digest(raw) for raw in frames],
        "cost_usd": 12345.6789,
    }


@pytest.fixture
def comparisons():
    images = [png(), png(b"\x14\x15\x16\xff", color=6), png(b"\x21\x43\x65")]
    by_digest = {digest(raw): raw for raw in images}
    pairs = [
        {"pair_id": "t2-r1", "ticket": 2, "A": attempt(1, images[:2]), "B": attempt(2, images[2:])},
        {"pair_id": "t4-r3", "ticket": 4, "A": None, "B": attempt(3, images[:1])},
    ]
    return pairs, by_digest


def public_data(html):
    return json.loads(re.search(r'<script type="application/json" id="review-data">(.*?)</script>', html)[1])


def matched_and_single(payload):
    return sorted(payload["comparisons"], key=lambda comparison: comparison["left"] is None or comparison["right"] is None)


def select(comparison, *, preference="left", reason="Readable during play"):
    return {
        "comparison_id": comparison["comparison_id"],
        "left": {"candidate_id": comparison["left"]["candidate_id"], "accepted": False}
        if comparison["left"] else None,
        "right": {"candidate_id": comparison["right"]["candidate_id"], "accepted": True}
        if comparison["right"] else None,
        "preference": preference,
        "reason": reason,
    }


@pytest.mark.parametrize("side_order", [0, 1])
def test_review_is_blind_and_maps_each_randomized_side(comparisons, monkeypatch, side_order):
    pairs, by_digest = comparisons
    monkeypatch.setattr("pipeline.studio_review.secrets.randbelow", lambda limit: side_order)
    loaded = []

    def load(frame):
        loaded.append(frame)
        return by_digest[frame]

    html, key = make_review(PLAN, pairs, load)
    payload = public_data(html)
    assert set(payload) == {"packet_id", "comparisons", "images"}
    assert payload["packet_id"] == key["packet_id"]
    assert len(loaded) == len(by_digest)
    assert set(map(base64.b64decode, payload["images"])) == set(by_digest.values())
    assert "default-src 'none'" in html
    private_values = [PLAN, *by_digest, "t2-r1", "t4-r3", "private-job-", "12345.6789"]
    private_fields = ("run_id", "workspace_id", "revision", "build_sha256", "evidence_sha256")
    for pair in pairs:
        for arm in ("A", "B"):
            if pair[arm] is not None:
                private_values.extend(pair[arm][field] for field in private_fields)
    for private_value in private_values:
        assert private_value not in html

    pair, single = matched_and_single(payload)
    private = {entry["comparison_id"]: entry for entry in key["comparisons"]}
    private_pair = private[pair["comparison_id"]]
    private_single = private[single["comparison_id"]]
    for side in ("left", "right"):
        assert set(pair[side]) == {"candidate_id", "frames"}
        assert pair[side]["candidate_id"] == private_pair[side]["candidate_id"]
        arm = private_pair[side]["arm"]
        for field in private_fields:
            assert private_pair[side][field] == pairs[0][arm][field]
        assert [digest(base64.b64decode(payload["images"][i])) for i in pair[side]["frames"]] == private_pair[side]["frames"]
    single_side = "right" if side_order == 0 else "left"
    unplayed = "left" if side_order == 0 else "right"
    assert single[unplayed] is private_single[unplayed] is None
    assert private_single[single_side]["arm"] == "B"

    answers = {"schema": 1, "packet_id": payload["packet_id"], "decisions": [select(pair), select(single, preference=None)]}
    left_arm, right_arm = ("A", "B") if side_order == 0 else ("B", "A")
    assert read_review(PLAN, pairs, key, answers) == [
        {"pair_id": "t2-r1", left_arm: False, right_arm: True, "preference": left_arm, "reason": "Readable during play"},
        {"pair_id": "t4-r3", "A": None, "B": single_side == "right", "preference": None, "reason": "Readable during play"},
    ]
    answers["decisions"].pop()
    assert len(read_review(PLAN, pairs, key, answers)) == 1


def test_packet_ids_change_and_old_answers_are_rejected(comparisons):
    pairs, by_digest = comparisons
    html, key = make_review(PLAN, pairs, by_digest.__getitem__)
    data = public_data(html)
    new_html, new_key = make_review(PLAN, pairs, by_digest.__getitem__)
    new_data = public_data(new_html)
    assert data["packet_id"] != new_data["packet_id"]
    pair, _ = matched_and_single(data)
    new_pair, _ = matched_and_single(new_data)
    assert pair["left"]["candidate_id"] != new_pair["left"]["candidate_id"]
    answers = {"schema": 1, "packet_id": data["packet_id"], "decisions": [select(pair)]}
    with pytest.raises(ValueError, match="Stale"):
        read_review(PLAN, pairs, new_key, answers)
    for property_name, replacement in [
        ("run_id", "f" * 32), ("revision", "d" * 40), ("build_sha256", "e" * 64),
        ("workspace_id", "f" * 32), ("evidence_sha256", "f" * 64),
        ("frames", pairs[0]["A"]["frames"][::-1]),
    ]:
        changed = deepcopy(pairs)
        changed[0]["A"][property_name] = replacement
        with pytest.raises(ValueError, match="Stale"):
            read_review(PLAN, changed, key, answers)
    with pytest.raises(ValueError, match="Stale"):
        read_review(PLAN, pairs[:1], key, answers)


def test_shuffled_packet_order_is_independent_of_side_assignment(comparisons, monkeypatch):
    pairs, by_digest = comparisons
    monkeypatch.setattr("pipeline.studio_review.secrets.SystemRandom.shuffle", lambda self, order: order.reverse())
    picks = iter((1, 0))
    monkeypatch.setattr("pipeline.studio_review.secrets.randbelow", lambda limit: next(picks))
    html, key = make_review(PLAN, pairs, by_digest.__getitem__)
    payload = public_data(html)
    single, pair = payload["comparisons"]
    assert [entry["pair_id"] for entry in key["comparisons"]] == ["t4-r3", "t2-r1"]
    assert single["right"] is None
    assert key["comparisons"][1]["left"]["arm"] == "A"
    answers = {
        "schema": 1,
        "packet_id": payload["packet_id"],
        "decisions": [select(pair, preference="right"), select(single, preference=None)],
    }
    assert read_review(PLAN, pairs[::-1], key, answers) == [
        {"pair_id": "t2-r1", "A": False, "B": True, "preference": "B", "reason": "Readable during play"},
        {"pair_id": "t4-r3", "A": None, "B": False, "preference": None, "reason": "Readable during play"},
    ]


@pytest.mark.parametrize("field, bad_value", [
    ("workspace_id", None),
    ("workspace_id", "a" * 31),
    ("workspace_id", "A" * 32),
    ("evidence_sha256", None),
    ("evidence_sha256", "g" * 64),
    ("evidence_sha256", "a" * 65),
])
def test_requires_well_formed_workspace_and_evidence_bindings(comparisons, field, bad_value):
    pairs, by_digest = comparisons
    pairs[0]["A"][field] = bad_value
    with pytest.raises(ValueError, match="candidate evidence"):
        make_review(PLAN, pairs, by_digest.__getitem__)


def test_requires_distinct_candidate_workspaces(comparisons):
    pairs, by_digest = comparisons
    pairs[1]["B"]["workspace_id"] = pairs[0]["A"]["workspace_id"]
    with pytest.raises(ValueError, match="candidate evidence"):
        make_review(PLAN, pairs, by_digest.__getitem__)


def test_rejects_malformed_unknown_and_duplicate_answers(comparisons):
    pairs, by_digest = comparisons
    html, key = make_review(PLAN, pairs, by_digest.__getitem__)
    data = public_data(html)
    pair, single = matched_and_single(data)
    good = select(pair)
    invalid_decisions = [
        {**good, "comparison_id": "a" * 32},
        {**good, "preference": "A"},
        {**good, "preference": None},
        {**good, "reason": "   "},
        {**good, "reason": "é" * 1001},
        {**good, "reason": "😀" * 501},
        {**good, "reason": "\udfff"},
        {**good, "extra": "rejected"},
        {**good, "left": {**good["left"], "accepted": 0}},
        {**good, "left": good["right"]},
        select(single, preference="neither"),
    ]
    answers = {"schema": 1, "packet_id": data["packet_id"], "decisions": []}
    assert read_review(PLAN, pairs, key, answers) == []
    for invalid in [[entry] for entry in invalid_decisions] + [[good, good]]:
        with pytest.raises(ValueError):
            read_review(PLAN, pairs, key, {**answers, "decisions": invalid})
    with pytest.raises(ValueError):
        read_review(PLAN, pairs, key, {**answers, "schema": True})


def test_empty_packet_does_not_read_frame():
    html, key = make_review(PLAN, [], lambda frame: pytest.fail("Unexpected frame read"))
    assert public_data(html)["comparisons"] == []
    assert read_review(PLAN, [], key, {"schema": 1, "packet_id": key["packet_id"], "decisions": []}) == []


def test_full_size_inspection_controls_have_accessible_names(comparisons):
    pairs, by_digest = comparisons
    html, _ = make_review(PLAN, pairs, by_digest.__getitem__)
    for side in ("left", "right"):
        button = re.search(rf'<button [^>]*id="{side}-inspect"[^>]*>', html)[0]
        assert f'aria-label="Inspect {side.title()} capture at full size"' in button
        assert 'aria-haspopup="dialog"' in button
        assert " hidden>" in button
    dialog = re.search(r'<dialog id="capture-dialog" aria-labelledby="inspect-title">(.*?)</dialog>', html, re.DOTALL)[1]
    assert 'id="inspect-title"' in dialog
    assert 'id="close-inspect" autofocus>Close' in dialog
    assert 'id="inspect-scroll" tabindex="0" role="region"' in dialog
    assert re.search(r'<img id="inspect-image"[^>]*>', dialog)[0] == '<img id="inspect-image" alt="">'


def test_review_csp_hashes_allow_the_bundled_styles_and_script_only(comparisons):
    pairs, by_digest = comparisons
    html, _ = make_review(PLAN, pairs, by_digest.__getitem__)
    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html)[1]
    for tag in ("style", "script"):
        source = re.search(rf'<{tag}>(.*?)</{tag}>', html, re.DOTALL)[1]
        inline_hash = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
        assert f"{tag}-src 'sha256-{inline_hash}';" in csp
    assert "default-src 'none'; img-src data:;" in csp


def test_png_validation_checks_digest_structure_payload_and_size():
    raw = png()
    validate_frame(digest(raw), raw)
    with pytest.raises(ValueError, match="digest mismatch"):
        validate_frame("9" * 64, raw)
    invalid_images = [
        raw[:-1], raw + b"trailing", raw[:-5] + bytes([raw[-5] ^ 1]) + raw[-4:],
        png(extra=chunk(b"tEXt", b"Comment\x00private path")), png(color=3), png(width=2049),
        png(width=2), png(filter_type=5), png(stream=b"invalid-zlib"),
        png(stream=zlib.compress(b"\0" * 5000)),
        png(stream=zlib.compress(b"\0\x12\x34\x56") + b"extra"),
        raw + bytes(4 * 1024 * 1024),
    ]
    for image in invalid_images:
        with pytest.raises(ValueError):
            validate_frame(digest(image), image)


def test_review_enforces_frame_and_packet_limits(comparisons, monkeypatch):
    pairs, by_digest = comparisons
    monkeypatch.setattr("pipeline.studio_review._MAX_PACKET_MEDIA_BYTES", 128)
    with pytest.raises(ValueError, match="packet limit"):
        make_review(PLAN, pairs, by_digest.__getitem__)
    pairs[0]["A"]["frames"] = [digest(str(i).encode()) for i in range(9)]
    with pytest.raises(ValueError, match="candidate evidence"):
        make_review(PLAN, pairs, by_digest.__getitem__)
