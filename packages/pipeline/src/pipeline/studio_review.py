"""Create a standalone blind director review and validate its returned decisions."""

import base64
import hashlib
import json
import re
import secrets
import struct
import zlib
from collections.abc import Callable

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_MAX_IMAGE_SIDE = 2048
_MAX_PACKET_MEDIA_BYTES = 64 * 1024 * 1024
_MAX_FRAMES = 8
_MAX_REASON = 1000
_SIDES = ("left", "right")
_ARMS = ("A", "B")


def _hex(value: object, length: int) -> bool:
    return isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", value) is not None


def _require_keys(value: object, keys: set[str], name: str) -> None:
    if not isinstance(value, dict) or value.keys() != keys:
        raise ValueError(f"Invalid {name}")


def validate_frame(digest: str, raw: bytes) -> None:
    """Verify a bounded, metadata-free RGB/RGBA PNG and its raw SHA-256 digest."""
    if not _hex(digest, 64) or not isinstance(raw, bytes):
        raise ValueError("Invalid frame input")
    if len(raw) > _MAX_IMAGE_BYTES or not raw.startswith(_PNG_SIGNATURE):
        raise ValueError("Frame must be a PNG of 4 MiB or less")
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Frame digest mismatch")

    offset = len(_PNG_SIGNATURE)
    compressed = bytearray()
    row_length = height = 0
    while offset + 12 <= len(raw):
        length, kind = struct.unpack_from(">I4s", raw, offset)
        end = offset + 8 + length
        if end + 4 > len(raw):
            raise ValueError("Truncated PNG chunk")
        if zlib.crc32(raw[offset + 4 : end]) != struct.unpack_from(">I", raw, end)[0]:
            raise ValueError("Invalid PNG checksum")
        data = raw[offset + 8 : end]

        if offset == len(_PNG_SIGNATURE):
            if kind != b"IHDR" or length != 13:
                raise ValueError("Invalid PNG header")
            width, height, depth, color, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", data
            )
            if not (
                1 <= width <= _MAX_IMAGE_SIDE
                and 1 <= height <= _MAX_IMAGE_SIDE
                and depth == 8
                and color in (2, 6)
                and (compression, filtering, interlace) == (0, 0, 0)
            ):
                raise ValueError("PNG must be noninterlaced 8-bit RGB or RGBA, up to 2048 × 2048")
            row_length = 1 + width * (3 if color == 2 else 4)
        elif kind == b"IDAT":
            compressed.extend(data)
        elif kind == b"IEND":
            if length or not compressed or end + 4 != len(raw):
                raise ValueError("Invalid PNG ending")
            break
        else:
            raise ValueError("PNG must contain only IHDR, IDAT and IEND chunks")
        offset = end + 4
    else:
        raise ValueError("Missing PNG ending")

    expected = height * row_length
    stream = zlib.decompressobj()
    try:
        scanlines = stream.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError("Invalid PNG image data") from exc
    if not stream.eof or stream.unused_data or len(scanlines) != expected:
        raise ValueError("Invalid PNG image data length")
    if any(filter_type > 4 for filter_type in scanlines[::row_length]):
        raise ValueError("Invalid PNG scanline filter")


def _pair_bindings(plan_id: str, pairs: list[dict]) -> dict:
    if not _hex(plan_id, 64) or not isinstance(pairs, list) or len(pairs) > 18:
        raise ValueError("Invalid review plan or pairs")
    bindings = {}
    job_ids = set()
    run_ids = set()
    workspace_ids = set()
    for pair in pairs:
        _require_keys(pair, {"pair_id", "ticket", *_ARMS}, "review pair")
        pair_id, ticket = pair["pair_id"], pair["ticket"]
        if (
            type(ticket) is not int
            or not 1 <= ticket <= 6
            or not isinstance(pair_id, str)
            or re.fullmatch(f"t{ticket}-r[1-3]", pair_id) is None
            or pair_id in bindings
        ):
            raise ValueError("Invalid or duplicate review pair")
        if all(pair[arm] is None for arm in _ARMS):
            raise ValueError("A review pair needs at least one candidate")
        candidates = {}
        for arm in _ARMS:
            attempt = pair[arm]
            if attempt is None:
                candidates[arm] = None
                continue
            if not isinstance(attempt, dict) or attempt.get("plan_id") != plan_id:
                raise ValueError("Candidate does not match the review plan")
            job_id, run_id = attempt.get("job_id"), attempt.get("run_id")
            workspace_id = attempt.get("workspace_id")
            evidence_sha256 = attempt.get("evidence_sha256")
            revision, build = attempt.get("revision"), attempt.get("build_sha256")
            frames = attempt.get("frames")
            if (
                not isinstance(job_id, str)
                or not job_id
                or job_id in job_ids
                or not _hex(run_id, 32)
                or run_id in run_ids
                or not _hex(workspace_id, 32)
                or workspace_id in workspace_ids
                or not _hex(evidence_sha256, 64)
                or not _hex(revision, 40)
                or not _hex(build, 64)
                or not isinstance(frames, list)
                or not 1 <= len(frames) <= _MAX_FRAMES
                or not all(_hex(frame, 64) for frame in frames)
                or len(set(frames)) != len(frames)
            ):
                raise ValueError("Invalid or duplicate candidate evidence")
            job_ids.add(job_id)
            run_ids.add(run_id)
            workspace_ids.add(workspace_id)
            candidates[arm] = {
                "arm": arm,
                "job_id": job_id,
                "run_id": run_id,
                "workspace_id": workspace_id,
                "evidence_sha256": evidence_sha256,
                "revision": revision,
                "build_sha256": build,
                "frames": list(frames),
            }
        bindings[pair_id] = candidates
    return bindings


def make_review(plan_id: str, pairs: list[dict], read_frame: Callable[[str], bytes]) -> tuple[str, dict]:
    """Return the portable HTML and the operator-only packet key."""
    bindings = _pair_bindings(plan_id, pairs)
    packet_id = secrets.token_hex(16)
    key = {"schema": 1, "packet_id": packet_id, "plan_id": plan_id, "comparisons": []}
    review = {"packet_id": packet_id, "comparisons": [], "images": []}
    image_indexes = {}
    total_bytes = 0

    pair_order = list(bindings)
    secrets.SystemRandom().shuffle(pair_order)
    for pair_id in pair_order:
        candidates = bindings[pair_id]
        comparison_id = secrets.token_hex(16)
        private = {"comparison_id": comparison_id, "pair_id": pair_id}
        visible = {"comparison_id": comparison_id}
        order = _ARMS if secrets.randbelow(2) == 0 else _ARMS[::-1]
        for side, arm in zip(_SIDES, order):
            evidence = candidates[arm]
            if evidence is None:
                private[side] = visible[side] = None
                continue
            candidate_id = secrets.token_hex(16)
            private[side] = {"candidate_id": candidate_id, **evidence}
            frames = []
            for digest in evidence["frames"]:
                if digest not in image_indexes:
                    raw = read_frame(digest)
                    validate_frame(digest, raw)
                    total_bytes += len(raw)
                    if total_bytes > _MAX_PACKET_MEDIA_BYTES:
                        raise ValueError("Review images exceed the 64 MiB packet limit")
                    image_indexes[digest] = len(review["images"])
                    review["images"].append(base64.b64encode(raw).decode("ascii"))
                frames.append(image_indexes[digest])
            visible[side] = {"candidate_id": candidate_id, "frames": frames}
        key["comparisons"].append(private)
        review["comparisons"].append(visible)

    # Public payload strings come only from token_hex and base64 encoding.
    page = _PAGE.replace("__REVIEW_PAYLOAD__", json.dumps(review, separators=(",", ":")))
    page = page.replace("__STYLE_HASH__", _inline_hash(_STYLE)).replace(
        "__SCRIPT_HASH__", _inline_hash(_SCRIPT)
    )
    return page.replace("__REVIEW_STYLE__", _STYLE).replace("__REVIEW_SCRIPT__", _SCRIPT), key


def _verifiable_key(key: dict, plan_id: str, bindings: dict) -> dict:
    _require_keys(key, {"schema", "packet_id", "plan_id", "comparisons"}, "review key")
    if (
        type(key["schema"]) is not int
        or key["schema"] != 1
        or key["plan_id"] != plan_id
        or not _hex(key["packet_id"], 32)
        or not isinstance(key["comparisons"], list)
        or len(key["comparisons"]) != len(bindings)
    ):
        raise ValueError("Stale or invalid review key")

    indexed = {}
    identifiers = {key["packet_id"]}
    seen_pairs = set()
    for comparison in key["comparisons"]:
        _require_keys(comparison, {"comparison_id", "pair_id", *_SIDES}, "comparison key")
        comparison_id, pair_id = comparison["comparison_id"], comparison["pair_id"]
        if (
            not _hex(comparison_id, 32)
            or comparison_id in identifiers
            or not isinstance(pair_id, str)
            or pair_id not in bindings
            or pair_id in seen_pairs
        ):
            raise ValueError("Unknown or duplicate comparison key")
        identifiers.add(comparison_id)
        seen_pairs.add(pair_id)
        remaining = dict(bindings[pair_id])
        for side in _SIDES:
            candidate = comparison[side]
            if candidate is None:
                missing = [arm for arm, evidence in remaining.items() if evidence is None]
                if not missing:
                    raise ValueError("Stale or invalid missing candidate in review key")
                del remaining[missing[0]]
                continue
            if not isinstance(candidate, dict):
                raise ValueError("Invalid candidate key")
            candidate_id, arm = candidate.get("candidate_id"), candidate.get("arm")
            if not _hex(candidate_id, 32) or candidate_id in identifiers or arm not in _ARMS:
                raise ValueError("Invalid or duplicate candidate key")
            evidence = remaining.pop(arm, None)
            if evidence is None or candidate != {"candidate_id": candidate_id, **evidence}:
                raise ValueError("Stale or invalid candidate evidence in review key")
            identifiers.add(candidate_id)
        indexed[comparison_id] = comparison
    return indexed


def read_review(plan_id: str, pairs: list[dict], key: dict, answers: dict) -> list[dict]:
    """Map complete decisions, including a partial packet, through the private key."""
    comparisons = _verifiable_key(key, plan_id, _pair_bindings(plan_id, pairs))
    _require_keys(answers, {"schema", "packet_id", "decisions"}, "review answers")
    if (
        type(answers["schema"]) is not int
        or answers["schema"] != 1
        or answers["packet_id"] != key["packet_id"]
        or not isinstance(answers["decisions"], list)
        or len(answers["decisions"]) > len(comparisons)
    ):
        raise ValueError("Stale or invalid review answers")

    judgments = []
    seen = set()
    for decision in answers["decisions"]:
        _require_keys(decision, {"comparison_id", "preference", "reason", *_SIDES}, "decision")
        comparison_id = decision["comparison_id"]
        if not _hex(comparison_id, 32) or comparison_id not in comparisons or comparison_id in seen:
            raise ValueError("Unknown or duplicate review decision")
        seen.add(comparison_id)
        comparison = comparisons[comparison_id]
        judgment = {"pair_id": comparison["pair_id"], "A": None, "B": None}
        for side in _SIDES:
            selection = decision[side]
            if comparison[side] is None:
                if selection is not None:
                    raise ValueError("Unexpected judgment for a missing candidate")
                continue
            _require_keys(selection, {"candidate_id", "accepted"}, "candidate judgment")
            if (
                selection["candidate_id"] != comparison[side]["candidate_id"]
                or type(selection["accepted"]) is not bool
            ):
                raise ValueError("Invalid candidate judgment")
            judgment[comparison[side]["arm"]] = selection["accepted"]
        preference, reason = decision["preference"], decision["reason"]
        allowed_preferences = (
            (None,) if any(comparison[side] is None for side in _SIDES) else (*_SIDES, "tie", "neither")
        )
        if preference not in allowed_preferences:
            raise ValueError("Invalid comparison preference")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A review reason is required")
        try:
            reason_length = len(reason.encode("utf-16-le")) // 2
        except UnicodeEncodeError as exc:
            raise ValueError("Invalid review reason") from exc
        if reason_length > _MAX_REASON:
            raise ValueError("Review reason exceeds the length limit")
        judgment["preference"] = comparison[preference]["arm"] if preference in _SIDES else preference
        judgment["reason"] = reason.strip()
        judgments.append(judgment)
    return judgments


def _inline_hash(source: str) -> str:
    return base64.b64encode(hashlib.sha256(source.encode("utf-8")).digest()).decode("ascii")


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'sha256-__STYLE_HASH__'; script-src 'sha256-__SCRIPT_HASH__'; form-action 'none'; base-uri 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blind director review</title>
<style>__REVIEW_STYLE__</style>
</head>
<body>
<header class="masthead">
  <div class="wrap header-grid">
    <div><h1>Blind director review</h1><p id="packet-label"></p></div>
    <div class="export">
      <button type="button" id="download" class="primary" disabled>Download decisions</button>
      <p id="progress" aria-live="polite"></p>
    </div>
  </div>
</header>
<main class="wrap">
  <noscript><p>Enable JavaScript to compare the local captures and record your decisions.</p></noscript>
  <p id="empty" hidden>No playable candidates are available in this packet.</p>
  <section id="review" aria-label="Current comparison" hidden>
    <div class="toolbar">
      <div class="control-group">
        <label for="comparison">Comparison</label>
        <button type="button" id="previous-comparison" aria-label="Previous comparison">‹</button>
        <select id="comparison"></select>
        <button type="button" id="next-comparison" aria-label="Next comparison">›</button>
      </div>
      <div class="control-group">
        <button type="button" id="previous-frame" aria-label="Previous capture">‹</button>
        <output id="frame-position" aria-live="polite"></output>
        <button type="button" id="next-frame" aria-label="Next capture">›</button>
      </div>
    </div>
    <div class="comparison-grid capture-grid">
      <figure>
        <figcaption>
          <span id="left-label">Left</span>
          <button type="button" id="left-inspect" aria-label="Inspect Left capture at full size" aria-haspopup="dialog" hidden>Inspect</button>
        </figcaption>
        <div class="capture">
          <img id="left-image" alt="" hidden><p id="left-missing" hidden></p>
          <p id="left-advisory" class="advisory" role="status" hidden></p>
        </div>
      </figure>
      <figure>
        <figcaption>
          <span id="right-label">Right</span>
          <button type="button" id="right-inspect" aria-label="Inspect Right capture at full size" aria-haspopup="dialog" hidden>Inspect</button>
        </figcaption>
        <div class="capture">
          <img id="right-image" alt="" hidden><p id="right-missing" hidden></p>
          <p id="right-advisory" class="advisory" role="status" hidden></p>
        </div>
      </figure>
    </div>
    <section class="judgment" aria-labelledby="judgment-heading">
      <h2 id="judgment-heading">Director decisions</h2>
      <p>Play the builds supplied under these labels. Flag blank, mislabeled or identifying captures to the packet operator before rating.</p>
      <div class="comparison-grid individual" id="individual">
        <fieldset id="left-choice">
          <legend>Would you keep Left on its own?</legend>
          <label><input type="radio" name="left" value="accept"> Accept</label>
          <label><input type="radio" name="left" value="reject"> Reject</label>
        </fieldset>
        <fieldset id="right-choice">
          <legend>Would you keep Right on its own?</legend>
          <label><input type="radio" name="right" value="accept"> Accept</label>
          <label><input type="radio" name="right" value="reject"> Reject</label>
        </fieldset>
      </div>
      <fieldset id="preference" aria-describedby="preference-help" disabled>
        <legend>Which would you choose?</legend>
        <p id="preference-help">Record both individual decisions to choose a preference.</p>
        <label><input type="radio" name="preference" value="left"> Left</label>
        <label><input type="radio" name="preference" value="right"> Right</label>
        <label><input type="radio" name="preference" value="tie"> Tie</label>
        <label><input type="radio" name="preference" value="neither"> Neither</label>
      </fieldset>
      <label class="reason-label" for="reason">Reason</label>
      <textarea id="reason" rows="3" maxlength="1000" placeholder="What made the change worth keeping or rejecting?"></textarea>
      <p id="decision-status" role="status"></p>
    </section>
  </section>
</main>
<dialog id="capture-dialog" aria-labelledby="inspect-title">
  <header class="inspect-header">
    <h2 id="inspect-title"></h2>
    <button type="button" id="close-inspect" autofocus>Close</button>
  </header>
  <div id="inspect-scroll" tabindex="0" role="region" aria-label="Scrollable full-size capture">
    <img id="inspect-image" alt="">
  </div>
</dialog>
<script type="application/json" id="review-data">__REVIEW_PAYLOAD__</script>
<script>__REVIEW_SCRIPT__</script>
</body>
</html>
"""


_STYLE = """
:root {
  color-scheme: dark;
  color: #ebeff6;
  background: #10141b;
  font: 100%/1.5 system-ui, sans-serif;
  --line: #39485b;
  --surface: #1a2330;
  --muted: #b1bfd0;
  --accent: #c7ed7e;
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; }
.wrap { width: min(1600px, calc(100% - 3rem)); margin: auto; }
.masthead { padding: 1.4rem 0; background: #151c27; border-bottom: 1px solid var(--line); }
.header-grid, .toolbar, .control-group { display: flex; gap: .65rem; align-items: center; }
.header-grid, .toolbar { justify-content: space-between; flex-wrap: wrap; }
.header-grid { gap: 1rem; }
h1, h2, p, figure { margin: 0; }
h1 { font-size: clamp(1.4rem, 2.6vw, 2.1rem); font-weight: 680; letter-spacing: -.025em; }
h2 { font-size: 1.25rem; }
p, output { color: var(--muted); }
.export { text-align: right; }
.export p, #packet-label, #decision-status, #preference-help { font-size: .9rem; }
main { padding: 1.15rem 0 3rem; }
.toolbar { margin-bottom: .85rem; }
.control-group label { margin-right: .15rem; font-weight: 650; }
.control-group output { min-width: 7.6rem; text-align: center; font-variant-numeric: tabular-nums; }
button, select, textarea {
  border: 1px solid var(--line); border-radius: .45rem; color: inherit;
  background: var(--surface); font: inherit;
}
button, select { min-height: 2.65rem; padding: .35rem .65rem; }
button { min-width: 2.65rem; cursor: pointer; font-weight: 650; }
.control-group button { font-size: 1.25rem; line-height: 1; }
button:disabled { opacity: .55; cursor: default; }
button:not(:disabled):hover, select:hover { border-color: var(--muted); }
.primary { background: var(--accent); color: #162008; padding-inline: 1rem; border-color: transparent; }
:focus-visible { outline: 3px solid var(--accent); outline-offset: 3px; }
.comparison-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .85rem; }
figure { background: var(--surface); border: 1px solid var(--line); border-radius: .6rem; overflow: hidden; }
figcaption { display: flex; align-items: center; justify-content: space-between; gap: .5rem; font-weight: 650; padding: .6rem .8rem; }
figcaption button { font-size: .9rem; }
.capture {
  position: relative; display: grid; place-items: center; aspect-ratio: 16 / 9;
  background: #080b10; border-top: 1px solid var(--line); text-align: center;
}
.capture img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
.capture p { padding: .65rem; }
.capture .advisory {
  position: absolute; bottom: .35rem; margin-inline: .35rem; padding: .2rem .45rem;
  background: #281e11; color: #ffdc9e; border-radius: .3rem; font-size: .85rem;
}
.judgment { margin-top: 1.15rem; padding: 1rem; border: 1px solid var(--line); border-radius: .6rem; background: #151c27; }
.judgment > p, .individual, #preference { margin-top: .65rem; }
fieldset { min-width: 0; margin: 0; padding: .45rem .7rem .65rem; border: 1px solid var(--line); border-radius: .45rem; }
legend { padding: 0 .25rem; font-weight: 630; }
fieldset label { display: inline-flex; align-items: center; gap: .35rem; padding: .25rem .7rem .25rem 0; cursor: pointer; }
fieldset:disabled label { color: var(--muted); cursor: default; }
input { accent-color: var(--accent); }
.reason-label { display: block; font-weight: 650; margin: .7rem 0 .3rem; }
textarea { display: block; width: 100%; padding: .6rem .7rem; resize: vertical; }
textarea::placeholder { color: var(--muted); }
#decision-status { min-height: 1.35rem; }
#capture-dialog {
  max-width: calc(100% - 1.5rem); padding: 0; overflow: hidden;
  border: 1px solid var(--line); border-radius: .6rem; color: inherit; background: var(--surface);
}
#capture-dialog::backdrop { background: #080b10d9; }
.inspect-header { display: flex; align-items: center; justify-content: space-between; gap: .65rem; padding: .5rem .7rem; }
.inspect-header h2 { font-size: 1rem; }
#inspect-scroll { max-height: calc(100dvh - 7rem); overflow: auto; background: #080b10; }
#inspect-scroll:focus-visible { outline-offset: -3px; }
#inspect-image { display: block; max-width: none; }
@media (max-width: 650px) {
  .wrap { width: calc(100% - 1.5rem); }
  .comparison-grid { gap: .45rem; }
  .capture-grid { grid-template-columns: minmax(0, 1fr); }
  .export { text-align: left; }
  .capture p { font-size: .85rem; }
}
"""


_SCRIPT = """
"use strict";
const element = id => document.getElementById(id);
const data = JSON.parse(element("review-data").textContent);
const sides = ["left", "right"];
const chooser = element("comparison");
const reason = element("reason");
const preference = element("preference");
const download = element("download");
const captureDialog = element("capture-dialog");
const inspectImage = element("inspect-image");
let inspectButton = null;
let comparisonIndex = 0;
let captureIndex = 0;
const draft = data.comparisons.map(() => ({left: null, right: null, preference: null, reason: ""}));

const paired = comparison => Boolean(comparison.left && comparison.right);
const judged = (comparison, decision) => sides.every(side => !comparison[side] || decision[side] !== null);
const complete = (comparison, decision) => judged(comparison, decision)
  && (!paired(comparison) || decision.preference !== null) && decision.reason.trim().length > 0;
const caption = side => side === "left" ? "Left" : "Right";
const radios = name => document.querySelectorAll(`input[name="${name}"]`);

function inspectCapture(side) {
  const image = element(`${side}-image`);
  const advisory = element(`${side}-advisory`);
  if (image.hidden || image.currentSrc !== image.src || !image.naturalWidth) return;
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const context = canvas.getContext("2d");
  if (!context) return;
  let pixels;
  try {
    context.drawImage(image, 0, 0);
    pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
  } catch {
    return;
  }
  for (let offset = 4; offset < pixels.length; offset += 4) {
    if (pixels[offset + 3] !== pixels[3]) return;
    if (pixels[3] !== 0 && (pixels[offset] !== pixels[0]
        || pixels[offset + 1] !== pixels[1] || pixels[offset + 2] !== pixels[2])) return;
  }
  advisory.textContent = "Uniform capture. Verify before rating.";
  advisory.hidden = false;
}

function renderCaptures() {
  const comparison = data.comparisons[comparisonIndex];
  const count = Math.max(...sides.map(side => comparison[side]?.frames.length ?? 0));
  element("frame-position").textContent = `Capture ${captureIndex + 1} of ${count}`;
  element("previous-frame").disabled = captureIndex === 0;
  element("next-frame").disabled = captureIndex + 1 >= count;
  for (const side of sides) {
    const image = element(`${side}-image`);
    const missing = element(`${side}-missing`);
    element(`${side}-advisory`).hidden = true;
    const candidate = comparison[side];
    const frame = candidate?.frames[captureIndex];
    image.hidden = frame === undefined;
    element(`${side}-inspect`).hidden = image.hidden;
    missing.hidden = !image.hidden;
    if (image.hidden) {
      image.removeAttribute("src");
      missing.textContent = candidate ? "No capture at this position" : "No playable candidate";
    } else {
      image.src = `data:image/png;base64,${data.images[frame]}`;
      image.alt = `${caption(side)} build, capture ${captureIndex + 1} of ${candidate.frames.length}`;
      if (image.complete) inspectCapture(side);
    }
  }
}

function openInspection(side) {
  const image = element(`${side}-image`);
  if (image.hidden || captureDialog.open) return;
  inspectButton = element(`${side}-inspect`);
  element("inspect-title").textContent = `${element(`${side}-label`).textContent} · Capture ${captureIndex + 1}`;
  inspectImage.src = image.src;
  inspectImage.alt = image.alt;
  captureDialog.showModal();
  element("inspect-scroll").scrollTo(0, 0);
}

function renderProgress() {
  const decisions = data.comparisons.filter((comparison, index) => complete(comparison, draft[index]));
  const text = `${decisions.length} of ${data.comparisons.length} complete`;
  if (element("progress").textContent !== text) element("progress").textContent = text;
  download.disabled = decisions.length === 0;
}

function renderDecision() {
  const comparison = data.comparisons[comparisonIndex];
  const decision = draft[comparisonIndex];
  for (const side of sides) {
    element(`${side}-choice`).hidden = comparison[side] === null;
    for (const input of radios(side)) input.checked = decision[side] === input.value;
  }
  const ready = judged(comparison, decision);
  preference.hidden = !paired(comparison);
  preference.disabled = !ready;
  element("preference-help").hidden = ready;
  for (const input of radios("preference")) input.checked = decision.preference === input.value;
  const status = complete(comparison, decision)
    ? "This comparison will be included in the download."
    : "Finish the decisions and reason to include this comparison.";
  if (element("decision-status").textContent !== status) element("decision-status").textContent = status;
  renderProgress();
}

function showComparison(index) {
  comparisonIndex = index;
  captureIndex = 0;
  chooser.value = String(index);
  element("previous-comparison").disabled = index === 0;
  element("next-comparison").disabled = index + 1 >= data.comparisons.length;
  for (const side of sides) element(`${side}-label`).textContent = `Comparison ${index + 1} · ${caption(side)}`;
  reason.value = draft[index].reason;
  renderCaptures();
  renderDecision();
}

element("packet-label").textContent = `Packet ${data.packet_id.slice(0, 8)}`;
element("empty").hidden = data.comparisons.length > 0;
element("review").hidden = data.comparisons.length === 0;
for (const side of sides) {
  element(`${side}-image`).addEventListener("load", () => inspectCapture(side));
  element(`${side}-inspect`).addEventListener("click", () => openInspection(side));
}
element("close-inspect").addEventListener("click", () => captureDialog.close());
captureDialog.addEventListener("close", () => {
  inspectImage.removeAttribute("src");
  inspectButton?.focus();
  inspectButton = null;
});
data.comparisons.forEach((comparison, index) => {
  chooser.add(new Option(`${index + 1} of ${data.comparisons.length}`, String(index)));
});
if (data.comparisons.length) showComparison(0);
else renderProgress();

chooser.addEventListener("change", () => showComparison(Number(chooser.value)));
element("previous-comparison").addEventListener("click", () => showComparison(comparisonIndex - 1));
element("next-comparison").addEventListener("click", () => showComparison(comparisonIndex + 1));
element("previous-frame").addEventListener("click", () => { captureIndex -= 1; renderCaptures(); });
element("next-frame").addEventListener("click", () => { captureIndex += 1; renderCaptures(); });

for (const side of sides) {
  for (const input of radios(side)) input.addEventListener("change", () => {
    draft[comparisonIndex][side] = input.value;
    draft[comparisonIndex].preference = null;
    renderDecision();
  });
}
for (const input of radios("preference")) input.addEventListener("change", () => {
  draft[comparisonIndex].preference = input.value;
  renderDecision();
});
reason.addEventListener("input", () => {
  draft[comparisonIndex].reason = reason.value;
  renderDecision();
});

download.addEventListener("click", () => {
  const decisions = [];
  data.comparisons.forEach((comparison, index) => {
    const record = draft[index];
    if (!complete(comparison, record)) return;
    const decision = {
      comparison_id: comparison.comparison_id,
      preference: record.preference,
      reason: record.reason.trim(),
    };
    for (const side of sides) {
      decision[side] = comparison[side] ? {
        candidate_id: comparison[side].candidate_id,
        accepted: record[side] === "accept",
      } : null;
    }
    decisions.push(decision);
  });
  const output = {schema: 1, packet_id: data.packet_id, decisions};
  const url = URL.createObjectURL(new Blob([JSON.stringify(output, null, 2)], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = `director-decisions-${data.packet_id.slice(0, 8)}.json`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
"""
