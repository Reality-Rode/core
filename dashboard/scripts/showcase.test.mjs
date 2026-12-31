import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activeRun, cardLabel, chosenVersion, excludedWords, excludingFolder, fileName, folderName, mediaCount, noPreviews, notStoredWords, previewTitle,
  previewUrl, previousVersion, readPreviews, SAMPLE_RULE, sampleNote, sizeWords, splitPreviews, stopsSample, versionWords,
} from "../src/lib/showcase.ts";

const NOW = Date.parse("2026-12-30T12:00:00Z");
const ago = minutes => new Date(NOW - minutes * 60_000).toISOString();
const version = (number, extra = {}) => ({
  sha: String(number).repeat(64), at: ago(100 - number), number, size: 10, width: 4, height: 3, thumb: true, stored: true, reason: null, ...extra,
});
const preview = (id, extra = {}) => ({
  id, source: "auto", name: `art/${id}.png`, title: null, kind: "image", pinned: false, at: ago(5), versions: [version(1)], ...extra,
});

test("shared items and latest files are listed apart, pinned first and then newest", () => {
  const { shared, latest } = splitPreviews([
    preview("old", { at: ago(50) }), preview("new", { at: ago(1) }), preview("kept", { at: ago(90), pinned: true }),
    preview("s-old", { source: "shared", at: ago(60) }), preview("s-new", { source: "shared", at: ago(2) }),
    preview("s-kept", { source: "shared", at: ago(99), pinned: true }),
  ]);
  assert.deepEqual(shared.map(item => item.id), ["s-kept", "s-new", "s-old"]);
  assert.deepEqual(latest.map(item => item.id), ["kept", "new", "old"]);
});

test("a feature's own version is shown first while versions keep their numbers", () => {
  // This feature made version 2. A later feature made version 3.
  const versions = [version(2), version(3), version(1)];
  assert.equal(chosenVersion(versions, "gone"), versions[0]);
  assert.equal(chosenVersion(versions, version(3).sha), versions[1]);
  assert.equal(versionWords(versions, version(2).sha), "Version 2 of 3");
  assert.equal(versionWords([version(1)], version(1).sha), null, "a single version needs no number");
  assert.equal(previousVersion(versions, version(3).sha).number, 2);
  assert.equal(previousVersion(versions, version(1).sha), null);
  // Versions saved in the same second still follow their numbers.
  const together = [version(2, { at: ago(1) }), version(1, { at: ago(1) })];
  assert.equal(previousVersion(together, version(2).sha).number, 1);
});

test("a version without a copy says why", () => {
  const words = reason => notStoredWords(version(1, { stored: false, reason }));
  assert.equal(notStoredWords(version(1)), null);
  assert.equal(words("too_large"), "Too large to keep a copy");
  assert.equal(words("no_space"), "No space left; unpin or remove something");
  assert.equal(words("missing"), "The saved copy is missing");
  assert.equal(words("something_new"), "No copy was saved");
});

test("titles, folders, addresses and sizes read plainly", () => {
  assert.equal(previewTitle({ title: "New logo", name: "art/logo.png" }), "New logo");
  assert.equal(previewTitle({ title: " ", name: "art/ui/logo.png" }), "logo.png");
  assert.deepEqual(["a/b/c.png", "c.png"].map(folderName), ["a/b", ""]);
  assert.equal(fileName("c.png"), "c.png");
  const sha = "a".repeat(64);
  assert.equal(previewUrl("studio", sha), `/api/orgs/studio/previews/${sha}`);
  assert.equal(previewUrl("studio", sha, true), `/api/orgs/studio/previews/${sha}/thumb`);
  assert.deepEqual([12, 1500, 999_900, 12_340_000].map(sizeWords), ["12 bytes", "2 KB", "1 MB", "12.3 MB"]);
  assert.deepEqual([1, 4].map(mediaCount), ["1 image, video or sample", "4 images, videos and samples"]);
  assert.equal(cardLabel(preview("logo", { pinned: true, versions: [version(1, { at: ago(5), stored: false, reason: "missing" })] }), NOW),
    "Open image: logo.png, pinned, 5 min ago, The saved copy is missing");
});

test("a sample says that it waits for Run, and where it can't run", () => {
  const sample = preview("demo", { source: "shared", name: "demo/index.html", kind: "sample", title: "Menu" });
  assert.equal(cardLabel(sample, NOW), "Open sample: Menu, runs when you choose Run, 1 hour ago");
  assert.doesNotMatch(cardLabel(preview("logo"), NOW), /Run/);
  assert.equal(SAMPLE_RULE, "A sample can't see the dashboard or your records, and can't load files from the internet. Run only samples you trust.");
  assert.equal(sampleNote(version(1), true), null);
  assert.equal(sampleNote(version(1), false), "Open the dashboard on your computer to run this.");
  for (const available of [true, false]) {
    assert.equal(sampleNote(version(1, { stored: false, reason: "missing" }), available), "The saved copy is missing");
  }
});

test("a run ends with its version, and with a run or a removal in another tab", () => {
  const run = { run: "r-1", url: "http://localhost:1/t/", sha: version(1).sha };
  assert.equal(activeRun(run, version(1)), run);
  // A board refresh brings new objects for the same version and must not touch the frame.
  assert.equal(activeRun(run, version(1, { number: 2 })), run);
  assert.equal(activeRun(run, version(2)), null);
  assert.equal(activeRun(run, version(1, { stored: false })), null);
  assert.equal(activeRun(null, version(1)), null);
  assert.equal(stopsSample({ type: "run" }, "v-1"), true);
  assert.equal(stopsSample({ type: "removed", id: "v-1" }, "v-1"), true);
  assert.equal(stopsSample({ type: "removed", id: "v-2" }, "v-1"), false);
});

test("excluding a folder covers the folders inside it and nothing beside it", () => {
  assert.equal(excludingFolder("art/raw/a", ["art/raw"]), "art/raw");
  assert.equal(excludingFolder("Art/raw", ["art/Raw"]), "art/Raw");
  assert.equal(excludingFolder("art/rawer", ["art/raw"]), null);
  assert.equal(excludingFolder("", ["art"]), null);
  for (const excluded of [true, false]) assert.match(excludedWords(excluded), /(any|every) project of this organization/);
});

test("replies without previews or with damaged entries stay readable", () => {
  assert.deepEqual(readPreviews({ items: [] }), noPreviews);
  const good = preview("a");
  assert.deepEqual(readPreviews({ previews: [good, null, { id: "b" }, preview("c", { versions: [] })], previews_total: 70, excluded_folders: ["raw"] }),
    { list: [good], total: 70, excluded: ["raw"] });
});
