import assert from "node:assert/strict";
import { test } from "node:test";
import authoringPlugin from "../server/authoringPlugin.ts";

test("pack transfers require a scoped, authenticated loopback POST", async () => {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host: "127.0.0.1" } });
  const tag = plugin.transformIndexHtml("").tags.find(t => t.attrs.name === "rr-author-token");
  let handle;
  plugin.configureServer({ middlewares: { use(handler) { handle = handler; } } });
  const scoped = "/api/orgs/default/author/pack";
  async function invoke({ url = scoped, method = "POST", remoteAddress = "127.0.0.1",
    origin = "http://127.0.0.1:5173", authenticated = true } = {}) {
    const headers = { host: "127.0.0.1:5173", origin };
    if (authenticated) headers.authorization = "Bearer " + tag.attrs.content;
    const res = { setHeader() {}, end() {} };
    await handle({ url, method, socket: { remoteAddress }, headers }, res, () => assert.fail("unhandled"));
    return res.statusCode;
  }
  assert.equal(await invoke({ authenticated: false }), 401);
  assert.equal(await invoke({ remoteAddress: "192.0.2.2" }), 403);
  assert.equal(await invoke({ origin: "https://example.invalid" }), 403);
  assert.equal(await invoke({ method: "GET" }), 404);
  assert.equal(await invoke({ url: "/api/author/pack" }), 404);
  plugin.configResolved({ server: { host: "0.0.0.0" } });
  assert.equal(await invoke(), 403);
});
