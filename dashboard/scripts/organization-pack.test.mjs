import { deepEqual, equal, rejects } from "node:assert/strict";
import { test } from "node:test";
import { MAX_ORGANIZATION_PACK_BYTES, MAX_PACK_BYTES, packFileName, readPackFile, requestPack, serializePackFile } from "../src/lib/organizationPack.ts";

const item = { kind: "role", id: "role-artist", markdown: "# Artist\n\nReview reference artwork.", sha256: "a".repeat(64) };
const pack = { schema_version: 1, pack_id: item.id, revision: 1, roots: [{ kind: item.kind, id: item.id }],
  items: [item], external_requirements: [] };
const content = JSON.stringify(pack);

function mockAuthoring(t, respond, token = "test-authoring-capability") {
  t.mock.method(globalThis, "fetch", respond);
  globalThis.document = {
    querySelector(selector) {
      equal(selector, 'meta[name="rr-author-token"]');
      return { getAttribute: name => name === "content" ? token : null };
    },
  };
  t.after(() => { delete globalThis.document; });
}

test("export keeps the full envelope intact for download", async t => {
  mockAuthoring(t, async (url, init) => {
    equal(url, "/api/orgs/artist-team/author/pack");
    equal(init.method, "POST");
    equal(init.headers.Authorization, "Bearer test-authoring-capability");
    deepEqual(JSON.parse(init.body), { action: "export", kind: item.kind, id: item.id });
    return Response.json({ ok: true, pack, warnings: ["Review the destination."] });
  });
  deepEqual(await requestPack("artist-team", { action: "export", kind: item.kind, id: item.id }),
    { pack, warnings: ["Review the destination."] });
  equal(packFileName(item.id), "role-artist.rrpack.json");
});

test("downloads use pretty JSON and keep an importable compact fallback near the byte limit", async () => {
  equal(serializePackFile(pack), JSON.stringify(pack, null, 2));
  const envelopeBytes = Buffer.byteLength(content) - Buffer.byteLength(JSON.stringify(item.markdown).slice(1, -1));
  const limit = { ...pack, items: [{ ...item, markdown: "x".repeat(MAX_PACK_BYTES - envelopeBytes) }] };
  equal(Buffer.byteLength(serializePackFile(limit)), MAX_PACK_BYTES);
  deepEqual(JSON.parse(await readPackFile(new Blob([serializePackFile(limit)]))), limit);
});

test("preview and apply send the same raw file to the selected organization", async t => {
  const renamed = { ...item, target_id: "role-artist-2", action: "rename" };
  const items = [renamed];
  const controller = new AbortController();
  let count = 0;
  mockAuthoring(t, async (url, init) => {
    equal(url, "/api/orgs/destination/author/pack");
    equal(init.signal, controller.signal);
    const expected = count++ === 0 ? { action: "preview", content } : { action: "apply", content, token: "view-1" };
    deepEqual(JSON.parse(init.body), expected);
    return Response.json({ ok: true, items, warnings: [], ...(expected.action === "preview" ? { token: "view-1" } : {}) });
  });
  const preview = await requestPack("destination", { action: "preview", content }, controller.signal);
  deepEqual(preview, { items, warnings: [], token: "view-1" });
  const applied = await requestPack("destination", { action: "apply", content, token: preview.token }, controller.signal);
  deepEqual(applied, { items, warnings: [] });
  equal(count, 2);
});

test("preview requires a usable review and surfaces errors from the server", async t => {
  const responses = [
    Response.json({ ok: true, items: [{ ...item, target_id: item.id, action: "overwrite" }], warnings: [], token: "view-1" }),
    Response.json({ ok: true, items: [{ ...item, target_id: item.id, action: "create" }], warnings: [] }),
    Response.json({ ok: false, error: "A required policy is missing." }, { status: 400 }),
  ];
  mockAuthoring(t, async () => responses.shift());
  const preview = () => requestPack("destination", { action: "preview", content });
  await rejects(preview, /invalid pack response/);
  await rejects(preview, /invalid pack response/);
  await rejects(preview, /required policy is missing/);
});

test("version 2 packs support procedure dependencies and separate team and workflow IDs", async t => {
  const procedure = { ...item, kind: "procedure", id: "note-art-review", markdown: "# Review procedure" };
  const workflow = { ...item, kind: "workflow", id: "concept-art", markdown: "# Concept art" };
  const team = { ...workflow, kind: "team", markdown: '{ "workflow_ids": ["concept-art"] }' };
  const items = [procedure, workflow, team];
  const version2 = {
    ...pack, schema_version: 2, pack_id: team.id, roots: [{ kind: team.kind, id: team.id }], items,
  };
  const mappings = [
    { ...procedure, target_id: procedure.id, action: "reuse" },
    { ...workflow, target_id: "concept-art-2", action: "rename" },
    { ...team, target_id: team.id, action: "create" },
  ];
  mockAuthoring(t, async (_, init) => {
    const request = JSON.parse(init.body);
    if (request.action === "export") {
      equal(request.kind, "team");
      return Response.json({ ok: true, warnings: [], pack: version2 });
    }
    deepEqual(JSON.parse(request.content), version2);
    return Response.json({ ok: true, warnings: [], items: mappings, token: "team-review" });
  });
  const exported = await requestPack("destination", { action: "export", kind: team.kind, id: team.id });
  const preview = await requestPack("destination", { action: "preview", content: serializePackFile(exported.pack) });
  deepEqual(preview, { items: mappings, warnings: [], token: "team-review" });
});

test("organization export and import keep multiple teams and target the selected organization", async t => {
  const teams = ["concept-art", "production"].map(id => ({ ...item, kind: "team", id, markdown: '{}' }));
  const version3 = { ...pack, schema_version: 3, pack_id: "source", roots: [{ kind: "organization", id: "source" }],
    items: [item, ...teams] };
  const items = version3.items.map(definition => ({ ...definition, target_id: definition.id, action: "create" }));
  mockAuthoring(t, async (url, init) => {
    const request = JSON.parse(init.body);
    if (request.action === "export") {
      equal(url, "/api/orgs/source/author/pack");
      deepEqual(request, { action: "export", kind: "organization", id: "source" });
      return Response.json({ ok: true, warnings: [], pack: version3 });
    }
    equal(url, "/api/orgs/destination/author/pack");
    deepEqual(JSON.parse(request.content), version3);
    if (request.action === "preview") return Response.json({ ok: true, warnings: [], items, token: "org-review" });
    equal(request.token, "org-review");
    return Response.json({ ok: true, warnings: [], items });
  });
  const exported = await requestPack("source", { action: "export", kind: "organization", id: "source" });
  const content = await readPackFile(new Blob([serializePackFile(exported.pack)]));
  const preview = await requestPack("destination", { action: "preview", content });
  deepEqual(preview.items, items);
  deepEqual(await requestPack("destination", { action: "apply", content, token: preview.token }), { items, warnings: [] });
});

test("only version 3 files may use the 2 MiB byte limit", async () => {
  const envelope = { ...pack, schema_version: 3, roots: [{ kind: "organization", id: pack.pack_id }],
    items: [{ ...item, markdown: "" }] };
  const padding = MAX_ORGANIZATION_PACK_BYTES - Buffer.byteLength(JSON.stringify(envelope));
  const organizationPack = { ...envelope, items: [{ ...item, markdown: "é".repeat(Math.floor(padding / 2)) + "x".repeat(padding % 2) }] };
  const compact = serializePackFile(organizationPack);
  equal(Buffer.byteLength(compact), MAX_ORGANIZATION_PACK_BYTES);
  equal(await readPackFile(new Blob([compact])), compact);
  await rejects(readPackFile(new Blob([compact, " "])), /2 MiB/);
  const legacyPack = { ...organizationPack, schema_version: 2, roots: pack.roots };
  await rejects(readPackFile(new Blob([JSON.stringify(legacyPack)])), /256 KiB/);
});

test("static and read-only documents cannot call the authoring endpoint", async t => {
  mockAuthoring(t, async () => { throw new Error("Unexpected network request"); }, null);
  await rejects(requestPack("destination", { action: "preview", content }), /local desktop Studio/);
});

test("path approval shows the server's assignments and can be sent with the reviewed pack", async t => {
  const workflow = { ...item, kind: "workflow", id: "asset-review" };
  const items = [{ ...workflow, target_id: workflow.id, action: "create" }];
  const pathScopes = ["asset-review / model / artist → assets/models", "asset-review / check / reviewer → assets/review"];
  mockAuthoring(t, async (_, init) => {
    const request = JSON.parse(init.body);
    if (request.action === "preview") {
      deepEqual(request, { action: "preview", content });
      return Response.json({ ok: true, items, warnings: [], token: "path-review", path_scopes: pathScopes });
    }
    deepEqual(request, { action: "apply", content, token: "path-review", confirm_paths: true });
    return Response.json({ ok: true, items, warnings: [] });
  });
  const preview = await requestPack("destination", { action: "preview", content });
  deepEqual(preview.path_scopes, pathScopes);
  deepEqual(await requestPack("destination", {
    action: "apply", content, token: preview.token, confirm_paths: true,
  }), { items, warnings: [] });
});

test("upload preserves Unicode and applies the limit to UTF-8 bytes", async () => {
  const unicode = '{ "description": "Éclairage" }\r\n';
  equal(await readPackFile(new Blob([unicode])), unicode);
  equal((await readPackFile(new Blob(["é".repeat(MAX_PACK_BYTES / 2)]))).length, MAX_PACK_BYTES / 2);
  await rejects(readPackFile(new Blob(["é".repeat(MAX_PACK_BYTES / 2 + 1)])), /256 KiB/);
  await rejects(readPackFile(new Blob([])), /256 KiB/);
  await rejects(readPackFile(new Blob([Uint8Array.of(255)])), /UTF-8/);
});
