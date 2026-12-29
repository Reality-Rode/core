import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { EventEmitter } from "node:events";
import { syncBuiltinESMExports } from "node:module";
import { PassThrough, Readable } from "node:stream";
import { test } from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";
import { MAX_ORGANIZATION_PACK_BYTES } from "../src/lib/organizationPack.ts";

const scoped = "/api/orgs/default/author/pack";

function localAuthoring() {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host: "127.0.0.1" } });
  const tag = plugin.transformIndexHtml("").tags.find(t => t.attrs.name === "rr-author-token");
  let handle;
  plugin.configureServer({ middlewares: { use(handler) { handle = handler; } } });
  async function invoke({ url = scoped, method = "POST", remoteAddress = "127.0.0.1",
    origin = "http://127.0.0.1:5173", authenticated = true, body = "" } = {}) {
    const headers = { host: "127.0.0.1:5173", origin };
    if (authenticated) headers.authorization = "Bearer " + tag.attrs.content;
    const res = { setHeader() {}, end() {} };
    const req = Object.assign(Readable.from([Buffer.from(body)]), { url, method, socket: { remoteAddress }, headers });
    await handle(req, res, () => assert.fail("unhandled"));
    return res.statusCode;
  }
  return { plugin, invoke };
}

test("pack transfers require a scoped, authenticated loopback POST", async () => {
  const { plugin, invoke } = localAuthoring();
  assert.equal(await invoke({ authenticated: false }), 401);
  assert.equal(await invoke({ remoteAddress: "192.0.2.2" }), 403);
  assert.equal(await invoke({ origin: "https://example.invalid" }), 403);
  assert.equal(await invoke({ method: "GET" }), 404);
  assert.equal(await invoke({ url: "/api/author/pack" }), 404);
  plugin.configResolved({ server: { host: "0.0.0.0" } });
  assert.equal(await invoke(), 403);
});

test("only the pack route accepts a request containing an escaped 2 MiB pack", async t => {
  let forwarded;
  const mock = t.mock.method(childProcess, "spawn", (_python, args) => {
    assert.ok(args.includes("pipeline.authoring"));
    assert.equal(args.at(-1), "pack");
    const child = Object.assign(new EventEmitter(), {
      stdin: new PassThrough(), stdout: new PassThrough(), stderr: new PassThrough(),
    });
    child.stdin.on("data", data => { forwarded = data.toString("utf-8"); });
    child.stdin.on("end", () => {
      child.stdout.write('{"ok":true}');
      child.emit("close", 0);
    });
    return child;
  });
  syncBuiltinESMExports();
  t.after(() => {
    mock.mock.restore();
    syncBuiltinESMExports();
  });
  const { invoke } = localAuthoring();
  const json = '{"schema_version":3}';
  const content = json + "\t".repeat(MAX_ORGANIZATION_PACK_BYTES - json.length);
  const body = JSON.stringify({ action: "apply", content, token: "review-token" });
  assert.equal(await invoke({ body }), 200);
  assert.equal(forwarded, body);
  assert.equal(await invoke({ url: "/api/orgs/default/author/stage", body }), 413);
  assert.equal(await invoke({ body: " ".repeat(2 * MAX_ORGANIZATION_PACK_BYTES + 1025) }), 413);
  assert.equal(mock.mock.callCount(), 1);
});
