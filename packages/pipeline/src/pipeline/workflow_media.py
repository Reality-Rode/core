"""Local, bounded conversion of approved source snapshots into reviewable renditions."""

from __future__ import annotations

import io
import stat
import struct
import zipfile
import zlib
from pathlib import PureWindowsPath
from typing import Iterator
from unicodedata import category
from xml.etree import ElementTree


_MAX_SOURCE_BYTES = 8 * 1024 * 1024
_MAX_PNG_BYTES = 220 * 1024
_MAX_TEXT_BYTES = 256 * 1024
_MAX_RASTER_BYTES = 16 * 1024 * 1024
_MAX_PACKAGE_BYTES = 24 * 1024 * 1024
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_PNG_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_ADAM7 = (
    (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
    (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
)
_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_CONTENT_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_ACTIVE_PARTS = ("activex", "macroenabled", "vbaproject", "oleobject", "afchunk", "altchunk", "javascript")
_ACTIVE_WORD_TAGS = frozenset(_WORD_NS + name for name in (
    "altChunk", "control", "fldChar", "fldSimple", "instrText", "object", "subDoc",
))
_HIDDEN_WORD_TAGS = frozenset(_WORD_NS + name for name in ("vanish", "webHidden", "specVanish"))
_DISABLED_WORD_VALUES = {"0", "false", "off"}
_UNSUPPORTED_WORD_TAGS = frozenset(_WORD_NS + name for name in (
    "del", "ins", "moveFrom", "moveTo", "txbxContent",
))
_TEXT_CONTROLS = {"Cc", "Cf", "Zl", "Zp"}


class _MediaRefusal(ValueError):
    def __init__(self, reason: str):
        super().__init__(f"REFUSE_INPUT: {reason}")


class _BoundedXmlTree(ElementTree.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.elements = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.elements += 1
        if self.depth > 128 or self.elements > 100_000:
            raise _MediaRefusal("DOCX XML exceeds structure limits")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def convert_media(path: str, content: bytes) -> bytes:
    """Convert an approved source in memory, raising a content-free ValueError on refusal."""
    suffix = PureWindowsPath(path).suffix.lower()
    if suffix in {".pdf", ".webp"}:
        raise _MediaRefusal("media requires a local reviewed rendition")
    if suffix not in {".png", ".docx"}:
        raise _MediaRefusal("unsupported media source")
    if not content or len(content) > _MAX_SOURCE_BYTES:
        raise _MediaRefusal("media source exceeds limits or is empty")

    try:
        return _png(content) if suffix == ".png" else _docx(content)
    except _MediaRefusal:
        raise
    except (ElementTree.ParseError, LookupError, ValueError, OverflowError,
            OSError, RuntimeError, struct.error, zipfile.BadZipFile, zlib.error):
        raise _MediaRefusal("invalid media source") from None


def _png_chunks(source: bytes) -> Iterator[tuple[bytes, bytes]]:
    if not source.startswith(_PNG_SIGNATURE):
        raise _MediaRefusal("invalid PNG signature")
    offset = len(_PNG_SIGNATURE)
    for _ in range(4096):
        length, kind = struct.unpack_from(">I4s", source, offset)
        offset += 8
        end = offset + length
        if end + 4 > len(source) or not kind.isalpha() or not kind[2:3].isupper():
            raise _MediaRefusal("invalid PNG chunk")
        data = source[offset:end]
        crc, = struct.unpack_from(">I", source, end)
        if zlib.crc32(data, zlib.crc32(kind)) != crc:
            raise _MediaRefusal("invalid PNG checksum")
        offset = end + 4
        yield kind, data
        if kind == b"IEND":
            if length or offset != len(source):
                raise _MediaRefusal("invalid PNG ending")
            return
    raise _MediaRefusal("too many PNG chunks")


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(data, zlib.crc32(kind)))


def _png(source: bytes) -> bytes:
    chunks = _png_chunks(source)
    kind, header = next(chunks)
    if kind != b"IHDR":
        raise _MediaRefusal("invalid PNG header")
    width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", header)
    if (not 1 <= width <= 4096 or not 1 <= height <= 4096 or depth not in _PNG_DEPTHS.get(color, ())
            or compression or filtering or interlace not in (0, 1)):
        raise _MediaRefusal("unsupported PNG dimensions or encoding")

    palette = transparency = None
    compressed = bytearray()
    idat_started = idat_finished = False
    for kind, data in chunks:
        if kind == b"IDAT":
            if idat_finished or (color == 3 and palette is None):
                raise _MediaRefusal("invalid PNG image chunk order")
            compressed.extend(data)
            idat_started = True
            continue
        idat_finished = idat_started
        if kind == b"PLTE":
            if (idat_started or palette is not None or transparency is not None or color in (0, 4)
                    or not 3 <= len(data) <= 768 or len(data) % 3
                    or (color == 3 and len(data) // 3 > 1 << depth)):
                raise _MediaRefusal("invalid PNG palette")
            palette = data
        elif kind == b"tRNS":
            if idat_started or transparency is not None:
                raise _MediaRefusal("invalid PNG transparency order")
            if color == 3 and palette is not None and 0 < len(data) <= len(palette) // 3:
                transparency = data
            elif color == 0 and len(data) == 2 and int.from_bytes(data) < 1 << depth:
                transparency = data
            elif color == 2 and len(data) == 6 and max(struct.unpack(">HHH", data)) < 1 << depth:
                transparency = data
            else:
                raise _MediaRefusal("invalid PNG transparency")
        elif kind in (b"acTL", b"fcTL", b"fdAT"):
            raise _MediaRefusal("animated PNG requires a local reviewed rendition")
        elif kind != b"IEND" and kind[:1].isupper():
            raise _MediaRefusal("unsupported PNG chunk")

    if not compressed:
        raise _MediaRefusal("missing PNG raster")
    passes = _ADAM7 if interlace else ((0, 0, 1, 1),)
    rows = []
    for x, y, dx, dy in passes:
        pass_width = (width - x + dx - 1) // dx
        pass_height = (height - y + dy - 1) // dy
        if pass_width > 0 and pass_height > 0:
            row_bytes = (pass_width * depth * _PNG_CHANNELS[color] + 7) // 8
            rows.append((pass_height, 1 + row_bytes))
    raster_size = sum(count * length for count, length in rows)
    if raster_size > _MAX_RASTER_BYTES:
        raise _MediaRefusal("PNG raster exceeds limits")
    decoder = zlib.decompressobj()
    raster = decoder.decompress(compressed, raster_size + 1)
    if not decoder.eof or decoder.unused_data or len(raster) != raster_size:
        raise _MediaRefusal("invalid PNG raster length")
    offset = 0
    for count, length in rows:
        end = offset + count * length
        if any(filter_type > 4 for filter_type in raster[offset:end:length]):
            raise _MediaRefusal("invalid PNG row filter")
        offset = end

    rendition = [_PNG_SIGNATURE, _png_chunk(b"IHDR", header)]
    if color == 3 and palette is not None:
        rendition.append(_png_chunk(b"PLTE", palette))
    if transparency is not None:
        rendition.append(_png_chunk(b"tRNS", transparency))
    rendition.extend((_png_chunk(b"IDAT", zlib.compress(raster)), _png_chunk(b"IEND", b"")))
    if sum(map(len, rendition)) > _MAX_PNG_BYTES:
        raise _MediaRefusal("PNG rendition exceeds limits")
    return b"".join(rendition)


def _package_xml(package: zipfile.ZipFile, part: str) -> ElementTree.Element:
    with package.open(part) as member:
        data = member.read(_MAX_SOURCE_BYTES + 1)
    if len(data) > _MAX_SOURCE_BYTES:
        raise _MediaRefusal("DOCX part exceeds limits")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\x00" in data:
        raise _MediaRefusal("DOCX includes disallowed XML declarations")
    parser = ElementTree.XMLParser(encoding="utf-8", target=_BoundedXmlTree())
    return ElementTree.fromstring(data, parser=parser)


def _validate_docx(package: zipfile.ZipFile) -> ElementTree.Element:
    entries = package.infolist()
    if len(entries) > 512 or sum(entry.file_size for entry in entries) > _MAX_PACKAGE_BYTES:
        raise _MediaRefusal("DOCX package exceeds limits")
    names = set()
    for entry in entries:
        name = entry.filename.casefold()
        parts = name.rstrip("/").split("/")
        if (entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or stat.S_ISLNK(entry.external_attr >> 16)
                or entry.orig_filename != entry.filename or name in names or "\\" in name or ":" in name
                or any(part in {"", ".", ".."} for part in parts)):
            raise _MediaRefusal("invalid DOCX package entry")
        if "embeddings" in parts or any(active in name for active in _ACTIVE_PARTS):
            raise _MediaRefusal("DOCX includes active content")
        names.add(name)

    types = _package_xml(package, "[Content_Types].xml")
    if types.tag != _CONTENT_NS + "Types" or not any(
        entry.tag == _CONTENT_NS + "Override" and entry.get("PartName") == "/word/document.xml"
        and entry.get("ContentType") == "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
        for entry in types
    ):
        raise _MediaRefusal("invalid DOCX content types")
    for entry in types:
        if any(active in entry.get("ContentType", "").casefold() for active in _ACTIVE_PARTS):
            raise _MediaRefusal("DOCX includes active content")
    document = None
    for entry in entries:
        name = entry.filename.casefold()
        if name.endswith(".rels"):
            relationships = _package_xml(package, entry.filename)
            if relationships.tag != _REL_NS + "Relationships":
                raise _MediaRefusal("invalid DOCX relationships")
            for relationship in relationships:
                relationship_type = relationship.get("Type", "").casefold()
                target = relationship.get("Target", "")
                if (relationship.get("TargetMode", "Internal") != "Internal"
                        or not target or ":" in target or "\\" in target or target.startswith("//")
                        or any(active in relationship_type for active in _ACTIVE_PARTS)
                        or relationship_type.endswith("/package")):
                    raise _MediaRefusal("DOCX includes external or active content")
        elif name.endswith(".xml") and name != "[content_types].xml":
            part = _package_xml(package, entry.filename)
            for node in part.iter():
                if node.tag in _ACTIVE_WORD_TAGS:
                    raise _MediaRefusal("DOCX includes active content")
                if node.tag in _HIDDEN_WORD_TAGS and node.get(_WORD_NS + "val") not in _DISABLED_WORD_VALUES:
                    raise _MediaRefusal("DOCX includes hidden text properties")
            if entry.filename == "word/document.xml":
                document = part
    if document is None:
        raise _MediaRefusal("missing DOCX document")
    return document


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    pieces = []
    for node in paragraph.iter():
        if node.tag == _WORD_NS + "t":
            text = node.text or ""
            if any(category(char) in _TEXT_CONTROLS for char in text):
                raise _MediaRefusal("DOCX contains disallowed text controls")
            pieces.append(text)
        elif node.tag in (_WORD_NS + "tab", _WORD_NS + "br", _WORD_NS + "cr"):
            pieces.append(" ")
        elif node.tag == _WORD_NS + "p" and node is not paragraph:
            raise _MediaRefusal("DOCX contains nested paragraphs")
    return "".join(pieces).strip()


def _docx(source: bytes) -> bytes:
    if not source.startswith(b"PK\x03\x04"):
        raise _MediaRefusal("invalid DOCX signature")
    with zipfile.ZipFile(io.BytesIO(source)) as package:
        document = _validate_docx(package)
    body = document.find(_WORD_NS + "body")
    if document.tag != _WORD_NS + "document" or body is None:
        raise _MediaRefusal("invalid DOCX document body")
    if any(node.tag in _UNSUPPORTED_WORD_TAGS for node in body.iter()):
        raise _MediaRefusal("DOCX contains unsupported text layout")

    rendition = bytearray()
    for number, paragraph in enumerate(body.iter(_WORD_NS + "p"), start=1):
        text = _paragraph_text(paragraph)
        if not text:
            continue
        rendition.extend(f"[Paragraph {number}] {text}\n".encode("utf-8"))
        if len(rendition) > _MAX_TEXT_BYTES:
            raise _MediaRefusal("DOCX rendition exceeds limits")
    if not rendition:
        raise _MediaRefusal("DOCX has no supported text")
    return bytes(rendition)
