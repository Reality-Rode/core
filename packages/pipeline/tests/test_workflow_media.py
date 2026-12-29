import io
import random
import struct
import zlib
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from pipeline.workflow_media import convert_media


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CONTENT_TYPES = b"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Override PartName="/word/document.xml"
    ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""


def chunk(kind, data=b""):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def image(header, raster, *, before=b"", after=b""):
    return PNG_SIGNATURE + chunk(b"IHDR", header) + before + chunk(b"IDAT", raster) + after + chunk(b"IEND")


def document(body, *, parts=None, leading=b""):
    xml = f'<w:document xmlns:w="{WORD_NAMESPACE}"><w:body>{body}</w:body></w:document>'.encode()
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", CONTENT_TYPES)
        package.writestr("word/document.xml", leading + xml)
        for name, contents in (parts or {}).items():
            package.writestr(name, contents)
    return stream.getvalue()


def test_png_keeps_palette_transparency_and_raster_while_stripping_ancillary_data():
    header = struct.pack(">IIBBBBB", 2, 1, 1, 3, 0, 0, 0)
    raster = zlib.compress(b"\0\x40")
    required = chunk(b"PLTE", b"\xf0\0\0\0\xf0\0") + chunk(b"tRNS", b"\0\xff")
    text_metadata = chunk(b"tEXt", b"Comment\0private metadata")
    large_ancillary = chunk(b"stEg", b"x" * (221 * 1024))
    source = image(header, raster, before=text_metadata + required, after=large_ancillary)

    result = convert_media("approved\\snapshot.PNG", source)

    assert result == image(header, raster, before=required)
    assert b"private metadata" not in result


def test_png_checks_interlaced_scanlines():
    header = struct.pack(">IIBBBBB", 2, 2, 8, 0, 0, 0, 1)
    source = image(header, zlib.compress(b"\x00a\x00b\x00cd"))

    assert convert_media("source.png", source) == source


@pytest.mark.parametrize("raster", [
    zlib.compress(b"\0\x40\x00"),
    zlib.compress(b"\xff\x40"),
    zlib.compress(b"\0\x40") + b"trailing data",
    zlib.compress(b"\0\x40")[:-1],
])
def test_png_refuses_invalid_raster(raster):
    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    with pytest.raises(ValueError, match="^REFUSE_INPUT: invalid PNG"):
        convert_media("source.png", image(header, raster))


def test_png_refuses_corrupt_checksum_animation_trailing_data_and_oversized_raster():
    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    raster = zlib.compress(b"\0\x40")
    source = image(header, raster)
    oversized = struct.pack(">IIBBBBB", 4096, 4096, 8, 6, 0, 0, 0)
    malformed_images = (
        source[:-1] + b"\0",
        source + b"extra",
        image(header, raster, before=chunk(b"acTL", struct.pack(">II", 2, 0))),
        image(oversized, raster),
    )
    for malformed in malformed_images:
        with pytest.raises(ValueError, match="^REFUSE_INPUT:"):
            convert_media("source.png", malformed)


def test_png_refuses_cleaned_output_above_provider_image_limit():
    header = struct.pack(">IIBBBBB", 512, 512, 8, 0, 0, 0, 0)
    random_bytes = random.Random(3).randbytes(512 * 512)
    scanlines = b"".join(b"\0" + random_bytes[offset:offset + 512] for offset in range(0, len(random_bytes), 512))
    with pytest.raises(ValueError, match="^REFUSE_INPUT: PNG rendition exceeds limits$"):
        convert_media("source.png", image(header, zlib.compress(scanlines)))


def test_docx_renders_utf8_text_from_body_and_table_paragraphs_in_order():
    body = """<w:p><w:r><w:t>First &amp; second</w:t><w:tab/><w:t>résumé</w:t></w:r></w:p>
      <w:p/>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Table cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      <w:p><w:r><w:t>Closing</w:t><w:br/><w:t>text</w:t></w:r></w:p>"""

    assert convert_media("approved/snapshot.docx", document(body)) == (
        "[Paragraph 1] First & second résumé\n[Paragraph 3] Table cell\n[Paragraph 4] Closing text\n".encode()
    )


@pytest.mark.parametrize("body, parts, leading, reason", [
    ("<w:p/>", {}, b"<!DOCTYPE document>", "disallowed XML declarations"),
    ("<w:p><w:fldSimple/></w:p>", {}, b"", "active content"),
    ("<w:p/>", {"word/header1.xml": f'<w:hdr xmlns:w="{WORD_NAMESPACE}"><w:object/></w:hdr>'}, b"", "active content"),
    ("<w:p/>", {"word/embeddings/object.bin": b"fixture"}, b"", "active content"),
    ("<w:p/>", {"../fixture.txt": b"fixture"}, b"", "invalid DOCX package entry"),
    ("<w:p><w:r><w:t>abc&#x202e;def</w:t></w:r></w:p>", {}, b"", "disallowed text controls"),
    ("<w:p><w:r><w:t>" + "a" * (256 * 1024) + "</w:t></w:r></w:p>", {}, b"", "rendition exceeds limits"),
    ("<w:p>" * 130 + "</w:p>" * 130, {}, b"", "XML exceeds structure limits"),
    ("<w:p/>", {"word/_rels/document.xml.rels": b"""
       <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
         <Relationship Type="fixture" TargetMode="External" Target="https://example.invalid/fixture"/>
       </Relationships>"""}, b"", "external or active content"),
])
def test_docx_refuses_unsafe_or_oversized_content(body, parts, leading, reason):
    with pytest.raises(ValueError, match=f"^REFUSE_INPUT: .*{reason}"):
        convert_media("source.docx", document(body, parts=parts, leading=leading))


@pytest.mark.parametrize("property_name", ["vanish", "webHidden", "specVanish"])
@pytest.mark.parametrize("part", ["body", "styles"])
def test_docx_refuses_hidden_text_properties(property_name, part):
    properties = f"<w:rPr><w:{property_name}/></w:rPr>"
    body = "<w:p><w:r>{}<w:t>reviewable text</w:t></w:r></w:p>"
    if part == "body":
        source = document(body.format(properties))
    else:
        style = f'<w:styles xmlns:w="{WORD_NAMESPACE}"><w:style>{properties}</w:style></w:styles>'
        source = document(body.format(""), parts={"word/styles.xml": style})

    with pytest.raises(ValueError, match="^REFUSE_INPUT: DOCX includes hidden text properties$"):
        convert_media("source.docx", source)


def test_docx_allows_explicitly_disabled_hidden_text_property():
    source = document('<w:p><w:r><w:rPr><w:vanish w:val="false"/></w:rPr><w:t>visible</w:t></w:r></w:p>')

    assert convert_media("source.docx", source) == b"[Paragraph 1] visible\n"


@pytest.mark.parametrize("source", ["source.pdf", "source.webp"])
def test_formats_without_approved_local_converter_require_reviewed_rendition(source):
    with pytest.raises(ValueError, match="^REFUSE_INPUT: media requires a local reviewed rendition$"):
        convert_media(source, b"source")


def test_parse_failure_does_not_include_paths_or_bytes_in_message():
    with pytest.raises(ValueError, match="^REFUSE_INPUT: invalid DOCX signature$") as error:
        convert_media("sensitive-name.docx", b"sensitive-content")
    assert "sensitive" not in str(error.value)
