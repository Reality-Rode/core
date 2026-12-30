import pytest

from knowledge.guide_import import MAX_SECTIONS, MAX_SOURCE_BYTES, build_guide, discover_links, url_has_credentials
from knowledge.guides import READ_LIMIT, json_size, section_pages


def source(kind, name, text, url=""):
    return {"kind": kind, "name": name, "text": text, "url": url}


def build(*sources):
    return build_guide(list(sources), guide_id="bench-jig", team_id="workshop")


def test_markdown_import_keeps_procedure_fields_and_reference_details():
    text = """# Assemble a bench jig

A jig keeps stock aligned while measuring.

## Set up the bench

1. **Clamp the fence.**
   Expected result: The face is square to the bench.
   On mismatch: Loosen the rear clamp, reset the square and measure again.
2. Set the depth gauge to 12 mm.
   Check: The indicator reads 12 mm.
   Failure guidance: Clear dust from beneath the stop.

![Fence orientation](diagram.png)

## Gauge calibration

| Gauge model | Reference gap |
| --- | --- |
| Flat bar | 0.15 mm |

~~~text
# A code example remains in the reference
1. This is sample data.
~~~
"""
    draft = build(source("markdown", "bench manual.md", text))
    assert draft == build(source("markdown", "bench manual.md", text))
    assert draft["title"] == "Assemble a bench jig"
    first, second = draft["steps"]
    assert first["title"] == "Clamp the fence"
    assert first["success_check"] == "The face is square to the bench."
    assert first["failure_guidance"] == "Loosen the rear clamp, reset the square and measure again."
    assert second["action"] == "Set the depth gauge to 12 mm."
    assert second["success_check"] == "The indicator reads 12 mm."
    assert second["failure_guidance"] == "Clear dust from beneath the stop."
    assert first["section_ids"] == [draft["sections"][1]["section_id"]]
    assert "diagram.png" in draft["sections"][1]["body"]
    assert "0.15 mm" in draft["sections"][2]["body"]
    assert "# A code example remains in the reference" in draft["sections"][2]["body"]


def test_html_extracts_lesson_content_and_resolves_source_and_media_anchors():
    html = """
    <html><head><title>Website title</title></head><body>
    <header>Account menu</header><nav><h1>Site navigation</h1></nav>
    <main><article>
      <h1 id="fit stop">Fit the stop</h1>
      <p>The stop sets the length &amp; prevents drift.</p>
      <ol>
        <li><p>Place the stop against the rail.</p><p>Expected result: The faces touch.</p></li>
        <li>Tighten the two bolts.<br>On failure: Use the test bolt.</li>
      </ol>
      <figure><img src="../media/stop.png" alt="Stop aligned with the rail">
      <figcaption>Check that the pointer faces the open end.</figcaption></figure>
      <video poster="/media/stop-poster.png?view=small&amp;X-Amz-Signature=synthetic-signature"><source src="stop.mp4"><track src="stop.vtt"></video>
      <audio src="../media/click.ogg"></audio>
      <p>Download the <a href="size-table.csv" download>size table</a>.</p>
      <script>Remove every clamp.</script><style>.bad { color: red }</style>
      <div hidden>Do not include this element.</div>
      <img src="data:image/png;base64,NOT_BINARY" alt="Orientation sketch">
      <a href="javascript:active()">Active URL</a>
    </article></main><footer>Terms of service</footer></body></html>
    """
    draft = build(source("html", "Lesson page", html, "https://lessons.example/bench/setup/"))
    assert draft["title"] == "Fit the stop"
    assert [step["title"] for step in draft["steps"]] == [
        "Place the stop against the rail", "Tighten the two bolts", "Download the size table",
    ]
    assert draft["steps"][0]["success_check"] == "The faces touch."
    assert draft["steps"][1]["failure_guidance"] == "Use the test bolt."
    body = draft["sections"][0]["body"]
    for expected in (
        "length & prevents drift",
        "setup/#fit%20stop",
        "Stop aligned with the rail",
        "https://lessons.example/bench/media/stop.png",
        "pointer faces the open end",
        "https://lessons.example/media/stop-poster.png?view=small",
        "https://lessons.example/bench/setup/stop.mp4",
        "https://lessons.example/bench/setup/stop.vtt",
        "https://lessons.example/bench/media/click.ogg",
        "https://lessons.example/bench/setup/size-table.csv",
        "Orientation sketch",
    ):
        assert expected in body
    for excluded in ("Website title", "Site navigation", "Account menu", "Remove every clamp", "Terms of service",
                     "include this element", "NOT_BINARY", "javascript:", "synthetic-signature"):
        assert excluded not in body


def test_course_index_links_and_metrics_are_reference_material():
    html = """
    <div class="nav-global"><h3>More classes</h3></div>
    <div class="container-main">
      <p>Workshop training</p><h1>Bench setup</h1>
      <h4>10</h4><h4>Chapters</h4>
      <h2>Content overview</h2>
      <ol>
        <li><a href="rail/"> Aligning the rail <span> Free </span> </a></li>
        <li><a href="case/"> Open the case </a></li>
      </ol>
      <h2>Bench sizing</h2>
      <p>Work benches come in several sizes to suit the available space.</p>
    </div>
    """
    draft = build(source("html", "bench-setup", html, "https://lessons.example/bench-setup/"))
    assert draft["title"] == "Bench setup"
    assert [step["title"] for step in draft["steps"]] == ["Review Bench sizing"]
    assert "available space" in draft["steps"][0]["action"]
    assert [section["title"] for section in draft["sections"]] == [
        "bench-setup", "Bench setup", "Content overview", "Bench sizing",
    ]
    assert "https://lessons.example/bench-setup/rail/" in draft["sections"][2]["body"]


@pytest.mark.parametrize("location", [
    "https://synthetic-user:synthetic-password@lessons.example/bench",
    "https://synthetic-user@lessons.example/bench",
    "https://lessons.example/bench?%61CCESS%5FTOKEN=placeholder",
    "https://lessons.example/bench?mode=full;SIG=placeholder",
    "https://lessons.example/bench?Api%20Key=placeholder",
    "https://lessons.example/bench?x%2Damz%2Dsignature=placeholder",
    "https://lessons.example/bench#signature=placeholder",
    "https://lessons.example/bench#/chapter?mode=full&%74oken=placeholder",
])
def test_url_has_credentials(location):
    assert url_has_credentials(location)


def test_source_url_and_references_remove_credentials_and_preserve_public_parameters():
    base = "https://lessons.example/bench?mode=A%20B&%61ccess_token=synthetic#view=wide&SI%47=synthetic"
    page = """
    <main><h1>Set the stop</h1>
    <img src="orientation.png?format=large&amp;api%5Fkey=synthetic#/crop?token=synthetic&amp;mode=fit">
    <a href="reference.txt?tag=x%2By&amp;token=synthetic#figure-1">Figure index</a>
    </main>
    """
    draft = build(source("html", "Bench setup", page, base))
    body = draft["sections"][0]["body"]
    assert "https://lessons.example/bench?mode=A%20B#view=wide" in body
    assert "https://lessons.example/orientation.png?format=large#/crop?mode=fit" in body
    assert "https://lessons.example/reference.txt?tag=x%2By#figure-1" in body
    assert "synthetic" not in body
    assert not url_has_credentials("https://lessons.example/bench?view=A%20B&tokenized=no#token")
    assert not url_has_credentials("https://lessons.example/bench#/chapter?tab=tools")
    assert not url_has_credentials("https://lessons.example/bench#next?")


def test_markdown_subheadings_attach_check_and_failure_to_the_preceding_step():
    draft = build(source("markdown", "Clamp guide", """
# Step 1: Set the clamp
Set the clamp against the fence.
## Expected result
The clamp lies flush.
## Troubleshooting
Clear the felt pad from the stop and check the fit.
"""))
    step, = draft["steps"]
    assert step["action"] == "Set the clamp against the fence."
    assert step["success_check"] == "The clamp lies flush."
    assert step["failure_guidance"] == "Clear the felt pad from the stop and check the fit."
    assert step["section_ids"] == [section["section_id"] for section in draft["sections"]]


def test_caption_windows_and_plain_text_steps_keep_source_order():
    vtt = """WEBVTT

00:01.000 --> 00:04.250 align:start
Open the bench vise.

00:04.100 --> 00:08.000
Check: The screw moves freely.

01:02.500 --> 01:06.000
Measure from the left edge.
"""
    srt = """1
00:02:01,200 --> 00:02:05,900
Place the stop against the rail.
"""
    draft = build(
        source("text", "Setup notes", "1) Open the case.\n2) Attach the dial."),
        source("captions", "Bench vise video", vtt, "https://lessons.example/videos/bench"),
        source("captions", "Stop video", srt),
    )
    assert [step["title"] for step in draft["steps"]] == [
        "Open the case", "Attach the dial", "Open the bench vise",
        "Measure from the left edge", "Place the stop against the rail",
    ]
    assert draft["steps"][2]["success_check"] == "The screw moves freely."
    for step, timing in zip(draft["steps"][2:], ("00:04.250", "01:02.500", "00:02:01,200"), strict=True):
        section = next(section for section in draft["sections"] if section["section_id"] in step["section_ids"])
        assert timing in section["body"]


@pytest.mark.parametrize(("start", "middle", "end"), [
    ("00:00.000", "00:02.000", "00:04.000"),
    ("00:00.000", "00:59.500", "01:02.500"),
])
def test_caption_instruction_continues_across_cues_and_window_boundaries(start, middle, end):
    draft = build(source("captions", "Rail setup", f"""WEBVTT

cue-one
{start} --> {middle}
<v Instructor>Set the rail to</v>

cue-two
{middle} --> {end}
exactly 12 millimeters before tightening.
"""))
    step, = draft["steps"]
    assert step["action"] == "Set the rail to exactly 12 millimeters before tightening."
    section = next(item for item in draft["sections"] if item["section_id"] in step["section_ids"])
    assert f"{start} --> {middle}" in section["body"]
    assert f"{middle} --> {end}" in section["body"]
    assert start in section["title"] and end in section["title"]


def test_plain_prose_yields_distinct_actions_without_inventing_a_step_from_the_filename():
    text = "First, open the fixture. Then set the rail to 12 mm. Check that it sits level."
    doc = build(source("text", "open-a-fixture.txt", text))
    first, second = doc["steps"]
    assert first["action"] == "First, open the fixture."
    assert second["action"] == "Then set the rail to 12 mm."
    assert second["success_check"] == "Check that it sits level."
    assert text in doc["sections"][0]["body"]


def test_prose_instructions_remain_in_order_around_numbered_steps():
    draft = build(source("markdown", "Clamp fitting", """# Fit the stop

Place the rail on the bench.

1. Tighten the clamp.
   Check: The stop does not slip.

Check the gauge before continuing.

2. Record the reading.
"""))
    assert [step["action"] for step in draft["steps"]] == [
        "Place the rail on the bench.", "Tighten the clamp.",
        "Check the gauge before continuing.", "Record the reading.",
    ]
    assert draft["steps"][1]["success_check"] == "The stop does not slip."


def test_discovery_prioritizes_the_course_and_keeps_only_unique_page_links():
    chapters = "".join(f'<a href="chapter-{n}/">Chapter {n}</a>' for n in range(70))
    html = f"""
    <header><nav><a href="/news">News</a><a href="/training">Training</a></nav></header>
    <nav>
      <a href="#top">Page top</a>
      <a href="/course/fitting/intro#part">Introduction</a>
      <a href="https://lessons.example:443/course/fitting/intro">Duplicate</a>
      <a href="https://lessons.example:8443/course/fitting/intro">Other port</a>
      <a href="http://lessons.example/course/fitting/intro">Other scheme</a>
      <a href="//foreign.example/chapter">External</a>
      <a href="/course/fitting/diagram.svg">Figure</a>
      <a href="mailto:workshop@example.com">Email</a>
      <a href="javascript:open()">Active URL</a>
      {chapters}
    </nav>
    <main><a href="/reference/tooling">Reference</a></main>
    """
    links = discover_links(html, "https://lessons.example/course/fitting/")
    assert len(links) == 50
    assert links[0] == {"title": "Introduction", "url": "https://lessons.example/course/fitting/intro"}
    assert [item["title"] for item in links[1:]] == [f"Chapter {n}" for n in range(49)]


def test_large_reference_retains_tail_and_oversized_step_fields_stay_publishable():
    long_part = "🧭 Calibration note.\n\n" * 65_000
    long_check = "\x01" * 4_000 + " final check"
    doc = build(source(
        "markdown", "manual.md",
        f"# Fit equipment\n1. Inspect the bolt.\n   Expected result: {long_check}\n"
        f"## Service notes\n{long_part}Last reference value: 78 mm.\n",
    ))
    assert long_check in doc["sections"][0]["body"]
    body = doc["sections"][1]["body"]
    assert len(body.encode("utf-8")) > 1_000_000
    assert "".join(section_pages(body)) == body
    assert body.endswith("Last reference value: 78 mm.\n")
    assert json_size(doc["steps"][0]) < READ_LIMIT - 500


def test_invalid_sources_and_limits_fail_without_a_partial_draft():
    with pytest.raises(ValueError, match="total size"):
        build(source("text", "Too large", "x" * MAX_SOURCE_BYTES))
    with pytest.raises(ValueError, match="too many reference sections"):
        build(source("markdown", "Too many sections", "# Section\nDetail\n" * (MAX_SECTIONS + 1)))
    with pytest.raises(ValueError, match="HTTP or HTTPS"):
        build(source("markdown", "Unsafe URL", "# Section\nContent", "file:///local/file"))
    with pytest.raises(ValueError, match="invalid time range"):
        build(source("captions", "Invalid captions", "00:04.000 --> 00:01.000\nOpen the case."))
    with pytest.raises(ValueError, match="no readable content"):
        build(source("html", "Empty page", "<script>Only a script</script>"))
