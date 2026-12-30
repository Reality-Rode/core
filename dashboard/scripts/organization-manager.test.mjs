import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("Organization Manager is built in without a team role or workflow", async t => {
  const server = await createServer({
    configFile: false, server: { middlewareMode: true, hmr: false },
    optimizeDeps: { noDiscovery: true }, esbuild: { jsx: "automatic" },
  });
  t.after(() => server.close());
  const { OrganizationManager } = await server.ssrLoadModule("/src/components/OrganizationManager.tsx");
  const render = props => renderToStaticMarkup(createElement(OrganizationManager, {
    enabled: true, busy: false, open: false, onToggle() {}, ...props,
  }));
  for (const scope of ["default", "Game Dev Studio", "New organization"]) {
    const html = render({ scope });
    assert.match(html, /Organization Manager/);
    assert.ok(html.includes(scope));
    assert.match(html, /Draft with Agent/);
    assert.doesNotMatch(html, /<button[^>]* disabled=/);
  }
  assert.match(render({ open: true }), /aria-controls="manager-draft"/);
  assert.match(render({ busy: true }), /<button[^>]* disabled=/);
  assert.doesNotMatch(render({ enabled: false }), /<button/);
});
