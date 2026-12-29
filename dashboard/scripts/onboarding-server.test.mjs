import assert from "node:assert/strict";
import test from "node:test";
import { EventEmitter } from "node:events";
import authoringPlugin from "../server/authoringPlugin.ts";

// Exercise the real middleware without binding a port, opening a project or
// invoking an operator process. All of these requests must stop at the boundary.
function localStudio(host = "127.0.0.1") {
  const plugin = authoringPlugin();
  plugin.configResolved({ server: { host } });
  const tag = plugin.transformIndexHtml("")?.tags?.find(item => item.attrs.name === "rr-author-token");
  let handle;
  plugin.configureServer({ middlewares: { use(handler) { handle = handler; } } });
  return async (url, { authenticated = true, remoteAddress = "127.0.0.1", origin } = {}) => {
    const req = Object.assign(new EventEmitter(), {
      method: "POST", url, socket: { remoteAddress },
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
