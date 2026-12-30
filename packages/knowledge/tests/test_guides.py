from knowledge.guides import SECTION_TEXT_LIMIT, json_size, section_pages, split_markdown


def test_paste_preserves_ids_for_renames_moves_and_edits():
    sections = split_markdown("Preface\n\n# First\none\n## Second\n```md\n# inside\n```\n")
    assert [section["title"] for section in sections] == ["Overview", "First", "Second"]
    assert "# inside\n" in sections[2]["body"]
    edited = split_markdown("# Second\nrevised\n# Renamed\none\n# Added\nnew\n", sections)
    assert edited[0]["section_id"] == sections[2]["section_id"]
    assert edited[1]["section_id"] == sections[1]["section_id"]
    assert edited[2]["section_id"] not in {section["section_id"] for section in sections}


def test_pages_preserve_unicode_and_escape_heavy_text():
    body = ("🧭年\\\r\n" + "\x01" * 500 + "\n\n") * 2000 + "最後のページ"
    pages = list(section_pages(body))
    assert len(body.encode("utf-8")) > 1_000_000
    assert "".join(pages) == body
    assert all(json_size(page) <= SECTION_TEXT_LIMIT for page in pages)
    assert list(section_pages("")) == [""]
