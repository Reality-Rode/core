import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter, once } from "node:events";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { fileURLToPath } from "node:url";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough } from "node:stream";
import test from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import {
  compareGuide, createGuideEditsMemory, emptyGuide, emptyStep, guideImageUrl, guideLinkKey, guideRequest, guideSourceUrl,
  MAX_GUIDE_IMAGE_BYTES, MAX_GUIDE_IMPORT_BYTES, MAX_GUIDE_SOURCES, moveGuideStep, readGuideImport, readGuideSources, validateGuideSources,
} from "../src/lib/guides.ts";
import { workflowPause } from "../src/lib/workflowPause.ts";

const route = "/api/orgs/default/author/guides";
const draft = emptyGuide("supplier", "inventory", "validate");
const guideStillPng = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQbF0GAAIXAU1CfCMfAAAAAElFTkSuQmCC";

function localStudio(host = "127.0.0.1") {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host } });
  const token = plugin.transformIndexHtml("")?.tags?.find(tag => tag.attrs.name === "rr-author-token")?.attrs.content;
  let handler;
  plugin.configureServer({ middlewares: { use(value) { handler = value; } } });
  return async (url, options = {}) => {
    const req = Object.assign(new PassThrough(), {
      method: options.method ?? "POST",
      url,
      socket: { remoteAddress: options.remoteAddress ?? "127.0.0.1" },
      headers: {
        host: "127.0.0.1:5173",
        "content-type": "application/json",
        ...(options.authenticated !== false && { authorization: "Bearer " + token }),
        ...options.headers,
      },
    });
    const response = { headers: {}, setHeader(name, value) { this.headers[name] = value; },
      end(data) { this.payload = JSON.parse(data); } };
    const handling = handler(req, response, () => assert.fail("Guide endpoint bypassed Studio"));
    req.end(JSON.stringify(options.body ?? { action: "list", team_id: "inventory" }));
    await handling;
    return response;
  };
}

test("unsaved edits and a pending Markdown paste recover only in their organization and team", () => {
  const memory = createGuideEditsMemory();
  const record = { guide_id: draft.guide_id, version: 1, published_revision: null, draft, revisions: [] };
  const paste = "# Pending import";
  const split = [{ section_id: "pending", title: "Pending import", body: "" }];
  const pasteOnly = { editor: { document: draft, record }, paste, split };
  memory.store("first-org", "inventory", pasteOnly);
  assert.equal(memory.load("first-org", "other-team"), undefined);
  assert.equal(memory.load("other-org", "inventory"), undefined);
  assert.deepEqual(memory.load("first-org", "inventory"), pasteOnly);

  const changed = { editor: { document: { ...draft, title: "Unsaved title" }, record }, paste: "" };
  memory.store("first-org", "inventory", changed);
  assert.deepEqual(memory.load("first-org", "inventory"), changed);
  memory.store("first-org", "inventory", { editor: { document: draft, record }, paste: "" });
  assert.equal(memory.load("first-org", "inventory"), undefined);
});

const exampleGuide = () => ({
  format: "realityrode-guide-v1",
  document: {
    title: "Inspect a Blender animation", description: "Use during an animation review.", owner: "Animation",
    tags: ["blender"], sections: [{ section_id: "video", title: "Motion sample",
      body: "Media kind: video\nSource: https://example.invalid/motion.mp4\nWatch for foot sliding. 😀" }],
    steps: [{ step_id: "watch", title: "Check motion", action: "Compare the planted foot across frames.",
      success_check: "Ground contact stays fixed.", failure_guidance: "Mark the shot for rework.", section_ids: ["video"] }],
  },
});
const fileForGuide = data => new Blob([JSON.stringify(data)], { type: "application/json" });

test("portable Guides open only as a new local draft and keep media references inert", async t => {
  t.mock.method(globalThis, "fetch", () => assert.fail("Import fetched a media reference"));
  const portable = exampleGuide();
  const imported = await readGuideImport(fileForGuide(portable), "new-guide", "local-team");
  assert.deepEqual(imported, { ...portable.document, guide_id: "new-guide", team_id: "local-team", links: [] });
});

test("portable Guide import rejects outside scope, malformed fields and broken references", async () => {
  const read = portable => readGuideImport(fileForGuide(portable), "new-guide", "local-team");
  for (const [key, value] of Object.entries({
    guide_id: "old-guide", team_id: "foreign", links: [{ role_id: "reviewer" }], published_revision: 2,
  })) {
    const portable = exampleGuide();
    portable.document[key] = value;
    await assert.rejects(read(portable), /unexpected or missing fields/);
  }
  const portable = exampleGuide();
  const step = portable.document.steps[0];
  step.section_ids = ["missing"];
  await assert.rejects(read(portable), /missing section/);
  step.section_ids = ["video"];
  portable.document.steps.push(step);
  await assert.rejects(read(portable), /Step IDs must be unique/);
  portable.document.steps.pop();
  step.step_id = "watch\n";
  await assert.rejects(read(portable), /invalid ID/);
  step.step_id = "watch";
  step.success_check = "界".repeat(3_000);
  await assert.rejects(read(portable), /exceeds 8 KiB/);
  await assert.rejects(readGuideImport(new Blob([new Uint8Array([0xff])]), "guide", "team"), /UTF-8/);
  await assert.rejects(readGuideImport(new Blob([new Uint8Array(MAX_GUIDE_IMPORT_BYTES + 1)]), "guide", "team"), /8 MiB/);
});

test("raw Guide sources preserve UTF-8 text, captions and inert media references", async t => {
  t.mock.method(globalThis, "fetch", () => assert.fail("Local Guide import fetched media"));
  const caption = "WEBVTT\n\n00:01.000 --> 00:03.000\nCheck the foot placement.";
  const html = '<video src="https://example.invalid/preview.mp4"></video>';
  const sources = await readGuideSources("# Motion review\nRésumé 👣", [
    new File(["Compare references."], "motion.TXT"),
    new File([html], "lesson.htm"),
    new File([caption], "motion.vtt"),
    new File(["# Add context"], "details.md"),
    new File(["1\n00:00:01,000 --> 00:00:03,000\nCheck the foot placement."], "motion.srt"),
  ]);
  assert.deepEqual(sources.map(source => source.kind), ["markdown", "text", "html", "captions", "markdown", "captions"]);
  assert.equal(sources[0].text, "# Motion review\nRésumé 👣");
  assert.equal(sources[2].text, html);
  assert.equal(sources[3].text, caption);
});

test("raw Guide import enforces source count, UTF-8 byte size, formats and cancellation", async () => {
  const note = new File(["Review the checklist."], "note.md");
  const full = Array(MAX_GUIDE_SOURCES).fill(note);
  assert.equal(validateGuideSources("", full), undefined);
  assert.match(validateGuideSources("One more source", full), /32 sources/);
  assert.equal(validateGuideSources("Pasted notes", [note], 30), undefined);
  assert.match(validateGuideSources("Pasted notes", [note], 31), /32 sources/);
  assert.match(validateGuideSources("界".repeat(Math.ceil(MAX_GUIDE_IMPORT_BYTES / 3)), []), /8 MiB/);
  await assert.rejects(readGuideSources("", [new File(["media"], "video.mp4")]), /Unsupported file type/);
  await assert.rejects(readGuideSources("", [new File([new Uint8Array([0xff])], "broken.txt")]), /UTF-8/);
  await assert.rejects(readGuideSources("    ", []), /Paste instructional material/);
  await assert.rejects(readGuideSources("", [note], AbortSignal.abort()), { name: "AbortError" });
});

test("Guide still preparation fits the PNG dimension and size bounds without fetching", async t => {
  const png = guideStillPng;
  const originalDocument = globalThis.document;
  const originalBitmap = globalThis.createImageBitmap;
  t.after(() => {
    if (originalDocument === undefined) delete globalThis.document;
    else globalThis.document = originalDocument;
    if (originalBitmap === undefined) delete globalThis.createImageBitmap;
    else globalThis.createImageBitmap = originalBitmap;
  });
  t.mock.method(globalThis, "fetch", () => assert.fail("Still preparation fetched a URL"));
  let closed = false;
  globalThis.createImageBitmap = async () => ({ width: 2400, height: 1200, close() { closed = true; } });
  const dimensions = [];
  globalThis.document = { createElement: () => ({
    getContext: () => ({ drawImage(_bitmap, _x, _y, width, height) { dimensions.push([width, height]); } }),
    toBlob(callback, type) {
      assert.equal(type, "image/png");
      callback(new Blob([dimensions.length === 1 ? new Uint8Array(MAX_GUIDE_IMAGE_BYTES + 1) : Buffer.from(png, "base64")]));
    },
  }) };
  const file = new File([Buffer.from(png, "base64")], "Frame 12.png");
  assert.deepEqual(await readGuideSources("", [file], undefined, 1), [{ kind: "image", name: "Frame 12.png", text: png }]);
  assert.deepEqual(dimensions, [[1200, 600], [900, 450]]);
  assert.equal(closed, true);
  assert.equal(guideImageUrl(png), `data:image/png;base64,${png}`);
  assert.equal(guideImageUrl("https://example.invalid/frame.png"), undefined);
  await assert.rejects(readGuideSources("", [new File(["<svg/>"], "fake.png")]), /Could not prepare/);
  const reference = { section_id: "still", title: "Frame 12", body: "", image_png: png };
  const changes = compareGuide({ ...draft, sections: [{ ...reference, image_png: "former image bytes" }] }, { ...draft, sections: [reference] });
  assert.deepEqual(changes.map(({ before, after }) => [before, after]), [["Previous image", "Updated image"]]);
});

test("Guide lesson URL input accepts HTTPS and removes the fragment", () => {
  assert.equal(guideSourceUrl(" https://EXAMPLE.invalid/lesson?q=1#part-2 "), "https://example.invalid/lesson?q=1");
  for (const url of ["example.invalid/lesson", "http://example.invalid", "https://user:password@example.invalid", "https://example.invalid:8443"]) {
    assert.throws(() => guideSourceUrl(url), /public HTTPS lesson URL/);
  }
});

test("Guide request exhaustion tells operators how to resume", () => {
  assert.equal(workflowPause("REFUSE_GUIDE_LIMIT"),
    "Assignment Guide request limit reached · Resume from the Guide checkpoint if attempts remain.");
});

test("Guide editing retains step positions and section identity through a rename", () => {
  const previous = {
    ...draft,
    steps: [{ ...draft.steps[0], title: "Validate IDs", section_ids: ["example"] }, emptyStep("reconcile")],
    sections: [{ section_id: "example", title: "Duplicate IDs", body: "Worked example" }],
  };
  const updated = {
    ...previous,
    steps: moveGuideStep(previous.steps, 0, 1),
    sections: [{ ...previous.sections[0], title: "Reconcile duplicate IDs" }],
  };
  assert.equal(updated.steps[1].step_id, "validate");
  assert.deepEqual(updated.steps[1].section_ids, ["example"]);
  assert.equal(moveGuideStep(updated.steps, 0, -1), updated.steps);
  assert.deepEqual(compareGuide(previous, updated).map(change => change.key),
    ["order", "validate-references", "section-example-title"]);
});

test("legacy link keys and comparisons retain both workflow revision and position", () => {
  const link = { workflow_id: "supplier-import", role_id: "importer", workflow_revision: "a".repeat(64), position: 0 };
  const revised = { ...link, workflow_revision: "b".repeat(64) };
  assert.notEqual(guideLinkKey(link), guideLinkKey(revised));
  assert.notEqual(guideLinkKey(link), guideLinkKey({ ...link, position: 1 }));
  assert.deepEqual(compareGuide({ ...draft, links: [link] }, { ...draft, links: [revised] }).map(change => change.key), ["links"]);
});

test("Guide requests include organization, selected team, and optimistic version", async t => {
  const signal = new AbortController().signal;
  const previous = globalThis.document;
  t.after(() => {
    if (previous === undefined) delete globalThis.document;
    else globalThis.document = previous;
  });
  globalThis.document = { querySelector: () => ({ getAttribute: () => "test-studio-capability" }) };
  t.mock.method(globalThis, "fetch", async (url, init) => {
    assert.equal(url, "/api/orgs/studio-org/author/guides");
    assert.equal(init.headers.Authorization, "Bearer test-studio-capability");
    assert.equal(init.signal, signal);
    assert.deepEqual(JSON.parse(init.body), { action: "publish", team_id: "inventory", guide_id: "supplier", expected_version: 4 });
    return Response.json({ ok: false, error: "Guide changed. Reload Studio." }, { status: 400 });
  });
  await assert.rejects(guideRequest("studio-org", "inventory", "publish", { guide_id: "supplier", expected_version: 4 }, signal), /Reload/);
});

test("Studio sends public lessons and local captions in one Guide import request", async t => {
  const previous = globalThis.document;
  t.after(() => {
    if (previous === undefined) delete globalThis.document;
    else globalThis.document = previous;
  });
  globalThis.document = { querySelector: () => ({ getAttribute: () => "test-studio-capability" }) };
  const urls = ["https://example.invalid/lesson", "https://example.invalid/chapter"];
  const sources = await readGuideSources("", [new File(["WEBVTT"], "lesson.vtt")], undefined, urls.length);
  t.mock.method(globalThis, "fetch", async (url, init) => {
    assert.equal(url, "/api/orgs/studio-org/author/guides");
    assert.deepEqual(JSON.parse(init.body), { action: "import", team_id: "inventory", guide_id: "supplier", sources, urls });
    return Response.json({ ok: true, document: draft });
  });
  const result = await guideRequest("studio-org", "inventory", "import", { guide_id: "supplier", sources, urls });
  assert.deepEqual(result.document, draft);
});

test("the Studio authoring boundary protects Guides source", async () => {
  const invoke = localStudio();
  assert.equal((await invoke(route, { authenticated: false })).statusCode, 401);
  assert.equal((await invoke(route, { remoteAddress: "192.0.2.1" })).statusCode, 403);
  assert.equal((await invoke(route, { headers: { origin: "https://external.invalid" } })).statusCode, 403);
  assert.equal((await invoke(route, { headers: { "content-type": "text/plain" } })).statusCode, 415);
  assert.equal((await invoke(route, { method: "GET" })).statusCode, 404);
  assert.equal((await invoke(route, { headers: { "x-studio-job": "test-job" } })).statusCode, 404);
  assert.equal((await invoke("/api/author/guides")).statusCode, 404);
  assert.equal((await localStudio("0.0.0.0")(route)).statusCode, 403);
});

test("the Studio bridge accepts a large Markdown manual and keeps source out of the command line", async t => {
  const marker = "last-reference-entry";
  const markdown = "# Supplier fields\n\n" + "例".repeat(350_000) + "\n" + marker;
  const body = { action: "split", team_id: "inventory", markdown, existing_sections: [] };
  t.mock.method(childProcess, "spawn", (_python, args, options) => {
    assert.deepEqual(args.slice(0, 4), ["-B", "-m", "pipeline.authoring", "--repo"]);
    assert.deepEqual(args.slice(-3), ["--org", "default", "guides"]);
    assert.equal(args.some(arg => arg.includes(marker)), false);
    assert.equal(options.shell, false);
    const child = new EventEmitter();
    child.stdin = new PassThrough();
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    const chunks = [];
    child.stdin.on("data", chunk => chunks.push(chunk));
    child.stdin.once("end", () => {
      assert.deepEqual(JSON.parse(Buffer.concat(chunks).toString("utf-8")), body);
      child.stdout.end(JSON.stringify({ ok: true, sections: [{ section_id: "suppliers" }] }));
      child.emit("close", 0);
    });
    return child;
  });
  syncBuiltinESMExports();
  t.after(() => {
    t.mock.restoreAll();
    syncBuiltinESMExports();
  });
  const response = await localStudio()(route, { body });
  assert.equal(response.statusCode, 200);
  assert.equal(response.headers["Cache-Control"], "no-store");
  assert.deepEqual(response.payload.sections, [{ section_id: "suppliers" }]);
});


// The dashboard unit suite can run without Python. Set RR_GUIDES_TEST_PYTHON
// to the repository interpreter to exercise the real local HTTP bridge.
if (process.env.RR_GUIDES_TEST_PYTHON) {
  test("Studio publishes a large manual and a Guide generated from raw multimodal material", async t => {
    const root = mkdtempSync(join(tmpdir(), "rr-guides-http-"));
    const originalPython = process.env.RR_PYTHON;
    const originalPythonpath = process.env.PYTHONPATH;
    const packages = fileURLToPath(new URL("../../packages/", import.meta.url));
    process.env.RR_PYTHON = process.env.RR_GUIDES_TEST_PYTHON;
    process.env.PYTHONPATH = ["pipeline", "knowledge", "harness", "metrics", "closedloop", "runtime"]
      .map(name => join(packages, name, "src")).join(delimiter);
    t.after(() => {
      if (originalPython === undefined) delete process.env.RR_PYTHON;
      else process.env.RR_PYTHON = originalPython;
      if (originalPythonpath === undefined) delete process.env.PYTHONPATH;
      else process.env.PYTHONPATH = originalPythonpath;
      rmSync(root, { recursive: true, force: true });
    });
    mkdirSync(join(root, "data"));
    writeFileSync(join(root, "data", "teams.yaml"), JSON.stringify({
      teams: [{ id: "inventory", name: "Inventory", role_ids: [], workflow_ids: [] }],
    }));

    const plugin = authoringPlugin(root);
    plugin.configResolved({ server: { host: "127.0.0.1" } });
    const token = plugin.transformIndexHtml("").tags.find(tag => tag.attrs.name === "rr-author-token").attrs.content;
    let handler;
    const server = createServer((req, res) => {
      void handler(req, res, () => { res.writeHead(404).end(); }).catch(() => { res.writeHead(500).end(); });
    });
    plugin.configureServer({ httpServer: server, middlewares: { use(value) { handler = value; } } });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");

    try {
      const url = `http://127.0.0.1:${server.address().port}${route}`;
      const rejected = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, "x-studio-job": "test-job" },
        body: JSON.stringify({ action: "list", team_id: "inventory" }),
      });
      assert.equal(rejected.status, 404);
      assert.deepEqual(await rejected.json(), { ok: false, error: "Not found" });

      async function request(action, payload) {
        const response = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ action, team_id: "inventory", ...payload }),
        });
        const result = await response.json();
        assert.equal(response.status, 200, result.error);
        assert.equal(response.headers.get("cache-control"), "no-store");
        return result;
      }

      const body = "部品 café\n".repeat(120_000) + "<img src='https://example.invalid/supplier'>";
      assert.ok(Buffer.byteLength(body) > 1024 * 1024);
      const { sections } = await request("split", { markdown: "# Supplier field examples\n" + body, existing_sections: [] });
      assert.equal(sections.length, 1);
      assert.equal(sections[0].body, body);

      const document = {
        ...draft,
        title: "Import a supplier catalog", description: "Review supplier records", owner: "Inventory", sections,
        steps: [{ ...draft.steps[0], title: "Validate IDs", action: "Check each ID", success_check: "All IDs match",
          failure_guidance: "Review the examples", section_ids: [sections[0].section_id] }],
      };
      const { guide: saved } = await request("save", { document, expected_version: 0 });
      const { preview } = await request("preview", { document: saved.draft, step_id: "validate" });
      assert.deepEqual(preview.errors, []);
      assert.equal(preview.step.step.success_check, "All IDs match");
      assert.equal("document" in preview, false);
      const { guide: published } = await request("publish", { guide_id: document.guide_id, expected_version: saved.version });
      assert.equal(published.published_revision, 1);
      assert.equal(published.revisions[0].document.sections[0].body, body);

      const raw = "# Cycle count\n\n1. Scan the shelf label.\nSuccess: The displayed bin matches the label.";
      const captions = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nCount the parts in the bin.";
      const lesson = '<main><h1>Inspect the bin</h1><img src="https://example.invalid/bin.png" alt="Shelf label example"></main>';
      const sources = await readGuideSources(raw, [new File([captions], "bin.vtt"), new File([lesson], "inspection.html")]);
      sources.push({ kind: "image", name: "shelf-label.png", text: guideStillPng });
      const guideId = "generated-cycle-count";
      const { document: generated } = await request("import", { guide_id: guideId, sources, urls: [] });
      assert.equal(generated.guide_id, guideId);
      assert.equal(generated.team_id, "inventory");
      assert.equal(generated.title, "Cycle count");
      assert.deepEqual(generated.links, []);
      assert.match(generated.steps[0].action, /Scan the shelf label/);
      assert.match(generated.steps[0].success_check, /displayed bin matches/);
      assert.ok(generated.sections.some(section => section.body.includes("00:00:01.000")));
      assert.ok(generated.sections.some(section => section.body.includes("https://example.invalid/bin.png")));
      const still = generated.sections.find(section => section.title === "shelf label");
      assert.ok(guideImageUrl(still?.image_png));
      assert.ok(generated.steps.some(step => step.section_ids.includes(still.section_id)));
      const { guides: beforeSave } = await request("list", {});
      assert.equal(beforeSave.some(guide => guide.guide_id === guideId), false);

      const edited = { ...generated, title: "Count stock in a bin" };
      const { guide: generatedDraft } = await request("save", { document: edited, expected_version: 0 });
      assert.equal(generatedDraft.published_revision, null);
      const { preview: generatedPreview } = await request("preview", {
        document: generatedDraft.draft, step_id: generated.steps[0].step_id,
      });
      assert.deepEqual(generatedPreview.errors, []);
      assert.deepEqual(generatedPreview.step.step.section_ids, generated.steps[0].section_ids);
      const { guide: publishedImport } = await request("publish", {
        guide_id: guideId, expected_version: generatedDraft.version,
      });
      assert.equal(publishedImport.published_revision, 1);
      assert.deepEqual(publishedImport.revisions[0].document, edited);
    } finally {
      await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
    }
  });
}
