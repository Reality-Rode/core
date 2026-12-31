"""Shared and picked up images and video. Everything here is synthetic."""
import base64
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import random
import sqlite3
import struct
import subprocess
import sys
import time
import zlib

import pytest
from PIL import Image

from pipeline import project_board, showcase
from pipeline.export_ui import export_ui
from pipeline.org_context import resolve_org
from pipeline.project_board import BoardError
from pipeline.record_backup import BackupError

NOW = "2026-01-02T10:00:00Z"
MP4 = struct.pack(">I", 24) + b"ftypisom" + b"\0\0\2\0isommp42" + b"\0" * 200
MOV = struct.pack(">I", 20) + b"ftypqt  " + b"\0\0\2\0qt  " + b"\0" * 200
WEBM = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08\x42\x82\x84webm" + b"\0" * 200


def picture(color=(200, 30, 30), size=(64, 32), kind="PNG", **options):
    Image.new("RGB", size, color).save(out := io.BytesIO(), kind, **options)
    return out.getvalue()


def noise(size, seed=1, kind="PNG"):
    Image.frombytes("RGB", size, random.Random(seed).randbytes(size[0] * size[1] * 3)).save(out := io.BytesIO(), kind)
    return out.getvalue()


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def link(path, target, *, folder=False):
    """A folder junction on Windows, otherwise a symbolic link."""
    if folder and os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(target)], check=True, capture_output=True)
        return
    try:
        path.symlink_to(target, target_is_directory=folder)
    except OSError:
        pytest.skip("This system does not allow creating a symbolic link")


class Place:
    def __init__(self, tmp_path, org_id="default"):
        self.code, self.app, self.org_id = tmp_path / "code", tmp_path / "app", org_id
        home = self.code if org_id == "default" else self.code / "orgs" / org_id
        (home / "data").mkdir(parents=True)
        self.app.mkdir(exist_ok=True)
        if org_id != "default":
            write(home / "org.yaml", json.dumps({"id": org_id, "name": org_id}).encode())
        self.org = resolve_org(self.code, org_id)
        self.data, self.previews = home / "data", home / "data" / "previews"
        self.media = self.previews / "media"
        self.session("one")

    def session(self, sid, *, run=None, root=None, data=None, **extra):
        write((data or self.data) / "role-sessions" / f"{sid}.json", json.dumps({
            "session_id": sid, "org_id": self.org_id, "task": f"Task {sid}", "updated_at": NOW, "workflow_run_id": run,
            "git_baseline": {"worktree_root": str(root or self.app)}, **extra}).encode())

    def turn(self, sid, number, *names, at=None, **extra):
        at = at or showcase._time(time.time())
        with (self.data / "role-runs.jsonl").open("a", encoding="utf-8", newline="") as log:
            log.write(json.dumps({"id": f"run-{sid}-{number}", "org_id": self.org_id, "timestamp": at, "outcome": "passed",
                                  "git_check": {"changed": list(names)}, **extra}) + "\n")

    def add(self, name="shot.png", content=None, session="one", caption=""):
        if content is not None:
            write(self.app / name, content)
        return showcase.share(self.org, session, name, caption)

    def pickup(self):
        added, picker = 0, showcase.Pickup(self.org)
        while (reply := picker.run())["more"]:
            added += reply["added"]
        return added + reply["added"]

    def items(self):
        return {item["name"]: item for item in showcase._load(self.org)["items"]}

    def files(self):
        return {path.name for path in self.media.iterdir()} if self.media.exists() else set()

    def board(self, **selector):
        board = project_board.Board(self.org)
        return board.reply({"kind": "items", **selector} if selector else {"kind": "index"})


@pytest.fixture(autouse=True)
def patient(monkeypatch):
    monkeypatch.setattr(project_board, "_BUDGET_SECONDS", 600)
    monkeypatch.setattr(showcase, "_BUDGET_SECONDS", 600)


@pytest.fixture
def place(tmp_path):
    return Place(tmp_path)


# Files outside the project


def refused(place, name, match=None):
    with pytest.raises(BoardError, match=match) as caught:
        showcase.share(place.org, "one", str(name))
    assert str(place.app.parent) not in str(caught.value)
    assert place.files() == set() and place.items() == {}


def test_paths_outside_the_project_are_refused(place, tmp_path):
    outside = write(tmp_path / "private" / "secret.png", picture())
    write(tmp_path / "app-other" / "near.png", picture())
    write(place.app / "in" / "ok.png", picture())
    for name in (outside, "../private/secret.png", "in/../../private/secret.png", "in/../in/ok.png",
                 tmp_path / "app-other" / "near.png", "", ".", "\0.png", "//host/share/a.png", place.app):
        refused(place, name)
    if os.name == "nt":
        for name in (r"\\host\share\a.png", r"\\?\C:\a.png", r"\\.\PhysicalDrive0.png", "C:a.png", r"\a.png",
                     "in/ok.png:hidden.png", "in/ok.png::$DATA", "in/ok.png.", "in/ok.png ", "con.png", "in/NUL.png"):
            refused(place, name)
    assert place.add("in/ok.png")["stored"]
    assert showcase.share(place.org, "one", str(place.app / "in" / "ok.png"))["name"] == "in/ok.png"


def test_links_out_of_the_project_are_refused_and_never_opened(place, tmp_path, monkeypatch):
    write(tmp_path / "private" / "secret.png", picture())
    link(place.app / "shots", tmp_path / "private", folder=True)
    real = showcase._open_plain
    monkeypatch.setattr(showcase, "_open_plain", lambda path: real(path) if path.suffix == ".jsonl" else pytest.fail("opened"))
    refused(place, "shots/secret.png", "Links")
    place.turn("one", 1, "shots/secret.png")
    assert place.pickup() == 0 and place.files() == set()


def test_a_file_link_is_refused(place, tmp_path):
    link(place.app / "a.png", write(tmp_path / "private" / "secret.png", picture()))
    refused(place, "a.png", "Links")


def test_a_hard_link_is_refused(place, tmp_path):
    secret = write(tmp_path / "private" / "secret.png", picture())
    os.link(secret, place.app / "a.png")
    refused(place, "a.png", "hard link")


def test_a_folder_swapped_for_a_link_after_the_check_is_refused(place, tmp_path, monkeypatch):
    write(tmp_path / "private" / "a.png", picture((1, 2, 3)))
    write(place.app / "shots" / "a.png", picture())
    real = showcase._open_plain

    def swap(path):
        (place.app / "shots").rename(place.app / "moved")
        link(place.app / "shots", tmp_path / "private", folder=True)
        return real(path)

    monkeypatch.setattr(showcase, "_open_plain", swap)
    refused(place, "shots/a.png", "inside")


def test_a_file_swapped_for_a_link_after_the_check_is_refused(place, tmp_path, monkeypatch):
    secret = write(tmp_path / "private" / "a.png", picture((1, 2, 3)))
    link(tmp_path / "probe", secret)
    write(place.app / "a.png", picture())
    real = showcase._open_plain

    def swap(path):
        path.unlink()
        path.symlink_to(secret)
        return real(path)

    monkeypatch.setattr(showcase, "_open_plain", swap)
    refused(place, "a.png")


def test_what_was_opened_is_what_is_saved(place, tmp_path, monkeypatch):
    """Replacing the file after it was opened changes nothing, as it is never opened again."""
    first, second = picture((1, 1, 1)), picture((2, 2, 2))
    write(place.app / "a.png", first)
    real = showcase._opened_path

    def swap(descriptor):
        found = real(descriptor)
        (place.app / "a.png").rename(tmp_path / "old.png")
        write(place.app / "a.png", second)
        return found

    monkeypatch.setattr(showcase, "_opened_path", swap)
    place.add("a.png")
    assert (place.media / f"{hashlib.sha256(first).hexdigest()}.png").read_bytes() == first


def test_git_and_every_kind_of_record_are_refused(tmp_path):
    place = Place(tmp_path)
    engine = place.app / "packages" / "pipeline" / "src" / "pipeline"
    engine.mkdir(parents=True)
    for name in (".git/a.png", "sub/.GIT/a.png", "data/a.png", "data/previews/media/a.png", "traces/a.png",
                 "research/a.png", "orgs/other/knowledge/a.png"):
        write(place.app / name, picture())
        refused(place, name, "inside")
    # The project can be the folder that holds the harness itself.
    place.session("one", root=tmp_path)
    for name in ("code/data/a.png", "code/orgs/other/a.png", "app/data/a.png"):
        write(tmp_path / name, picture())
        refused(place, name, "inside")
    write(place.app / "docs" / "data" / "fine.png", picture())
    assert showcase.share(place.org, "one", "app/docs/data/fine.png")["stored"]


@pytest.mark.parametrize("root", ["gone", "//host/share", "relative", None])
def test_an_unusable_project_folder_is_refused(place, tmp_path, root):
    write(place.app / "a.png", picture())
    place.session("one", root={"gone": tmp_path / "gone", None: Path(tmp_path.anchor)}.get(root, root))
    refused(place, place.app / "a.png", "project folder")


def test_the_projects_folder_can_be_reached_through_a_link_above_it(place, tmp_path):
    write(place.app / "a.png", picture())
    link(tmp_path / "alias", place.app, folder=True)
    place.session("one", root=tmp_path / "alias")
    assert showcase.share(place.org, "one", str(tmp_path / "alias" / "a.png"))["name"] == "a.png"
    place.session("two")
    assert showcase.share(place.org, "two", "a.png")["version"] == 1 and len(place.items()) == 1


# What a file contains


@pytest.mark.parametrize("name,content", [
    ("a.png", b"plain text"), ("a.png", b""), ("a.png", MP4), ("a.mp4", picture()), ("a.txt", picture()), ("a", picture()),
    ("a.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"), ("a.png", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
    ("a.png", b"<!doctype html><script>1</script>"), ("a.html", b"<p>"), ("a.png", b"\x89PNG\r\n\x1a\n" + b"junk" * 9),
    ("a.jpg", b"\xff\xd8\xff" + b"junk" * 9), ("a.png", picture(kind="BMP")), ("a.webm", WEBM.replace(b"webm", b"mkv ")),
    ("a.mp4", MP4.replace(b"ftypisom", b"ftypheic")), ("a.webp", b"RIFF\0\0\0\0WEBPjunkjunkjunkjunk"),
])
def test_other_contents_are_refused(place, name, content):
    write(place.app / name, content)
    refused(place, name)


@pytest.mark.parametrize("name,content,ext", [
    ("a.png", picture(), "png"), ("a.JPG", picture(kind="JPEG"), "jpg"), ("a.jpeg", picture(kind="JPEG"), "jpg"),
    ("a.webp", picture(kind="WEBP"), "webp"), ("b.webp", picture(kind="WEBP", lossless=True), "webp"),
    ("a.gif", picture(kind="GIF"), "gif"), ("wrong.png", picture(kind="JPEG"), "jpg"),
    ("a.mp4", MP4, "mp4"), ("a.mov", MOV, "mov"), ("a.webm", WEBM, "webm"),
])
def test_supported_contents_are_copied_unchanged(place, name, content, ext):
    reply = place.add(name, content, caption="A caption")
    image = reply["kind"] == "image"
    assert reply["stored"] and reply["thumbnail"] == image and "note" not in reply
    [version] = place.items()[name]["versions"]
    assert version["ext"] == ext and (version["width"], version["height"]) == ((64, 32) if image else (None, None))
    saved = place.media / f"{hashlib.sha256(content).hexdigest()}.{ext}"
    assert saved.read_bytes() == content and saved.stat().st_nlink == 1
    assert len(place.files()) == 1 + image


def png_header(width, height):
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = lambda kind, body: struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0" * 1000)) + chunk(b"IEND", b"")


def test_images_with_too_many_pixels_are_refused_before_decoding(place, monkeypatch):
    monkeypatch.setattr(Image.Image, "thumbnail", lambda *args, **kwargs: pytest.fail("decoded"))
    bombs = {"a.png": png_header(60_000, 60_000), "b.png": png_header(10_000, 5001),
             "c.gif": b"GIF89a" + struct.pack("<HH", 65535, 65535) + b"\0\0\0;",
             "d.webp": b"RIFF\x16\0\0\0WEBPVP8X\x0a\0\0\0\0\0\0\0\xff\x3f\0\xff\x3f\0"}
    jpeg = bytearray(picture(kind="JPEG"))
    at = jpeg.index(b"\xff\xc0")
    jpeg[at + 5:at + 9] = struct.pack(">HH", 60_000, 60_000)
    for name, content in {**bombs, "e.jpg": bytes(jpeg)}.items():
        write(place.app / name, content)
        refused(place, name, "too many pixels")


def test_a_truncated_image_is_kept_without_a_thumbnail(place):
    reply = place.add("a.png", noise((200, 200))[:20_000])
    assert reply["stored"] and not reply["thumbnail"]
    assert place.board()["projects"][0]["unsorted_previews"] == 1


def test_thumbnails_are_small_upright_and_carry_no_details(place):
    exif = Image.Exif()
    exif[0x0112], exif[0x010E] = 6, "PRIVATE-DETAIL"
    reply = place.add("a.jpg", picture(size=(1200, 600), kind="JPEG", exif=exif, icc_profile=b"PRIVATE-DETAIL" * 20))
    [version] = place.items()["a.jpg"]["versions"]
    assert reply["thumbnail"] and (version["width"], version["height"]) == (600, 1200)
    raw = (place.media / f"{version['sha']}.thumb.webp").read_bytes()
    assert Image.open(io.BytesIO(raw)).size == (240, 480)
    assert not any(part in raw for part in (b"PRIVATE", b"EXIF", b"ICCP", b"XMP"))
    frames = [Image.new("RGB", (900, 300), color) for color in ("red", "blue")]
    frames[0].save(out := io.BytesIO(), "GIF", save_all=True, append_images=frames[1:])
    place.add("b.gif", out.getvalue())
    thumb = Image.open(place.media / f"{place.items()['b.gif']['versions'][0]['sha']}.thumb.webp")
    assert thumb.size == (480, 160) and getattr(thumb, "n_frames", 1) == 1 and thumb.convert("RGB").getpixel((9, 9))[0] > 200


def test_without_pillow_images_are_still_kept(place, monkeypatch):
    content = picture()
    monkeypatch.setitem(sys.modules, "PIL", None)
    reply = place.add("a.png", content)
    assert reply["stored"] and not reply["thumbnail"] and "pip install pillow" in reply["note"]
    assert place.items()["a.png"]["versions"][0]["width"] == 64
    refused_name = write(place.app / "b.png", png_header(60_000, 60_000)).name
    with pytest.raises(BoardError, match="pixels"):
        place.add(refused_name)
    monkeypatch.undo()
    # Sharing it again once Pillow is there adds the thumbnail.
    assert place.add("a.png")["thumbnail"] and len(place.items()["a.png"]["versions"]) == 1


def test_a_file_that_keeps_changing_is_refused(place, monkeypatch):
    path = write(place.app / "a.png", picture())
    real = showcase._opened_path

    def grow(descriptor):
        with path.open("ab") as stream:
            stream.write(b"more")
        return real(descriptor)

    monkeypatch.setattr(showcase, "_opened_path", grow)
    refused(place, "a.png", "kept changing")


def test_private_names_are_refused_and_captions_cleaned(place):
    write(place.app / "token=sk-ant-REDACTED.png", picture())
    refused(place, "token=sk-ant-REDACTED.png", "private")
    place.add("a.png", picture(), caption=f"From {place.app / 'a.png'}\nAPI_KEY=abcdefghijklmnop1234567890")
    title = place.items()["a.png"]["title"]
    assert str(place.app) not in title and "abcdefghijklmnop" not in title and "\n" not in title


# Versions and space


def test_an_overwritten_image_keeps_its_earlier_version(place):
    first, second = picture((1, 1, 1)), picture((2, 2, 2))
    assert place.add("a.png", first)["version"] == 1
    assert place.add("a.png", first)["version"] == 1
    assert place.add("a.png", second)["version"] == 2
    [row] = place.board(unsorted=place.board()["projects"][0]["id"])["previews"]
    assert [v["sha"] for v in row["versions"]] == [hashlib.sha256(c).hexdigest() for c in (second, first)]
    assert [v["number"] for v in row["versions"]] == [2, 1] and all(v["stored"] and v["thumb"] for v in row["versions"])
    # Going back to the first content makes it the latest again without a third version.
    assert place.add("a.png", first)["version"] == 2
    assert place.items()["a.png"]["versions"][-1]["sha"] == hashlib.sha256(first).hexdigest()


def test_the_same_content_is_stored_once_and_outlives_one_owner(place):
    ids = [place.add(name, picture())["id"] for name in ("a.png", "b.png")]
    assert len(set(ids)) == 2 and len(place.files()) == 2
    showcase.save(place.org, {"action": "remove", "id": ids[0]})
    assert len(place.files()) == 2
    showcase.save(place.org, {"action": "remove", "id": ids[1]})
    assert place.files() == set()


def test_only_the_newest_versions_are_kept(place):
    for number in range(12):
        place.add("a.png", picture((number, 0, 0)))
    assert len(place.items()["a.png"]["versions"]) == 10 and len(place.files()) == 20


def test_large_files_are_listed_without_a_copy(place, monkeypatch):
    monkeypatch.setattr(showcase, "MAX_FILE_BYTES", {"image": 2000, "video": 100})
    for name, content in (("a.png", noise((60, 60))), ("a.mp4", MP4)):
        reply = place.add(name, content)
        assert not reply["stored"] and "too large" in reply["note"]
        assert place.add(name)["version"] == 1
    assert place.files() == set()
    assert place.add("a.mp4", MP4 + b"changed")["version"] == 2
    row = place.board(unsorted=place.board()["projects"][0]["id"])["previews"][0]
    assert row["versions"][0]["reason"] == "too_large" and not row["versions"][0]["stored"]


def usage(place):
    return sum(path.stat().st_size for path in place.media.iterdir())


@pytest.fixture
def small(place, monkeypatch):
    """Room for three of these images. Everything written is checked against the limit."""
    monkeypatch.setattr(showcase, "_pillow", lambda: None)
    contents = [noise((40, 40), seed) for seed in range(12)]
    monkeypatch.setattr(showcase, "MAX_BYTES", 3 * max(map(len, contents)) + 50)
    real = showcase._atomic_write_bytes

    def checked(path, content):
        assert usage(place) + len(content) <= showcase.MAX_BYTES
        real(path, content)

    monkeypatch.setattr(showcase, "_atomic_write_bytes", checked)
    return contents


def test_automatic_files_make_room_before_shared_ones(place, small):
    place.add("shared.png", small[0])
    write(place.app / "auto.png", small[1])
    place.turn("one", 1, "auto.png")
    assert place.pickup() == 1
    place.add("a.png", small[2])
    place.add("b.png", small[3])
    stored = {name: item["versions"][-1]["stored"] for name, item in place.items().items()}
    assert stored == {"shared.png": True, "auto.png": False, "a.png": True, "b.png": True}
    assert place.items()["auto.png"]["versions"][-1]["reason"] == "no_space"
    place.add("c.png", small[4])
    assert not place.items()["shared.png"]["versions"][-1]["stored"] and place.items()["a.png"]["versions"][-1]["stored"]


def test_older_versions_leave_first_and_are_dropped(place, small):
    for content in small[:4]:
        place.add("a.png", content)
    versions = place.items()["a.png"]["versions"]
    assert [v["sha"] for v in versions] == [hashlib.sha256(c).hexdigest() for c in small[1:4]]
    assert all(v["stored"] for v in versions)


def test_pinned_items_are_never_removed(place, small):
    for number in range(3):
        reply = place.add(f"{number}.png", small[number])
        showcase.save(place.org, {"action": "pin", "id": reply["id"], "pinned": True})
    before = place.files()
    reply = place.add("new.png", small[5])
    assert not reply["stored"] and "no space" in reply["note"] and place.files() == before
    showcase.save(place.org, {"action": "pin", "id": place.items()["0.png"]["id"], "pinned": False})
    assert place.add("new.png")["stored"] and place.items()["new.png"]["versions"][0]["reason"] is None


def test_a_copy_that_cannot_be_deleted_still_counts(place, small, monkeypatch):
    for number in range(3):
        place.add(f"{number}.png", small[number])
    monkeypatch.setattr(Path, "unlink", lambda *args, **kwargs: (_ for _ in ()).throw(PermissionError("open")))
    assert not place.add("new.png", small[5])["stored"]
    monkeypatch.undo()
    assert usage(place) <= 3 * max(map(len, small)) + 50


def test_a_full_disk_lists_the_file_without_a_copy(place, monkeypatch):
    real = showcase._atomic_write_bytes

    def full(path, content):
        if path.name.endswith(".thumb.webp"):
            raise OSError(28, "No space left on device")
        real(path, content)

    monkeypatch.setattr(showcase, "_atomic_write_bytes", full)
    assert not place.add("a.png", picture())["stored"] and place.files() == set()


def test_the_number_of_items_is_limited(place, monkeypatch):
    monkeypatch.setattr(showcase, "MAX_ITEMS", 3)
    ids = [place.add(f"{number}.png", picture((number, 0, 0)))["id"] for number in range(3)]
    showcase.save(place.org, {"action": "pin", "id": ids[0], "pinned": True})
    write(place.app / "auto.png", picture((9, 9, 9)))
    place.turn("one", 1, "auto.png")
    # A picked up file never takes the place of a shared one.
    assert place.pickup() == 0 and set(place.items()) == {"0.png", "1.png", "2.png"}
    place.add("3.png", picture((3, 0, 0)))
    assert set(place.items()) == {"0.png", "2.png", "3.png"} and len(place.files()) == 6
    for item in place.items().values():
        showcase.save(place.org, {"action": "pin", "id": item["id"], "pinned": True})
    with pytest.raises(BoardError, match="pinned"):
        place.add("4.png", picture((4, 0, 0)))


def test_files_left_by_a_crash_are_removed_but_others_stay(place):
    place.add("a.png", picture())
    kept = place.files()
    for name in ("0" * 64 + ".png", "1" * 64 + ".thumb.webp", f".{'2' * 64}.png.abc.tmp", "notes.txt"):
        write(place.media / name, b"x")
    place.add("b.png", picture((5, 5, 5)))
    assert kept < place.files() and len(place.files()) == 5 and "notes.txt" in place.files()


def test_a_crash_before_the_index_is_saved_leaves_no_broken_promise(place, monkeypatch):
    place.add("a.png", picture())
    monkeypatch.setattr(showcase, "_write", lambda *args: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        place.add("a.png", picture((7, 7, 7)))
    monkeypatch.undo()
    assert len(place.items()["a.png"]["versions"]) == 1 and len(place.files()) == 4
    showcase.save(place.org, {"action": "remove", "id": place.items()["a.png"]["id"]})
    assert place.files() == set()


WRITER = """
import sys
from pathlib import Path
from pipeline import showcase
from pipeline.org_context import resolve_org
org = resolve_org(Path(sys.argv[1]))
showcase.MAX_BYTES = int(sys.argv[3])
real = showcase._atomic_write_bytes
def checked(path, content):
    assert sum(p.stat().st_size for p in path.parent.iterdir()) + len(content) <= showcase.MAX_BYTES
    real(path, content)
showcase._atomic_write_bytes = checked
for number in range(12):
    reply = showcase.share(org, "one", f"{sys.argv[2]}-{number}.png")
    assert reply["stored"], reply
"""


def test_two_processes_adding_at_once_lose_nothing_and_stay_within_the_limit(place):
    contents = {f"{side}-{number}.png": noise((60, 60), seed=number + 100 * (side == "b"))
                for side in "ab" for number in range(12)}
    for name, content in contents.items():
        write(place.app / name, content)
    limit = 10 * max(map(len, contents.values()))
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    writers = [subprocess.Popen([sys.executable, "-B", "-c", WRITER, str(place.code), side, str(limit)],
                                stderr=subprocess.PIPE, text=True, env=env) for side in "ab"]
    seen = 0
    while any(writer.poll() is None for writer in writers):
        try:
            seen = max(seen, usage(place))
        except OSError:
            pass  # Files come and go meanwhile.
    for writer in writers:
        assert writer.communicate()[1] == "" and writer.returncode == 0
    assert 0 < seen <= limit and usage(place) <= limit
    items = place.items()
    assert set(items) == set(contents)
    wanted = {name for item in items.values() for version in item["versions"] for name in project_board.media_names(version)}
    assert wanted == place.files() and len(wanted) >= 8


# Sessions


def test_unknown_foreign_and_compared_sessions_are_refused(place):
    write(place.app / "a.png", picture())
    place.session("trial", experiment_id="exp-1")
    place.session("foreign", org_id="studio")
    place.session("managed")
    place.session("arm", run="run-managed")
    with closing(sqlite3.connect(place.data / "workflow-v2.sqlite3")) as db, db:
        db.execute("CREATE TABLE runs (run_id, state, organization_id)")
        db.execute("CREATE TABLE assignments (run_id, snapshot)")
        db.execute("CREATE TABLE events (run_id, record)")
        db.execute("INSERT INTO runs VALUES ('run-managed', '{}', 'default')")
        db.execute("""INSERT INTO assignments VALUES ('run-managed', '{"session_id": "managed"}')""")
    trials = place.data / "experiments" / "sessions"
    place.session("hidden", data=trials)
    write(trials / "role-runs.jsonl", json.dumps({
        "id": "run-hidden-1", "timestamp": NOW, "git_check": {"changed": ["a.png"]}}).encode() + b"\n")
    for sid in ("nobody", "trial", "foreign", "managed", "arm", "hidden", "../role-sessions/one", ""):
        with pytest.raises(BoardError):
            showcase.share(place.org, sid, "a.png")
        place.turn(sid, 1, "a.png")
    place.turn("one", 1, "a.png", experiment_id="exp-1")
    place.turn("one", 2, "a.png", org_id="studio")
    assert place.pickup() == 0 and place.items() == {}
    assert place.add("a.png")["stored"]


def test_organizations_keep_their_own_previews(tmp_path):
    studio = Place(tmp_path, "studio")
    (studio.code / "data").mkdir()
    studio.add("a.png", picture(), caption="Private to the studio")
    default = resolve_org(studio.code)
    assert showcase._load(default)["items"] == [] and not (studio.code / "data" / "previews").exists()
    with pytest.raises(BoardError, match="No session"):
        showcase.share(default, "one", "a.png")
    [row] = studio.board(unsorted=studio.board()["projects"][0]["id"])["previews"]
    assert row["title"] == "Private to the studio"


# Pickup


def test_pickup_takes_the_newest_files_that_people_may_want_to_see(place):
    names = [f"shots/{number:02}.png" for number in range(15)]
    now = time.time()
    for number, name in enumerate(names):
        os.utime(write(place.app / name, picture((number, 0, 0))), (now - 100 + number,) * 2)
    skipped = ["Assets/Textures/a.png", "node_modules/b.png", ".cache/c.png", "Library/d.png", "gone.png", "e.txt",
               "../out.png", "shots/bad.png"]
    for name in skipped[:4]:
        write(place.app / name, picture())
    write(place.app / "shots/bad.png", b"text")
    os.utime(place.app / "shots/bad.png", (now - 500,) * 2)
    place.turn("one", 1, *names, *skipped)
    records = {path: path.read_bytes() for path in place.data.rglob("*") if path.is_file()}
    assert place.pickup() == 12
    assert set(place.items()) == set(names[3:]) and all(i["source"] == "auto" for i in place.items().values())
    assert showcase._load(place.org)["more"] == {"one": 4}
    assert {path: path.read_bytes() for path in records} == records
    rows = place.board(unsorted=place.board()["projects"][0]["id"])
    assert rows["previews_total"] == 12 and {row["more"] for row in rows["previews"]} == {4}
    saved = [(place.previews / name).read_bytes() for name in ("index.json", "pickup.json")]
    assert place.pickup() == 0
    assert [(place.previews / name).read_bytes() for name in ("index.json", "pickup.json")] == saved


def test_files_changed_long_after_a_turn_are_left_for_a_later_one(place):
    write(place.app / "a.png", picture())
    place.turn("one", 1, "a.png", at=showcase._time(time.time() - 3600))
    assert place.pickup() == 0
    place.turn("one", 2, "a.png")
    assert place.pickup() == 1


def test_a_first_pickup_reads_only_the_newest_lines(place, monkeypatch):
    monkeypatch.setattr(showcase, "FIRST_LINES", 5)
    for number in range(9):
        write(place.app / f"{number}.png", picture((number, 0, 0)))
        place.turn("one", number, f"{number}.png")
    assert place.pickup() == 5 and set(place.items()) == {f"{number}.png" for number in range(4, 9)}


def test_a_half_written_line_waits_and_bad_lines_are_skipped(place):
    for name in "abc":
        write(place.app / f"{name}.png", picture((ord(name), 0, 0)))
    place.turn("one", 1, "a.png")
    log = place.data / "role-runs.jsonl"
    whole = log.read_bytes()
    second = whole.replace(b"a.png", b"b.png")
    log.write_bytes(whole + b"{broken\n[]\n" + b'{"git_check": 5}\n' + second[:40])
    assert place.pickup() == 1 and set(place.items()) == {"a.png"}
    with log.open("ab") as stream:
        stream.write(second[40:])
    assert place.pickup() == 1 and set(place.items()) == {"a.png", "b.png"}


def test_a_truncated_or_replaced_log_is_read_again(place):
    for name in "abcd":
        write(place.app / f"{name}.png", picture((ord(name), 0, 0)))
    log = place.data / "role-runs.jsonl"
    place.turn("one", 1, "a.png")
    place.turn("one", 2, "a.png")
    assert place.pickup() == 1
    log.write_bytes(b"")
    place.turn("one", 3, "b.png")
    assert place.pickup() == 1
    size = log.stat().st_size
    log.unlink()
    place.turn("one", 4, "c.png")
    assert log.stat().st_size == size and place.pickup() == 1
    # Rewritten in place and longer than before.
    log.write_bytes(b"")
    place.turn("one", 5, "d.png")
    place.turn("one", 6, "c.png")
    assert place.pickup() == 1 and len(place.items()) == 4


def test_a_long_log_is_read_in_parts(place, monkeypatch):
    place.turn("one", 0, "none.txt")
    place.pickup()
    monkeypatch.setattr(showcase, "_LOG_CHUNK", 600)
    for number in range(9):
        write(place.app / f"{number}.png", picture((number, 0, 0)))
        place.turn("one", number, f"{number}.png")
    with (place.data / "role-runs.jsonl").open("ab") as log:
        log.write(b"x" * 2000 + b"\n")
    write(place.app / "last.png", picture((99, 0, 0)))
    place.turn("one", 10, "last.png")
    assert place.pickup() == 10


def test_pickup_stops_in_time_and_continues(place, monkeypatch):
    for number in range(4):
        write(place.app / f"{number}.png", picture((number, 0, 0)))
    place.turn("one", 1, *(f"{number}.png" for number in range(4)))
    picker, clock = showcase.Pickup(place.org), [0.0]
    monkeypatch.setattr(showcase, "_BUDGET_SECONDS", 5)
    monkeypatch.setattr(showcase.time, "monotonic", lambda: clock.__setitem__(0, clock[0] + 2) or clock[0])
    monkeypatch.setattr(showcase, "_waiting", lambda lock, seconds: lock())
    replies = []
    while not replies or replies[-1]["more"]:
        replies.append(picker.run())
        assert len(replies) < 20
    assert len(replies) > 2 and sum(reply["added"] for reply in replies) == 4


def test_nothing_is_read_or_decoded_under_the_lock(place, monkeypatch):
    from pipeline.session_management import _LOCKS

    real = {name: getattr(showcase, name) for name in ("_open_plain", "_picture")}
    for name, function in real.items():
        def outside(*args, _function=function):
            assert not getattr(_LOCKS, "held", ())
            return _function(*args)

        monkeypatch.setattr(showcase, name, outside)
    place.add("a.png", picture())
    write(place.app / "b.png", picture((3, 3, 3)))
    place.turn("one", 1, "b.png")
    assert place.pickup() == 1


def test_a_share_wins_over_a_picked_up_file(place):
    write(place.app / "a.png", picture())
    place.turn("one", 1, "a.png")
    place.pickup()
    assert place.add("a.png", caption="The new menu")["version"] == 1
    write(place.app / "a.png", picture((8, 8, 8)))
    place.turn("one", 2, "a.png")
    assert place.pickup() == 1
    item = place.items()["a.png"]
    assert (item["source"], item["title"], len(item["versions"])) == ("shared", "The new menu", 2)


def test_removed_content_is_not_picked_up_again(place):
    first, second = picture((1, 1, 1)), picture((2, 2, 2))
    write(place.app / "a.png", first)
    place.turn("one", 1, "a.png")
    place.pickup()
    showcase.save(place.org, {"action": "remove", "id": place.items()["a.png"]["id"]})
    assert place.files() == set()
    write(place.app / "copy.png", first)
    place.turn("one", 2, "a.png", "copy.png")
    assert place.pickup() == 1 and set(place.items()) == {"copy.png"}  # Only that file's content was removed.
    write(place.app / "a.png", second)
    place.turn("one", 3, "a.png")
    assert place.pickup() == 1
    assert place.add("a.png", first)["stored"]  # Sharing it is a choice.


def test_excluded_folders_apply_to_later_pickups_only(place):
    write(place.app / "Shots/a.png", picture((1, 0, 0)))
    place.turn("one", 1, "Shots/a.png")
    place.pickup()
    reply = showcase.save(place.org, {"action": "exclude", "folder": "Shots", "excluded": True})
    assert reply == {"ok": True, "excluded_folders": ["Shots"]}
    for name in ("Shots/b.png", "shots/sub/c.png", "Shots-other/d.png"):
        write(place.app / name, picture((len(name), 1, 0)))
    place.turn("one", 2, "Shots/b.png", "Shots/sub/c.png", "Shots-other/d.png")
    assert place.pickup() == 1 and set(place.items()) == {"Shots/a.png", "Shots-other/d.png"}
    assert place.board(unsorted=place.board()["projects"][0]["id"])["excluded_folders"] == ["Shots"]
    showcase.save(place.org, {"action": "exclude", "folder": "shots", "excluded": False})
    place.turn("one", 3, "Shots/b.png")
    assert place.pickup() == 1


@pytest.mark.parametrize("request_", [
    None, [], {"action": "pin"}, {"action": "pin", "id": "x", "pinned": 1}, {"action": "nope"}, {"action": ["pin"]},
    {"action": "remove", "id": "x"}, {"action": "remove", "id": {}}, {"action": "remove", "id": "x", "extra": 1},
    *({"action": "exclude", "folder": folder, "excluded": True}
      for folder in ("", ".", "..", "a/../b", "/etc", "a//b", "C:\\Users", "a\nb", 5, None, "x" * 2000)),
])
def test_invalid_choices_are_refused(place, request_):
    with pytest.raises(BoardError):
        showcase.save(place.org, request_)


# Repairs after two reviews


def scans(count, side=200):
    """A valid progressive JPEG whose scans after the first add nothing."""
    part = lambda marker, body: b"\xff" + bytes([marker]) + struct.pack(">H", len(body) + 2) + body
    blocks = ((side + 7) // 8) ** 2
    codes = b"\x01" + b"\0" * 15
    head = (b"\xff\xd8" + part(0xDB, b"\0" + b"\x01" * 64)
            + part(0xC2, struct.pack(">BHHB", 8, side, side, 1) + b"\x01\x11\0")
            + part(0xC4, b"\0" + codes + b"\0") + part(0xC4, b"\x10" + codes + b"\xe0"))
    return (head + part(0xDA, b"\x01\x01\0\0\0\0") + b"\0" * (blocks // 8 + 1)
            + (part(0xDA, b"\x01\x01\0\x01\x3f\0") + b"\0" * (-(-blocks // 16384) * 15 // 8 + 1)) * (count - 1) + b"\xff\xd9")


def test_a_jpeg_with_very_many_scans_is_not_decoded(place, monkeypatch):
    assert place.add("few.jpg", scans(20))["thumbnail"]
    monkeypatch.setattr(Image.Image, "thumbnail", lambda *args, **kwargs: pytest.fail("decoded"))
    reply = place.add("many.jpg", scans(3000))
    assert reply["stored"] and not reply["thumbnail"]


STOPPED = """
import os, sys
from pathlib import Path
from pipeline import showcase
from pipeline.org_context import resolve_org
showcase._pillow = lambda: os._exit(7)
showcase.Pickup(resolve_org(Path(sys.argv[1]))).run()
"""


def test_an_image_that_stops_the_worker_is_not_decoded_again(place):
    now = time.time()
    for number, name in enumerate(("later.png", "killer.png")):
        os.utime(write(place.app / name, picture((number, 0, 0))), (now - 10 + number,) * 2)
    place.turn("one", 1, "later.png", "killer.png")
    for count in (1, 2):
        done = subprocess.run([sys.executable, "-B", "-c", STOPPED, str(place.code)], env=environment())
        assert done.returncode == 7 and place.items() == {}
        assert list(showcase._load_marks(place.org)["trying"].values()) == [count]
    assert place.pickup() == 2
    versions = {name: item["versions"][0] for name, item in place.items().items()}
    assert versions["killer.png"]["stored"] and not versions["killer.png"]["thumb"] and versions["later.png"]["thumb"]
    # Only its own note stays, so it is not decoded after a removal either, wherever a turn lists it.
    killer = hashlib.sha256((place.app / "killer.png").read_bytes()).hexdigest()
    showcase.save(place.org, {"action": "remove", "id": place.items()["killer.png"]["id"]})
    write(place.app / "copy.png", (place.app / "killer.png").read_bytes())
    for number in (2, 3):
        place.turn("one", number, "killer.png", "copy.png")
        done = subprocess.run([sys.executable, "-B", "-c", STOPPED, str(place.code)], env=environment())
        assert done.returncode == 0 and set(place.items()) == {"later.png", "copy.png"}
        assert set(showcase._load_marks(place.org)["trying"]) == {killer}


@pytest.mark.parametrize("where", ["_opened_path", "_put", "_picture"])
def test_a_worker_closed_once_still_makes_the_thumbnail(place, monkeypatch, where):
    write(place.app / "a.png", picture())
    place.turn("one", 1, "a.png")
    real = getattr(showcase, where)
    for _ in range(1 if where == "_picture" else 3):
        monkeypatch.setattr(showcase, where, lambda *args, **kwargs: (_ for _ in ()).throw(Killed()))
        if where == "_picture":  # A killed process can't clear its note.
            monkeypatch.setattr(showcase, "_save_marks", lambda org, marks, save=showcase._save_marks:
                                save(org, marks) if marks["trying"] else None)
        with pytest.raises(Killed):
            place.pickup()
        monkeypatch.undo()
        assert len(showcase._load_marks(place.org)["trying"]) == (where == "_picture")
    assert getattr(showcase, where) is real and place.pickup() == 1
    assert place.items()["a.png"]["versions"][0]["thumb"]


def test_home_folders_and_those_above_are_no_projects(place, tmp_path, monkeypatch):
    home = tmp_path / "users" / "me"
    write(home / "Pictures" / "a.png", picture())
    write(home / "work" / "app" / "a.png", picture())
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    for root in (home, home.parent, tmp_path):
        place.session("one", root=root)
        refused(place, home / "Pictures" / "a.png", "project folder")
        place.turn("one", 1, (home / "Pictures" / "a.png").relative_to(root).as_posix())
    assert place.pickup() == 0
    place.session("one", root=home / "work" / "app")
    assert place.add("a.png")["stored"]


def test_other_organizations_files_are_never_shown(tmp_path):
    place = Place(tmp_path)
    orgs = place.code / "orgs"
    for name in ("knowledge/a.png", "data/a.png", "project/a.png"):
        write(orgs / "other" / name, picture())
        for root in (orgs, orgs / "other", (orgs / "other" / name).parent):
            place.session("one", root=root)
            refused(place, orgs / "other" / name, "inside")
    studio = Place(tmp_path, "studio")
    studio.session("one", root=orgs / "other")
    refused(studio, orgs / "other" / "project" / "a.png", "inside")
    # An organization's own project can be in its folder. Its records still can't.
    for name in ("project/a.png", "data/b.png"):
        write(orgs / "studio" / name, picture())
    studio.session("one", root=orgs / "studio")
    with pytest.raises(BoardError, match="inside"):
        studio.add("data/b.png")
    assert studio.add("project/a.png")["stored"]


def test_a_share_from_a_linked_worktree_says_where_it_shows(place, tmp_path):
    git = lambda *args: subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", *args],
                                       cwd=place.code, check=True, capture_output=True)
    git("init", "-q")
    write(place.code / "file.txt", b"x")
    git("add", "file.txt")
    git("commit", "-qm", "one")
    linked = tmp_path / "linked"
    git("worktree", "add", "-q", str(linked))
    place.session("far", run="run-1", data=linked / "data")
    # The dashboard's own checkout finds sessions recorded in any checkout.
    reply = place.add("a.png", picture(), session="far")
    assert reply["ok"] and "note" not in reply and place.board()["features"][0]["previews"] == 1
    reply = showcase.share(resolve_org(linked), "far", "a.png")
    assert "only in a dashboard that runs from this checkout (linked)" in reply["note"] and "--repo" in reply["note"]
    assert str(tmp_path) not in reply["note"]
    # The other way round, when the linked checkout is the one with previews.
    assert "(code)" in place.add("a.png", session="far")["note"]


def test_a_picked_up_file_never_takes_space_from_shared_or_newer_ones(place, small):
    for number in range(3):
        place.add(f"shared{number}.png", small[number])
    write(place.app / "auto.png", small[3])
    place.turn("one", 1, "auto.png")
    place.pickup()
    state = lambda: {name: item["versions"][-1]["reason"] for name, item in place.items().items()}
    assert state() == {"shared0.png": None, "shared1.png": None, "shared2.png": None, "auto.png": "no_space"}


def test_the_newest_picked_up_files_keep_their_copies(place, small):
    now = time.time()
    for number in range(8):  # Two turns with four files each. Higher numbers are newer.
        os.utime(write(place.app / f"{number}.png", small[number]), (now - 100 + number,) * 2)
    for turn in (0, 1):
        place.turn("one", turn, *(f"{number}.png" for number in range(turn * 4, turn * 4 + 4)),
                   at=showcase._time(now - 90 + turn))
    kept = lambda: {name for name, item in place.items().items() if item["versions"][-1]["stored"]}
    place.pickup()
    assert kept() == {"5.png", "6.png", "7.png"}
    write(place.app / "8.png", small[8])
    place.turn("one", 3, "8.png")
    place.pickup()
    assert kept() == {"6.png", "7.png", "8.png"}


@pytest.mark.parametrize("problem", ["locked", "changing", "lock", "disk"])
def test_a_passing_problem_does_not_lose_a_file(place, monkeypatch, problem):
    for number, name in enumerate(("a.png", "b.png")):
        write(place.app / name, picture((number, 0, 0)))
    place.turn("one", 1, "a.png", "b.png")
    failing, picker = [True], showcase.Pickup(place.org)
    function = {"locked": "_open_plain", "changing": "_accept", "lock": "_locked", "disk": "_atomic_write_bytes"}[problem]
    real = getattr(showcase, function)
    error = {"locked": PermissionError("in use"), "changing": showcase._Busy("changing"),
             "lock": BackupError("kept locked"), "disk": OSError(28, "full")}[problem]

    def sometimes(*args, **kwargs):
        if failing[0] and not (problem == "locked" and args[0].name != "a.png"):
            raise error
        return real(*args, **kwargs)

    monkeypatch.setattr(showcase, function, sometimes)
    assert picker.run()["more"] is False and picker.run()["more"] is False
    assert showcase._load_marks(place.org)["logs"] == {}
    if problem == "locked":
        assert set(place.items()) == {"b.png"}  # The others don't wait for it.
    failing[0] = False
    picker.run()
    assert {name for name, item in place.items().items() if item["versions"][0]["stored"]} == {"a.png", "b.png"}
    assert showcase._load_marks(place.org)["logs"]


def test_newer_turns_are_picked_up_while_a_busy_file_waits(place, monkeypatch):
    write(place.app / "busy.png", picture())
    place.turn("one", 1, "busy.png")
    picker, tries, real = showcase.Pickup(place.org), [], showcase._accept

    def busy(org, root, name, *args):
        if name == "busy.png":
            tries.append(1)
            raise showcase._Busy("busy")
        return real(org, root, name, *args)

    monkeypatch.setattr(showcase, "_accept", busy)
    picker.run()
    for number in range(2):
        write(place.app / f"{number}.png", picture((number, 0, 0)))
        # Turns keep listing files that are not committed, which must not start the tries again.
        place.turn("one", number + 2, f"{number}.png", "busy.png")
        assert picker.run() == {"more": False, "added": 1} and f"{number}.png" in place.items()
        assert showcase._load_marks(place.org)["logs"] == {}
    # After a restart everything is read again, so the busy file is not lost.
    monkeypatch.setattr(showcase, "_accept", real)
    assert showcase.Pickup(place.org).run()["added"] == 1 and len(place.items()) == 3
    (place.app / "busy.png").write_bytes(picture((9, 9, 9)))
    place.turn("one", 9, "busy.png")
    monkeypatch.setattr(showcase, "_accept", busy)
    tries.clear()
    for _ in range(9):
        picker.run()
    assert len(tries) <= 2 * showcase._TRIES and showcase._load_marks(place.org)["logs"]


def test_a_lasting_problem_ends_after_a_few_tries(place, monkeypatch):
    write(place.app / "a.png", picture())
    place.turn("one", 1, "a.png")
    picker, tries = showcase.Pickup(place.org), []
    monkeypatch.setattr(showcase, "_accept", lambda *args, **kwargs: tries.append(1) or (_ for _ in ()).throw(
        showcase._Busy("busy")))
    for _ in range(9):
        picker.run()
    assert len(tries) == showcase._TRIES and showcase._load_marks(place.org)["logs"]


class Killed(BaseException):
    pass


def test_a_stop_before_the_copy_is_written_is_repaired(place, small, monkeypatch):
    now = time.time()
    for number in range(4):
        write(place.app / f"{number}.png", small[number])
        place.turn("one", number, f"{number}.png", at=showcase._time(now - 10 + number))
        if number < 3:
            place.pickup()
    real = showcase._atomic_write_bytes
    monkeypatch.setattr(showcase, "_atomic_write_bytes", lambda *args: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        place.pickup()
    assert place.items()["3.png"]["versions"][0]["reason"] == "missing"
    monkeypatch.setattr(showcase, "_atomic_write_bytes", real)
    place.pickup()
    assert {name for name, item in place.items().items() if item["versions"][0]["stored"]} == {"1.png", "2.png", "3.png"}


def test_a_stop_before_an_evicted_copy_is_deleted_brings_it_back(place, small, monkeypatch):
    ids = [place.add(f"{number}.png", small[number])["id"] for number in range(3)]
    monkeypatch.setattr(Path, "unlink", lambda *args, **kwargs: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        place.add("3.png", small[3])
    monkeypatch.undo()
    assert not place.items()["0.png"]["versions"][0]["stored"]
    showcase.save(place.org, {"action": "remove", "id": ids[1]})
    items = place.items()
    assert items["0.png"]["versions"][0]["stored"] and items["2.png"]["versions"][0]["stored"]
    assert items["3.png"]["versions"][0]["reason"] == "missing"


def test_nothing_is_given_up_when_the_disk_is_full_anyway(place, small, monkeypatch):
    for number in range(3):
        place.add(f"{number}.png", small[number])
    before = place.files()
    monkeypatch.setattr(showcase, "MAX_BYTES", usage(place) + 4000)
    write(place.app / "big.png", noise((55, 40), 9))
    monkeypatch.setattr(showcase.shutil, "disk_usage", lambda folder: type("Usage", (), {"free": 0}))
    reply = place.add("big.png")
    assert not reply["stored"] and "could not be saved" in reply["note"] and place.files() == before
    assert all(place.items()[f"{number}.png"]["versions"][0]["stored"] for number in range(3))


def test_files_changed_by_others_are_not_credited_to_a_session(place):
    place.session("review")
    for number, name in enumerate(("mine.png", "other.png", "upstream.png")):
        write(place.app / name, picture((number, 0, 0)))
    names = ["mine.png", "other.png", "upstream.png"]
    place.turn("review", 1, git_check={"changed": names, "external": {
        "authorized_writer": ["other.png"], "upstream_fast_forward": ["upstream.png"]}})
    assert place.pickup() == 1 and set(place.items()) == {"mine.png"}
    place.turn("one", 1, "other.png")
    assert place.pickup() == 1 and place.items()["other.png"]["session"] == "one"


def test_16_bit_greyscale_thumbnails_keep_their_shades(place):
    row = b"".join(struct.pack("<H", value) * 30 for value in (0, 32768, 65535))
    image = Image.frombytes("I;16", (90, 30), row * 30)
    image.save(out := io.BytesIO(), "PNG")
    assert place.add("depth.png", out.getvalue())["thumbnail"]
    thumb = Image.open(place.media / f"{place.items()['depth.png']['versions'][0]['sha']}.thumb.webp").convert("L")
    shades = [thumb.getpixel((x, 15)) for x in (15, 45, 75)]
    assert shades[0] < 10 and 118 < shades[1] < 138 and shades[2] > 245


def test_a_turn_without_media_leaves_the_index_alone(place):
    place.add("a.png", picture())
    board = project_board.Board(place.org)
    version, saved = board.reply({"kind": "index"})["version"], (place.previews / "index.json").stat().st_mtime_ns
    write(place.data / "role-runs.jsonl", b'{"id": "run-elsewhere-1"}\n')
    place.pickup()
    assert showcase._load_marks(place.org)["logs"]
    assert (place.previews / "index.json").stat().st_mtime_ns == saved
    assert board.reply({"kind": "index", "version": version}) == {"unchanged": True}


def test_log_marks_newer_than_the_index_are_not_trusted(place):
    place.add("shared.png", picture((9, 0, 0)))
    older = (place.previews / "index.json").read_bytes()
    write(place.app / "a.png", picture())
    place.turn("one", 1, "a.png")
    assert place.pickup() == 1
    (place.previews / "index.json").write_bytes(older)
    assert place.pickup() == 1 and set(place.items()) == {"shared.png", "a.png"}
    # Later writes to an older index that was put back must not hide what it lacks.
    (place.previews / "index.json").write_bytes(older)
    for number in range(6):
        place.add("shared.png", picture((number, 9, 9)))
    assert place.pickup() == 1 and set(place.items()) == {"shared.png", "a.png"}
    # Ordinary shares keep the marks.
    before = showcase._load_marks(place.org)
    place.add("shared.png", picture((99, 9, 9)))
    after = showcase._load_marks(place.org)
    assert before["logs"] == after["logs"] and after["id"] == showcase._load(place.org)["id"] != before["id"]
    # The other way round, older or broken marks only mean a second look.
    for marks in (b"{", b"[]", None):
        write(place.previews / "pickup.json", marks) if marks else (place.previews / "pickup.json").unlink()
        assert place.pickup() == 0 and len(place.items()) == 2
        assert showcase._load_marks(place.org)["logs"]


def test_a_crash_between_the_index_and_the_log_marks_skips_no_lines(place, monkeypatch):
    write(place.app / "first.png", picture())
    place.turn("one", 1, "first.png")
    assert place.pickup() == 1
    write(place.app / "unread.png", picture((8, 8, 8)))
    place.turn("one", 2, "unread.png")
    for number in range(showcase.FIRST_LINES + 50):
        place.turn("one", 3 + number, "notes.txt")
    monkeypatch.setattr(showcase, "_save_marks", lambda *args: (_ for _ in ()).throw(Killed()))
    with pytest.raises(Killed):
        place.add("shared.png", picture((1, 2, 3)))
    monkeypatch.undo()
    place.add("shared.png", picture((3, 2, 1)))  # The next write brings the marks along again.
    assert place.pickup() == 1 and set(place.items()) == {"first.png", "shared.png", "unread.png"}


def test_an_index_without_ids_still_loads(place):
    place.add("shared.png", picture())
    path = place.previews / "index.json"
    index = json.loads(path.read_bytes())
    del index["previous"]
    path.write_text(json.dumps(index), encoding="utf-8")
    assert showcase._load(place.org)["previous"] == "" and set(place.items()) == {"shared.png"}
    del index["id"]
    path.write_text(json.dumps(index), encoding="utf-8")
    place.add("shared.png", picture((1, 1, 1)))
    assert len(place.items()["shared.png"]["versions"]) == 2
    path.write_text(json.dumps({**index, "previous": 5}), encoding="utf-8")
    with pytest.raises(ValueError):
        project_board.parse_previews(path.read_bytes())


def test_sharing_without_pillow_keeps_an_existing_thumbnail(place, monkeypatch):
    place.add("a.png", picture())
    write(place.app / "b.png", picture())
    monkeypatch.setattr(showcase, "_pillow", lambda: None)
    for name in ("a.png", "b.png"):
        reply = place.add(name)
        assert reply["thumbnail"] and "note" not in reply
    assert len(place.files()) == 2 and all(item["versions"][0]["thumb"] for item in place.items().values())


# The index file


@pytest.mark.parametrize("content", [b"", b"{", b"[]", b'{"schema": 2}', b"[" * 100_000, b"\xff"])
def test_a_broken_index_stops_writing_but_not_the_board(place, content):
    place.add("a.png", picture())
    saved = place.files()
    (place.previews / "index.json").write_bytes(content)
    for action in (lambda: place.add("a.png"), lambda: showcase.Pickup(place.org).run(),
                   lambda: showcase.save(place.org, {"action": "remove", "id": "v"})):
        with pytest.raises(BoardError, match="can't be read"):
            action()
    assert place.files() == saved and (place.previews / "index.json").read_bytes() == content
    index = place.board()
    assert index["projects"][0]["unsorted"] == 1 and index["projects"][0]["unsorted_previews"] == 0


def test_a_linked_previews_folder_is_never_written(place, tmp_path):
    write(place.app / "a.png", picture())
    (tmp_path / "elsewhere").mkdir()
    link(place.previews, tmp_path / "elsewhere", folder=True)
    with pytest.raises(ValueError):
        place.add("a.png")
    assert list((tmp_path / "elsewhere").iterdir()) == [] and place.board()["projects"][0]["unsorted_previews"] == 0
    os.rmdir(place.previews) if os.name == "nt" else place.previews.unlink()
    place.previews.mkdir()
    link(place.media, tmp_path / "elsewhere", folder=True)
    with pytest.raises(ValueError):
        place.add("a.png")
    assert list((tmp_path / "elsewhere").iterdir()) == []


def test_missing_copies_come_back_when_shared_again(place):
    place.add("a.png", picture())
    for path in place.media.iterdir():
        path.unlink()
    place.add("b.png", picture((4, 4, 4)))
    assert place.items()["a.png"]["versions"][0]["reason"] == "missing"
    assert place.add("a.png")["stored"] and len(place.files()) == 4


# Processes


def environment():
    return {**{key: value for key, value in os.environ.items() if key != "RR_ORG"},
            "PYTHONPATH": os.pathsep.join(path for path in sys.path if path)}


def test_command_line(place, tmp_path):
    (place.code / "packages" / "pipeline" / "src" / "pipeline").mkdir(parents=True)
    write(place.app / "a.png", picture())

    def run(*arguments):
        done = subprocess.run([sys.executable, "-B", "-m", "pipeline.showcase", *arguments, "--org", "default",
                               "--repo", str(place.code)], capture_output=True, text=True, env=environment(), cwd=tmp_path)
        assert done.stderr == ""
        return done.returncode, json.loads(done.stdout)

    code, reply = run("add", "--session", "one", "--file", "a.png", "--caption", "The menu")
    assert code == 0 and reply["ok"] and reply["stored"] and reply["title"] == "The menu"
    code, reply = run("list", "--session", "one")
    assert code == 0 and [item["name"] for item in reply["previews"]] == ["a.png"]
    assert str(place.app) not in json.dumps(reply)
    assert run("add", "--session", "one", "--file", "../x.png") == (1, {"ok": False, "error": showcase._OUTSIDE})
    assert run("add", "--session", "none", "--file", "a.png")[0] == 1


def test_the_worker_answers_one_line_per_request(place):
    write(place.app / "a.png", picture())
    place.turn("one", 1, "a.png")
    requests = [{"kind": "pickup", "org": "default"}, {"kind": "save", "org": "default", "request": {"action": "nope"}},
                {"kind": "save", "org": "default", "request": {"action": "exclude", "folder": "x", "excluded": True}},
                {"kind": "pickup", "org": "missing"}, {"kind": "other", "org": "default"}, 5]
    source = io.BytesIO(b"".join(json.dumps(request).encode() + b"\n" for request in requests))
    project_board.serve(place.code, source, sink := io.BytesIO(), showcase._answer)
    replies = [json.loads(line) for line in sink.getvalue().splitlines()]
    assert replies[0] == {"ok": True, "data": {"more": False, "added": 1}}
    assert replies[1]["data"]["ok"] is False and replies[2]["data"] == {"ok": True, "excluded_folders": ["x"]}
    assert [reply["ok"] for reply in replies[3:]] == [False] * 3
    assert str(place.app).encode() not in sink.getvalue()


# Previews stay on this computer


@pytest.mark.parametrize("org_id", ["default", "studio"])
def test_exports_and_packs_leave_previews_out(tmp_path, org_id):
    from pipeline import organization_pack
    from test_organization_pack import org as make_org, write as write_doc

    place = Place(tmp_path, org_id)
    content = picture((123, 45, 67))
    reply = place.add("PREVIEW-NAME.png", content, caption="PREVIEW-CAPTION")
    marks = [b"PREVIEW-NAME", b"PREVIEW-CAPTION", hashlib.sha256(content).hexdigest().encode(), reply["id"].encode(), content]
    out = tmp_path / "out"
    export_ui(out, org=place.org)
    exported = [path for path in out.rglob("*") if path.is_file()]
    assert len(exported) > 5
    for path in exported:
        assert not any(mark in path.read_bytes() for mark in marks), path
    if org_id == "default":
        return
    source = make_org(place.code, "source", ["role-artist"])
    write_doc(source, "role-artist", "role", "Use meters.", output_contract="Files")
    preview = write(source.parent / "data" / "previews" / "index.json", (place.previews / "index.json").read_bytes())
    pack = organization_pack.handle_pack(place.code, "source", {"action": "export", "kind": "role", "id": "role-artist"})
    assert preview.exists() and not any(mark.decode("latin-1") in json.dumps(pack) for mark in marks[:4])


# Samples


PAGE = b"<!doctype html><link rel=stylesheet href=css/app.css><script src=js/app.js></script>"


def sample(place, files=None, folder="demo"):
    for name, content in (files or {"index.html": PAGE, "js/app.js": b"let a = 1", "css/app.css": b"p{}"}).items():
        write(place.app / folder / name, content)
    return f"{folder}/index.html"


def saved(place, name="demo/index.html"):
    """The entry and files of the newest saved version, read as the format says."""
    version = place.items()[name]["versions"][-1]
    content = (place.media / f"{version['sha']}.sample").read_bytes()
    assert hashlib.sha256(content).hexdigest() == version["sha"] and len(content) == version["size"]
    magic, header, rest = content.split(b"\n", 2)
    assert magic == b"RRSAMPLE1" and len(header) < 256 * 1024
    listing, files = json.loads(header), {}
    for file, size in listing["files"]:
        files[file], rest = rest[:size], rest[size:]
    assert rest == b""
    return listing["entry"], files


def test_a_sample_is_one_file_in_a_fixed_format(place):
    reply = place.add(sample(place), caption="Try it")
    assert reply["ok"] and reply["kind"] == "sample" and reply["stored"] and not reply["thumbnail"] and "note" not in reply
    [name] = place.files()
    # Written out, as the dashboard's server reads it.
    assert (place.media / name).read_bytes() == (
        b'RRSAMPLE1\n{"entry":"index.html","files":[["css/app.css",3],["index.html",%d],["js/app.js",9]]}\n' % len(PAGE)
        + b"p{}" + PAGE + b"let a = 1")
    [row] = place.board(unsorted=place.board()["projects"][0]["id"])["previews"]
    assert (row["kind"], row["source"], row["title"], row["name"]) == ("sample", "shared", "Try it", "demo/index.html")


def test_a_sample_does_not_depend_on_the_order_files_are_listed_in(place, monkeypatch):
    place.add(sample(place))
    real = os.listdir
    monkeypatch.setattr(showcase.os, "listdir", lambda path: sorted(real(path), reverse=True))
    os.utime(place.app / "demo" / "js" / "app.js", (1, 1))
    assert place.add("demo/index.html")["version"] == 1 and len(place.files()) == 1


def test_a_changed_sample_is_a_new_version(place):
    given = sample(place, {"index.html": PAGE, "a.js": b"1"})
    assert [place.add(given)["version"], place.add(given)["version"]] == [1, 1]
    write(place.app / "demo" / "a.js", b"2")
    assert place.add(given)["version"] == 2 and saved(place)[1]["a.js"] == b"2"
    write(place.app / "demo" / "a.js", b"1")
    assert place.add(given)["version"] == 2 and len(place.files()) == 2
    # Another page in the same folder is its own sample.
    write(place.app / "demo" / "other.HTM", PAGE)
    assert place.add("demo/other.HTM")["version"] == 1 and saved(place, "demo/other.HTM")[0] == "other.HTM"


def test_unusual_but_valid_names_and_contents_are_kept(place):
    files = {"index.html": PAGE, "a b.js": b"\n{\n", "\u00e9t\u00e9 100%#1.css": b"", "deep/er/x.bin": bytes(range(256)),
             "minified.min.js.map": b"{}"}
    place.add(sample(place, files))
    assert saved(place) == ("index.html", files)


def test_system_files_are_left_out(place):
    place.add(sample(place, {"index.html": PAGE, ".DS_Store": b"x", "img/Thumbs.db": b"x", "Desktop.ini": b"x"}))
    assert list(saved(place)[1]) == ["index.html"]


def test_a_sample_directly_in_the_project_folder_is_refused(place, monkeypatch):
    write(place.app / "index.html", PAGE)
    monkeypatch.setattr(showcase, "_sample_files", lambda folder: pytest.fail("listed"))
    for given in ("index.html", place.app / "index.html", "./index.html"):
        refused(place, given, "own folder")


def test_sample_paths_outside_the_project_are_refused(place, tmp_path):
    write(tmp_path / "private" / "index.html", PAGE)
    sample(place)
    for given in (tmp_path / "private" / "index.html", "../private/index.html", "demo/../../private/index.html",
                  "demo/../demo/index.html", "//host/share/index.html", "demo/gone.html"):
        refused(place, given)


@pytest.mark.parametrize("name", [
    ".env", ".git/config", ".hidden.js", "js/.cache/a.js", ".DS_Store/a.js", "run.exe", "a.py", "key.pem", "README", "a.zip"])
def test_dot_names_and_other_types_refuse_the_whole_sample(place, name):
    refused(place, sample(place, {"index.html": PAGE, name: b"x"}))


@pytest.mark.parametrize("name", [
    "credentials", "credentials.json", "js/aws-credentials.js", "secrets.txt", "client_secret_12.json", "clientSecret.json",
    "id_rsa", "id_rsa.txt", "id_ed25519", "service-account.json", "serviceAccountKey.json", "private-key.txt", "api_keys.json",
    "secrets/list.txt", "password.txt", "passwd.txt", "passwords.csv", "token.json", "tokens.txt", "access_token.json",
    "password.json", "auth.json", "locales/en/auth.json", "auth.txt", "auth.csv", "auth.xml", "cookies.json", "accessKeys.csv", "root_accessKeys.csv", "cookies.txt", "cookies.csv",
    "keystore.json", "wallet.json",
    "recovery-codes.txt", "env.txt", "production.env.txt", "terraform.tfstate.json", "app-firebase-adminsdk-x1.json"])
def test_names_of_secret_files_refuse_the_whole_sample(place, name):
    refused(place, sample(place, {"index.html": PAGE, name: b"x"}), "passwords or keys")


def test_ordinary_names_are_not_taken_for_secrets(place):
    files = {name: b"x" for name in ("design-tokens.css", "secretary.js", "password-meter.js", "keyboard.js", "secret-door.png",
                                     "android_rsa_free.txt", "token.js", "tokens.css", "tokens.json", "auth.js", "password.js",
                                     "cookies.js", "wallet.svg", "wallet-animation.json", "accesskey.js", "environment.txt")}
    assert place.add(sample(place, {"index.html": PAGE, **files}))["stored"]


BODY = "MIIEvSYNTHETICkeyBODYthatIsNotARealOne0123456789+/abcdefghijklm"


@pytest.mark.parametrize("content", [
    f"-----BEGIN PRIVATE KEY-----\n{BODY}\n-----END PRIVATE KEY-----", f"-----BEGIN OPENSSH PRIVATE KEY-----\r\n{BODY}\r\n",
    f"-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,00\n\n{BODY}\n",
    json.dumps({"type": "service_account", "private_key": f"-----BEGIN PRIVATE KEY-----\n{BODY}\n"}),
    f'const k = "-----BEGIN PRIVATE KEY-----\\n" +\n  "{BODY}"', f"-----BEGIN PGP PRIVATE KEY BLOCK-----\n\n{BODY}\n",
    "const key='sk-" + "a1B2c3D4" * 6 + "'", "const key='sk-ant-api03-" + "a1B2_c3-D4" * 9 + "'",
    "token: ghp_" + "a1B2" * 9, "github_pat_" + "a1B2" * 9, "id=AKIA" + "ABCD2345" * 2,
    "id=ASIA" + "ABCD2345" * 2, "key: 'AIza" + "a1B2_" * 7 + "'", "xoxb-" + "1234567890-" * 2 + "a1B2" * 6,
    "xoxp-" + "1234567890-" * 3 + "a1B2" * 8, "sk_" + "live_" + "a1B2" * 6, "rk_" + "live_" + "a1B2" * 6, "glpat-" + "a1B2_" * 4,
    "npm_" + "a1B2" * 9, "aws_secret_access_key = " + "a1B2/" * 8, '{"secretAccessKey": "' + "a1B2+" * 8 + '"}',
    "postgres://admin:" + "a1B2c3" + "@db.internal/x", "redis://:" + "a1B2c3" + "@10.0.0.1:6379",
])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le", "utf-16-be"])
def test_keys_in_a_file_refuse_the_whole_sample(place, content, encoding):
    given = sample(place, {"index.html": PAGE, "js/config.js": content.encode(encoding)})
    refused(place, given, "js/config.js.*key")


LIBRARY = (
    # Lines as minified crypto, interface and network libraries have them.
    '!function(e,t){"object"==typeof exports?module.exports=t():e.Lib=t()}(this,(function(){"use strict";'
    'var token=e.token,password="password",apiKey=void 0,secret:this.secretOrKey;'
    'getPrivateKey(){let e="-----BEGIN RSA PRIVATE KEY-----\\n";return e+=this.wordwrap(this.getPrivateBaseKeyB64())+"\\n",'
    'e+="-----END RSA PRIVATE KEY-----"}'
    'if(/-----BEGIN (?:RSA )?PRIVATE KEY-----([A-Za-z0-9+\\/=\\s]+)-----END/.exec(t))throw Error("bad key");'
    'headers.Authorization="Bearer "+accessToken;i.setRequestHeader("Authorization","Bearer undefinedtoken");'
    '.sk-cube-grid-container .sk-cubeGridScaleDelayAnimation{}#sk-container-id-1 div.sk-toggleable__content-wrapper{}'
    'xmlns="http://www.w3.org/2000/svg";/* https://example.test/license */fetch("https://example.test/errors/"+code);'
    '}));\n//# sourceMappingURL=lib.min.js.map\n')


def test_a_minified_library_is_not_taken_for_a_secret(place):
    blob = random.Random(5).randbytes(1_500_000)
    files = {"index.html": PAGE, "lib.min.js": LIBRARY.encode() * 50, "blob.js": base64.b64encode(blob),
             "blob-url.js": b"-sk-" + base64.urlsafe_b64encode(blob), "model.glb": blob}
    reply = place.add(sample(place, files))
    assert reply["stored"] and "note" not in reply and saved(place)[1] == files


@pytest.mark.parametrize("content", [
    "https://user:password@example.com", "ftp://me:s3cretish@files.example.org/a", "mongodb://user:<password>@host/db",
    "postgres://app:${DB_PASSWORD}@db/x", "postgres://app:$DB_PASSWORD@db/x", "https://user:xxxxxxxx@host", "http://a:b@c/",
    "https://cdn.jsdelivr.net:443/npm/@scope/a", 'x="https://"+user+":"+secret+"@"+host', "https://your-name:your-password@host",
    "xoxb-your-token-goes-here-please", "sk_live_yourStripeSecretKeyHere", "glpat-your-token-goes-here", "sk_test_" + "a1B2" * 6,
    "npm_config_registry_and_some_more_words_here", "ASIAPACIFIC", "aws_secret_access_key = YOUR_KEY",
    "eyJhbGciOiJub25lIn0.eyJzdWIiOiJkZW1vIn0.c2lnbmF0dXJl", "Authorization: Bearer abcdefghijklmnop", '{"password": "hunter2hunter2"}',
])
def test_placeholders_and_ordinary_values_are_not_taken_for_secrets(place, content):
    assert place.add(sample(place, {"index.html": PAGE, "js/config.js": content.encode()}))["stored"]


KEYS = ["ghp_" + "a1B2" * 9, "AKIA" + "ABCD2345" * 2]


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("name,before,after,encoding", [
    ("a.wasm", "name\0", "\0next\0", "latin-1"),  # Text in a program ends with a zero byte.
    ("a.txt", "\ufeff\u4e2d", "\u4e2d", "utf-16-le"), ("a.txt", "\ufeff\u4e2d", "\u4e2d", "utf-16-be"),
])
def test_a_key_between_zero_bytes_or_other_scripts_is_found(place, key, name, before, after, encoding):
    refused(place, sample(place, {"index.html": PAGE, name: (before + key + after).encode(encoding)}), f"{name}.*key")


def layouts(content, encoding="utf-8"):
    """The same data as tools write it: on one line, spread out and in plain or escaped characters."""
    return [json.dumps(content, **options).encode(encoding) for options in (
        {"separators": (",", ":")}, {"indent": 2}, {"indent": "\t", "ensure_ascii": False})]


HEX, LONG = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b", "a1B2c3D4" * 4
JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJkZW1vIn0.c2lnbmF0dXJl"


@pytest.mark.parametrize("content", [
    # Tokens Studio, with the IDs it keeps for its themes.
    {"global": {"colors": {"blue": {"500": {"value": "#0b5fff", "type": "color"}}, "accent": {"value": "{colors.blue.500}", "type": "color"}},
                "token": {"value": "button-primary-500", "type": "other"}, "fontFamilies": {"body": {"value": "SourceSans3Variable"}},
                "shadow": {"value": [{"x": "0", "y": "4", "blur": "12", "color": "rgba(0,0,0,0.25)", "type": "dropShadow"}]}},
     "$themes": [{"id": HEX, "name": "Light", "$figmaStyleReferences": {"colors.blue.500": f"S:{HEX},"},
                  "$figmaVariableReferences": {"colors.blue.500": HEX}}], "$metadata": {"tokenSetOrder": ["global"]}},
    # W3C format.
    {"color": {"$type": "color", "blue-500": {"$value": "#0b5fff", "$extensions": {"com.figma": {"hash": HEX}}}},
     "font": {"$type": "fontFamily", "body": {"$value": ["Helvetica Neue LT Std 55 Roman", "Arial"]}},
     "ease": {"$type": "cubicBezier", "$value": [0.4, 0, 0.2, 1]}, "shadow": {"$value": {"color": "{color.blue-500}", "blur": "12px"}}},
    # Style Dictionary, before and after its build.
    {"size": {"font": {"small": {"value": "10px", "comment": "Smallest", "attributes": {"category": "size"}}}},
     "asset": {"font": {"value": "../fonts/SourceSans3-600-Italic.woff2"}}, "key": "{size.font.small.value}"},
    {"colorPrimaryBackground500Hover": "#0b5fff", "fontFamilyBody": "SourceSans3VariableRoman", "token": "accent-color-500-token-name",
     "access-badge": "var(--color-access-500)", "breakpoints": ["320px", "NotoSansJapanese55Regular"]},
])
def test_design_tokens_are_accepted(place, content):
    for raw in layouts(content):
        assert place.add(sample(place, {"index.html": PAGE, "theme/tokens.json": raw}))["stored"]


@pytest.mark.parametrize("content", [
    {"token": HEX}, {"access_token": "ya29." + LONG, "expires_in": 3600}, {"tokens": {"refreshToken": "1//0g" + LONG}}, {"OPENAI_API_KEY": LONG},
    {"alice": {"token": LONG}, "bob": {"token": LONG}}, {"alice": HEX}, {"tokens": [LONG, LONG]}, [HEX], {"jwt": JWT}, {"alice": [JWT]},
    {"key": LONG}, {"secret": LONG}, {"refresh": "abc_" + LONG, "type": "oauth"}, {"access": LONG}, {"sessionid": LONG}, {"sid": "s%3A" + LONG},
    [{"name": "ci", "type": "deploy", "value": LONG}], {"password": "a1-B2_c3.D4~e5+F6"}, {"token": "123e4567-e89b-42d3-a456-426614174000"},
])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le"])
def test_sign_in_keys_in_tokens_json_are_refused(place, content, encoding):
    for raw in layouts(content, encoding):
        refused(place, sample(place, {"index.html": PAGE, "js/Tokens.json": raw}), "js/Tokens.json.*sign-in keys.*rename it")


def test_only_tokens_json_is_searched_for_sign_in_keys(place):
    assert place.add(sample(place, {"index.html": PAGE, "data.json": json.dumps({"token": HEX, "jwt": JWT}).encode()}))["stored"]


@pytest.mark.parametrize("part", [
    "<link rel=", "<link rel=icon ", "<script ", "<script importmap>", "<script importmap ", "<img ", "<img" + " " * 90, "@import ",
    "import" + " " * 90, "url( ", " src=", " rel=", "-----BEGIN PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----Version:Version:",
    "Version:", "://a:", "://", "glpat-", "xoxb-1-", "secret_access_key", "document ", "sk-", "ghp_", "\0", "ghp_\0", "\"eyJ",
    "\"eyJ-", "token", "password:'", "token:'a", "token:'ab_", "key" + " " * 90, "'a1", "'" + "a1" * 100, "'" + "a" * 60])
@pytest.mark.parametrize("encoding", ["latin-1", "utf-16"])
def test_searching_a_page_stays_fast_on_any_input(part, encoding):
    content = ("-----BEGIN PRIVATE KEY-----<link " + part * (500_000 // len(part))).encode(encoding)
    started = time.monotonic()
    for text in showcase._sample_texts(content):
        showcase._is_online(text), showcase._has_secret(text), showcase._STORAGE.search(text), showcase._has_login(text)
    assert time.monotonic() - started < 10  # About a second here at most.


def test_too_many_files_or_bytes_refuse_the_whole_sample(place, monkeypatch):
    given = sample(place, {"index.html": PAGE, **{f"d{n % 7}/{n}.js": b"" for n in range(500)}})
    with monkeypatch.context() as patch:
        patch.setattr(showcase.os, "open", lambda *args, **kwargs: pytest.fail("opened"))
        with pytest.raises(BoardError, match="500 files"):
            showcase._sample_files(place.app / "demo")
    refused(place, given, "500 files")
    (place.app / "demo" / "d0" / "0.js").unlink()
    assert place.add(given)["stored"]
    given = sample(place, {"index.html": PAGE, "a/1.bin": b"x" * 600, "b/2.bin": b"x" * 600}, "big")
    monkeypatch.setattr(showcase, "MAX_SAMPLE_BYTES", 1200 + len(PAGE))
    assert place.add(given)["stored"]
    monkeypatch.setattr(showcase, "MAX_SAMPLE_BYTES", 1199 + len(PAGE))
    with pytest.raises(BoardError, match="at most"):
        place.add(given)


def test_a_list_of_files_that_is_too_long_is_refused(place, monkeypatch):
    monkeypatch.setattr(showcase, "MAX_SAMPLE_HEADER", 80)
    refused(place, sample(place), "too long")


def test_links_in_a_sample_are_refused_and_never_opened(place, tmp_path, monkeypatch):
    write(tmp_path / "private" / "a.js", b"private")
    given = sample(place)
    link(place.app / "demo" / "lib", tmp_path / "private", folder=True)
    real = showcase._open_plain
    monkeypatch.setattr(showcase, "_open_plain", lambda path: real(path) if path.name == "index.html" else pytest.fail("opened"))
    refused(place, given, "lib: links")


def test_a_sample_reached_through_a_link_is_refused(place, tmp_path):
    write(tmp_path / "private" / "index.html", PAGE)
    link(place.app / "demo", tmp_path / "private", folder=True)
    refused(place, "demo/index.html", "Links")


def test_a_file_link_in_a_sample_is_refused(place, tmp_path):
    given = sample(place)
    link(place.app / "demo" / "a.js", write(tmp_path / "private" / "a.js", b"private"))
    refused(place, given, "a.js: links")


def test_a_hard_link_in_a_sample_is_refused(place, tmp_path):
    given = sample(place)
    os.link(write(tmp_path / "private" / "a.js", b"private"), place.app / "demo" / "a.js")
    refused(place, given, "a.js: .*hard link")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="This system has no named pipes in folders")
def test_a_special_file_in_a_sample_is_refused(place):
    given = sample(place)
    os.mkfifo(place.app / "demo" / "a.js")
    refused(place, given, "regular")


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow these names")
def test_a_backslash_in_a_name_is_refused(place):
    refused(place, sample(place, {"index.html": PAGE, "..\\a.js": b"x"}), "backslash")


def test_a_private_name_in_a_sample_is_refused_without_repeating_it(place):
    name = "token=" + "sk-" + "a1b2c3d4" * 4 + ".js"
    given = sample(place, {"index.html": PAGE, name: b"x"})
    with pytest.raises(BoardError, match="private") as caught:
        place.add(given)
    assert "a1b2" not in str(caught.value) and place.files() == set()


def test_records_inside_a_sample_are_refused(place):
    engine = place.app / "tool" / "packages" / "pipeline" / "src" / "pipeline"
    engine.mkdir(parents=True)
    write(place.app / "tool" / "data" / "a.json", b"{}")
    write(place.app / "tool" / "index.html", PAGE)
    refused(place, "tool/index.html", "data/a.json: .*inside")


def test_a_folder_in_a_sample_swapped_for_a_link_is_refused(place, tmp_path, monkeypatch):
    write(tmp_path / "private" / "app.js", b"private")
    write(place.app / "elsewhere" / "app.js", b"another part of the project")
    given = sample(place)
    real = showcase._open_plain
    for number, target in enumerate((tmp_path / "private", place.app / "elsewhere")):
        done = []

        def swap(path):
            if path.name == "app.js" and not done:
                done.append((place.app / "demo" / "js").rename(tmp_path / f"moved-{number}"))
                link(place.app / "demo" / "js", target, folder=True)
            return real(path)

        monkeypatch.setattr(showcase, "_open_plain", swap)
        refused(place, given, "js/app.js: .*(inside|outside)")
        assert done
        os.unlink(place.app / "demo" / "js")
        (tmp_path / f"moved-{number}").rename(place.app / "demo" / "js")


def test_a_file_renamed_to_a_harmless_name_is_still_checked(place, monkeypatch):
    """The name of what was opened decides, not the name that was listed."""
    given = sample(place, {"index.html": PAGE, "a.js": b"1"})
    real = showcase._opened_path
    monkeypatch.setattr(showcase, "_opened_path", lambda descriptor: (
        found.with_name(".env") if (found := real(descriptor)).name == "a.js" else found))
    refused(place, given, "dot")


def test_a_file_in_a_sample_that_keeps_changing_or_disappears_is_refused(place, monkeypatch):
    given = sample(place)
    path = place.app / "demo" / "js" / "app.js"
    real = showcase._opened_path

    def grow(descriptor):
        found = real(descriptor)
        if found.name == "app.js":
            with path.open("ab") as stream:
                stream.write(b"more")
        return found

    monkeypatch.setattr(showcase, "_opened_path", grow)
    refused(place, given, "js/app.js: .*kept changing")
    monkeypatch.setattr(showcase, "_opened_path", real)
    monkeypatch.setattr(showcase, "_sample_files", lambda folder: ["index.html", "gone.js"])
    refused(place, given, "gone.js: .*exist")


@pytest.mark.parametrize("name,content,online", [
    ("index.html", b'<script src="https://cdn.test/a.js"></script>', True), ("index.html", b"<img src=//cdn.test/a.png>", True),
    ("index.html", b'<link href="https://cdn.test/a.css" rel="stylesheet">', True), ("css/a.css", b"@import url(https://cdn.test/a)", True),
    ("index.html", b'<script type="importmap">{"imports":{"three":"https://cdn.test/three.js"}}</script>', True),
    ("js/a.js", b"import * as T from 'https://cdn.test/three.js'", True),
    ("index.html", b'<a href="https://site.test">Site</a><link rel="canonical" href="https://site.test">', False),
    ("index.html", b'<svg xmlns="http://www.w3.org/2000/svg"/><script src="js/a.js"></script><!-- https://site.test -->', False),
])
def test_a_sample_that_needs_the_internet_is_saved_with_a_note(place, name, content, online):
    reply = place.add(sample(place, {"index.html": PAGE, name: content}))
    assert reply["stored"] and ("no internet access" in reply.get("note", "")) == online


@pytest.mark.parametrize("name,content,storing", [
    ("index.html", b"<script>localStorage.getItem('best')</script>", True), ("js/a.js", b"window.sessionStorage", True),
    ("js/a.mjs", b"indexedDB.open('x')", True), ("js/a.js", b"document.cookie='a=1'", True),
    ("js/a.js", b"x" * (showcase._ONLINE_CHARS + 1) + b";localStorage.a=1", True),
    ("js/a.js", b"let cookie = 1, storage = {}, myLocalStorage = document.title", False),
    ("css/app.css", b"/* localStorage */", False), ("notes.md", b"localStorage", False),
])
def test_a_sample_that_uses_browser_storage_is_saved_with_a_note(place, name, content, storing):
    reply = place.add(sample(place, {"index.html": PAGE, name: content}))
    assert reply["stored"] and ("can't save anything in the browser" in reply.get("note", "")) == storing


def test_a_sample_can_have_both_notes(place):
    reply = place.add(sample(place, {"index.html": b"<script src=https://cdn.test/a.js></script><script>localStorage</script>"}))
    assert "no internet access" in reply["note"] and "save anything in the browser" in reply["note"]


def test_an_index_from_a_newer_version_asks_for_an_update_and_loses_nothing(place):
    """Older versions met samples like this. The advice must never cost the owner the saved copies."""
    place.add("a.png", picture())
    path = place.previews / "index.json"
    index = json.loads(path.read_bytes())
    index["items"][0].update(kind="future", source="shared")
    index["items"][0]["versions"][0]["ext"] = "future"
    path.write_text(json.dumps(index), encoding="utf-8")
    before, saved = path.read_bytes(), place.files()
    with pytest.raises(BoardError) as caught:
        place.add("a.png")
    message = str(caught.value)
    assert 0 < message.index("update RealityRode") < message.index("backup") < message.index("Keep the previews folder")
    assert not any(word in message.lower() for word in ("remove", "delete"))
    assert path.read_bytes() == before and place.files() == saved


def test_html_in_recorded_changes_is_never_picked_up(place, monkeypatch):
    sample(place)
    write(place.app / "a.svg", b"<svg/>")
    write(place.app / "shot.png", picture())
    monkeypatch.setattr(showcase, "_accept_sample", lambda *args: pytest.fail("accepted"))
    place.turn("one", 1, "demo/index.html", "demo/js/app.js", "a.svg", "shot.png")
    assert place.pickup() == 1 and set(place.items()) == {"shot.png"}
    # Not even if a file with such a name gets as far as being accepted.
    with pytest.raises(BoardError, match="Only"):
        showcase._accept(place.org, place.app, "demo/index.html")
    monkeypatch.undo()
    # A turn that lists a shared sample again changes nothing.
    place.add("demo/index.html")
    before = place.items()
    write(place.app / "demo" / "index.html", PAGE + b"changed")
    place.turn("one", 2, "demo/index.html")
    assert place.pickup() == 0 and place.items() == before


def test_sessions_that_cannot_share_files_cannot_share_samples(place):
    place.session("trial", experiment_id="exp-1")
    with pytest.raises(BoardError, match="experiments"):
        place.add(sample(place), session="trial")


def test_samples_are_pinned_and_removed_like_other_files(place):
    reply = place.add(sample(place))
    showcase.save(place.org, {"action": "pin", "id": reply["id"], "pinned": True})
    assert place.items()["demo/index.html"]["pinned"]
    showcase.save(place.org, {"action": "remove", "id": reply["id"]})
    assert place.files() == set() and place.items() == {}
    assert place.add("demo/index.html")["stored"]


def test_samples_share_the_space_limit(place, small):
    size = len(small[0])
    pages = [sample(place, {"index.html": PAGE, "a.bin": bytes([n]) * (size - 300)}, f"s{n}") for n in range(4)]
    pinned = place.add(pages[0])
    showcase.save(place.org, {"action": "pin", "id": pinned["id"], "pinned": True})
    write(place.app / "auto.png", small[1])
    place.turn("one", 1, "auto.png")
    assert place.pickup() == 1
    for page in pages[1:]:
        assert place.add(page)["stored"]
    stored = {name: item["versions"][-1]["stored"] for name, item in place.items().items()}
    # The picked up image goes first, then the oldest sample that is not pinned.
    assert stored == {pages[0]: True, "auto.png": False, pages[1]: False, pages[2]: True, pages[3]: True}


def test_a_missing_sample_comes_back_when_shared_again(place):
    place.add(sample(place))
    [name] = place.files()
    (place.media / name).unlink()
    assert place.add("demo/index.html")["stored"] and place.files() == {name}
