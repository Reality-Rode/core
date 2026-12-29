import assert from "node:assert/strict";
import test from "node:test";
import { EventEmitter } from "node:events";
import authoringPlugin from "../server/authoringPlugin.ts";
import { liveOrganizationRegistries } from "../server/liveDataPlugin.ts";

// Exercise the real middleware without binding a port, opening a project or
// invoking an operator process. All of these requests must stop at the boundary.
function localStudio(host = "127.0.0.1", readRegistry) {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host } });
  const tag = plugin.transformIndexHtml("")?.tags?.find(item => item.attrs.name === "rr-author-token");
  let handle;
  const server = { middlewares: { use(handler) { handle = handler; } } };
  if (readRegistry) liveOrganizationRegistries.set(server, readRegistry);
  plugin.configureServer(server);
  return async (url, { method = "POST", authenticated = true, remoteAddress = "127.0.0.1", origin } = {}) => {
    const req = Object.assign(new EventEmitter(), {
      method, url, socket: { remoteAddress },
      headers: {
        host: "127.0.0.1:5173", origin,
        ...(authenticated && tag && { authorization: "Bearer " + tag.attrs.content }),
      },
    });
    const res = { setHeader() {}, end() {} };
    await handle(req, res, () => assert.fail("request bypassed the authoring boundary"));
    return res.statusCode;
  };
}

test("scoped authoring reads reuse the registry only for authenticated named requests", async () => {
  let reads = 0;
  const invoke = localStudio("127.0.0.1", async () => {
    reads += 1;
    return [{ id: "demo", name: "Demo" }];
  });
  const url = id => `/api/orgs/${id}/author/proposals?id=INVALID`;
  assert.equal(await invoke(url("demo"), { method: "GET", authenticated: false }), 401);
  assert.equal(await invoke(url("default"), { method: "GET" }), 400);
  assert.equal(reads, 0);
  assert.equal(await invoke(url("missing"), { method: "GET" }), 404);
  assert.equal(await invoke(url("demo"), { method: "GET" }), 400);
  assert.equal(reads, 2);
});

for (const command of ["project/instructions", "workflow/documents"]) {
  test(command + " requires a scoped, authenticated same-origin desktop session", async () => {
    const url = "/api/orgs/demo/author/" + command;
    const invoke = localStudio();
    assert.equal(await invoke(url, { authenticated: false }), 401);
    assert.equal(await invoke(url, { origin: "https://other.invalid" }), 403);
    assert.equal(await invoke(url, { remoteAddress: "192.0.2.1" }), 403);
    assert.equal(await invoke("/api/author/" + command), 404);
    assert.equal(await localStudio("0.0.0.0")(url), 403);
  });
}
