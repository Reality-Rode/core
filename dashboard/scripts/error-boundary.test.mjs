import assert from "node:assert/strict";
import path from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { isModuleLoadError } from "../src/lib/errorBoundary.ts";

// Just enough of a DOM for the real React reconciler to mount into, so these tests
// need no DOM package. Layout, events and the browser's own behaviour are not covered.
class FakeNode {
  constructor(nodeType, name, ownerDocument) {
    Object.assign(this, { nodeType, nodeName: name, tagName: name, ownerDocument, childNodes: [], parentNode: null, style: {} });
    this.namespaceURI = "http://www.w3.org/1999/xhtml";
  }
  appendChild(child) { return this.insertBefore(child, null); }
  insertBefore(child, before) {
    child.parentNode?.removeChild(child);
    const index = before ? this.childNodes.indexOf(before) : this.childNodes.length;
    this.childNodes.splice(index, 0, child);
    child.parentNode = this;
    return child;
  }
  removeChild(child) {
    this.childNodes.splice(this.childNodes.indexOf(child), 1);
    child.parentNode = null;
    return child;
  }
  get firstChild() { return this.childNodes[0] ?? null; }
  get textContent() { return this.nodeType === 3 ? this.nodeValue : this.childNodes.map(node => node.textContent).join(""); }
  set textContent(text) {
    this.childNodes = [];
    if (text) this.appendChild(this.ownerDocument.createTextNode(text));
  }
  setAttribute(name, value) { (this.attributes ??= {})[name] = String(value); }
  removeAttribute(name) { delete this.attributes?.[name]; }
  addEventListener() {}
  removeEventListener() {}
}

const document = new FakeNode(9, "#document", null);
document.createElement = name => new FakeNode(1, name.toUpperCase(), document);
document.createElementNS = (_, name) => new FakeNode(1, name, document);
document.createTextNode = text => Object.assign(new FakeNode(3, "#text", document), { nodeValue: String(text) });
document.documentElement = document.createElement("html");

let reloads = 0;
globalThis.window = { document, HTMLIFrameElement: class {}, addEventListener() {}, removeEventListener() {},
  location: { reload: () => { reloads += 1; } } };
globalThis.document = document;
document.defaultView = globalThis.window;
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// Bundled React schedules act() work on message channels it never closes.
const ports = [];
globalThis.MessageChannel = class extends MessageChannel {
  constructor() { super(); ports.push(this.port1); }
};
after(() => ports.forEach(port => port.close()));

// Bundle the component with React so both share one copy and Node can load the TSX.
const root = fileURLToPath(new URL("../", import.meta.url));
const source = path.join(root, "src/components/ErrorBoundary.tsx").replaceAll("\\", "/");
const { output } = await build({
  root, configFile: false, envFile: false, publicDir: false, logLevel: "error",
  define: { "process.env.NODE_ENV": '"development"' },
  ssr: { noExternal: true },
  build: { ssr: true, write: false, minify: false, rollupOptions: { input: "harness" } },
  plugins: [{
    name: "harness",
    resolveId: id => id === "harness" ? "\0harness" : null,
    load: id => id === "\0harness" ? `
      export { ErrorBoundary } from ${JSON.stringify(source)};
      export { act, createElement, lazy, Suspense, useEffect } from "react";
      export { createRoot } from "react-dom/client";` : null,
  }],
});
const { ErrorBoundary, act, createElement: h, lazy, Suspense, useEffect, createRoot } =
  await import("data:text/javascript;base64," + Buffer.from(output[0].code).toString("base64"));

const find = (node, name) => node.nodeName === name ? node
  : node.childNodes.reduce((found, child) => found ?? find(child, name), null);
function click(button) {
  const key = Object.keys(button).find(item => item.startsWith("__reactProps"));
  return act(async () => button[key].onClick());
}

async function mount(t) {
  // React and the boundary report caught errors to the console; keep test output readable.
  t.mock.method(console, "error", () => {});
  const container = document.createElement("div");
  const app = createRoot(container);
  t.after(() => act(async () => app.unmount()));
  return { container, render: element => act(async () => app.render(element)) };
}

// A child that fails while `broken` is set and counts how often it is mounted.
function probe(text) {
  const state = { broken: false, mounts: 0 };
  function Probe() {
    useEffect(() => { state.mounts += 1; }, []);
    if (state.broken) throw new Error("records are malformed");
    return h("p", null, text);
  }
  return { state, element: () => h(Probe) };
}

test("a failing panel shows its fallback while siblings keep rendering, and retry recovers", async t => {
  const { container, render } = await mount(t);
  const bad = probe("ledger rows");
  const good = probe("other panel");
  bad.state.broken = true;
  await render(h("div", null,
    h(ErrorBoundary, { variant: "panel", name: "Token ledger" }, bad.element()),
    h(ErrorBoundary, { variant: "panel", name: "Other" }, good.element())));
  assert.match(container.textContent, /Token ledger couldn’t be shown/);
  assert.match(container.textContent, /other panel/);
  assert.match(container.textContent, /records are malformed/);
  assert.equal(find(container, "DETAILS").attributes.open, undefined);
  assert.equal(find(container, "BUTTON").textContent, "Try again");

  bad.state.broken = false;
  await click(find(container, "BUTTON"));
  assert.match(container.textContent, /ledger rows/);
  assert.doesNotMatch(container.textContent, /couldn’t/);
  assert.equal(good.state.mounts, 1);
});

test("a new resetKey clears the error without remounting healthy children", async t => {
  const { container, render } = await mount(t);
  const page = probe("page body");
  const view = key => render(h(ErrorBoundary, { resetKey: key }, page.element()));

  await view("a");
  await view("b");
  assert.equal(page.state.mounts, 1);

  // The page fails on the same update that changes the key, as a navigation does.
  page.state.broken = true;
  await view("c");
  assert.match(container.textContent, /This page couldn’t be shown/);

  page.state.broken = false;
  await view("c");
  assert.match(container.textContent, /couldn’t/);
  await view("d");
  assert.equal(container.textContent, "page body");
});

test("a rejected lazy import offers a page reload instead of a retry", async t => {
  const { container, render } = await mount(t);
  const Missing = lazy(() => Promise.reject(new TypeError("Failed to fetch dynamically imported module: /assets/page.js")));
  await render(h(ErrorBoundary, null, h(Suspense, { fallback: "Loading" }, h(Missing))));
  assert.match(container.textContent, /This page couldn’t be loaded/);
  const button = find(container, "BUTTON");
  assert.equal(button.textContent, "Reload page");
  await click(button);
  assert.equal(reloads, 1);
});

test("module load failures are recognized in each browser's wording", () => {
  for (const message of [
    "Failed to fetch dynamically imported module: http://localhost/assets/a.js",
    "error loading dynamically imported module: http://localhost/assets/a.js",
    "Importing a module script failed.",
    "Unable to preload CSS for /assets/a.css",
    "'text/html' is not a valid JavaScript MIME type.",
  ]) assert.ok(isModuleLoadError(new TypeError(message)), message);
  for (const error of [new TypeError("Failed to fetch"), new TypeError("rows.filter is not a function"), null]) {
    assert.ok(!isModuleLoadError(error));
  }
});
