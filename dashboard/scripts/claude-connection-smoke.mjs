// Browser check for the two Claude choices in Studio. Every provider reply is
// synthetic, so no Claude Code installation, account or network is used.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { build, createServer } from "vite";
import authoringPlugin from "../server/authoringPlugin.ts";
import { catalogWorker } from "../server/catalogWorker.ts";

const dashboard = fileURLToPath(new URL("../", import.meta.url));
const repo = path.resolve(dashboard, "..");
const host = "127.0.0.1";
const fixtureParent = path.dirname(repo);
const fixturePrefix = ".rr-claude-smoke-";
const org = "alpha";
const prompt = "Require a second reader for every synthetic garden plan.";
const shots = process.env.RR_SMOKE_SHOTS;

const automatic = { provider: "claude-local", model: "sonnet", choice: "auto-choice", revision: "auto-1", verified: false };
const paste = { provider: "claude-code", model: "sonnet", choice: "paste-choice", revision: "interactive", verified: false };
const exact = { ...automatic, model: "claude-sonnet-5-6", choice: "exact-choice" };
const local = patch => ({ provider: "claude-local", installed: true, signed_in: false, login_pending: false,
  refusal: null, billing: null, models: [], ...patch });
const ready = billing => local({ signed_in: true, billing, models: [automatic, exact] });

// Each state shows its name and exactly one next step.
const states = [
  { name: "missing", row: local({ installed: false, refusal: "REFUSE_NOT_INSTALLED" }), label: "Not installed", text: "Install Claude Code on this computer", control: "Installation guide" },
  { name: "too-old", row: local({ refusal: "REFUSE_CLI_VERSION" }), label: "Update needed", text: "claude update", control: "Copy command" },
  { name: "signed-out", row: local({ refusal: "REFUSE_SIGNED_OUT" }), label: "Signed out", text: "claude auth login", control: "Copy command" },
  { name: "account", row: local({ refusal: "REFUSE_AUTH_POLICY" }), label: "Account not supported", text: "claude auth login", control: "Copy command" },
  { name: "failing", row: local({ refusal: "REFUSE_LAUNCH" }), label: "Not working", text: "Check that it opens in a terminal" },
  { name: "ready-subscription", row: ready("subscription"), label: "Ready", text: "Uses your Claude subscription." },
  { name: "ready-api", row: ready("api"), label: "Ready", text: "You pay for each request." },
];

// The browser reads these on each request. The test changes them between steps.
const stub = { row: ready("subscription"), fallback: null, sent: [], reply: null };

async function fixture(root) {
  const packageNames = await readdir(path.join(repo, "packages"));
  for (const name of packageNames) {
    const sourceDir = path.join("packages", name, "src");
    try {
      await cp(path.join(repo, sourceDir), path.join(root, sourceDir), { recursive: true });
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
  }
  await cp(path.join(repo, "pyproject.toml"), path.join(root, "pyproject.toml"));
  await cp(path.join(repo, "shared", "policies"), path.join(root, "shared", "policies"), { recursive: true });
  const knowledge = path.join(root, "orgs", org, "knowledge");
  await mkdir(knowledge, { recursive: true });
  await writeFile(path.join(root, "orgs", org, "org.yaml"), "id: " + org + "\nname: " + org + "\nactive_roles: []\n");
  for (const id of ["policy-destructive-ops", "policy-secrets"]) {
    await cp(path.join(root, "shared", "policies", id, "1.0.0.md"), path.join(knowledge, id + ".md"));
  }
  return packageNames.map(name => path.join(root, "packages", name, "src")).join(path.delimiter);
}

function stubPlugin(worker) {
  return {
    name: "rr-claude-smoke-stub",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const pathname = new URL(req.url, "http://" + host).pathname;
        const reply = (status, value) => {
          res.statusCode = status;
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify(value));
        };
        const author = pathname.match(/^\/api\/(?:orgs\/[a-z]+\/)?author\/(provider\/.*|providers|draft|refine|jobs\/status|shadow\/scenarios)$/);
        if (author) {
          if (author[1] === "provider/catalog") return reply(200, { ok: true, default: stub.fallback, providers: [
            stub.row,
            { provider: "claude-code", installed: false, signed_in: false, login_pending: false, handoff: true, refusal: null, models: [paste] },
          ] });
          if (author[1] === "provider/test") return reply(503, { ok: false, error: "REFUSE_MANAGED_SETTINGS" });
          if (author[1] === "providers") return reply(200, { ok: true, providers: [] });
          if (author[1] === "draft") {
            let body = "";
            for await (const chunk of req) body += chunk;
            stub.sent.push(JSON.parse(body));
            return reply(202, { ok: true, pending: true });
          }
          if (author[1] === "jobs/status" && stub.reply) return reply(stub.reply.status, stub.reply.payload);
          if (author[1] === "jobs/status") return reply(202, { ok: true, pending: true });
          return reply(403, { ok: false, error: "Not part of this check" });
        }
        const match = pathname.match(/^\/data\/orgs\/(alpha)\/(catalog|workflow)\.json$/);
        if (!match && pathname !== "/api/orgs") return next();
        try {
          reply(200, match ? await worker.request(match[2], match[1]) : await worker.request("orgs", "default"));
        } catch (error) {
          next(error);
        }
      });
    },
  };
}

async function until(label, read) {
  const deadline = Date.now() + 20_000;
  do {
    const result = await read();
    if (result) return result;
    await sleep(100);
  } while (Date.now() < deadline);
  assert.fail("Timed out waiting for " + label);
}

async function withBrowser(root, test) {
  const executable = process.env.RR_SMOKE_BROWSER || (process.platform === "win32"
    ? "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
    : process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "chromium");
  const profile = path.join(root, "browser");
  const browser = spawn(executable, [
    "--headless", "--no-first-run", "--disable-background-networking", "--disable-gpu", "--no-proxy-server",
    "--user-data-dir=" + profile, "--remote-debugging-port=0",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE " + host, "about:blank",
  ], { stdio: "ignore", windowsHide: true });
  let launchError;
  const closed = once(browser, "close").catch(error => { launchError = error; });
  let socket;
  try {
    const port = await until("Chromium DevTools (set RR_SMOKE_BROWSER to override)", async () => {
      if (launchError) throw launchError;
      if (browser.exitCode !== null) throw new Error("Headless browser exited (" + browser.exitCode + ")");
      try {
        return (await readFile(path.join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0];
      } catch (error) {
        if (error.code !== "ENOENT" && error.code !== "EBUSY") throw error;
      }
    });
    const tabs = await fetch("http://" + host + ":" + port + "/json/list", { signal: AbortSignal.timeout(5000) });
    const tab = (await tabs.json()).find(item => item.type === "page" && item.url === "about:blank");
    assert.ok(tab, "Headless browser started with a blank tab");
    socket = new WebSocket(tab.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, { once: true });
      socket.addEventListener("error", reject, { once: true });
    });

    let nextId = 0;
    function cdp(method, params = {}) {
      const id = ++nextId;
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => finish(reject, new Error("DevTools timed out: " + method)), 15_000);
        const disconnected = () => finish(reject, new Error("DevTools disconnected: " + method));
        const finish = (callback, value) => {
          clearTimeout(timeout);
          socket.removeEventListener("message", receive);
          socket.removeEventListener("close", disconnected);
          callback(value);
        };
        const receive = ({ data }) => {
          const reply = JSON.parse(data);
          if (reply.id !== id) return;
          if (reply.error) finish(reject, new Error(reply.error.message));
          else finish(resolve, reply.result);
        };
        socket.addEventListener("message", receive);
        socket.addEventListener("close", disconnected);
        socket.send(JSON.stringify({ id, method, params }));
      });
    }
    async function evaluate(fn, ...args) {
      const response = await cdp("Runtime.evaluate", {
        expression: "(" + fn + ")(..." + JSON.stringify(args) + ")", returnByValue: true,
      });
      assert.ok(!response.exceptionDetails, response.exceptionDetails?.exception?.description ?? "Studio DOM exception");
      return response.result.value;
    }
    const pageErrors = [];
    socket.addEventListener("message", ({ data }) => {
      const { method, params } = JSON.parse(data);
      if (method === "Runtime.exceptionThrown") pageErrors.push(params.exceptionDetails.text);
    });
    await cdp("Runtime.enable");
    await cdp("Page.enable");
    try {
      await test(cdp, evaluate);
    } catch (error) {
      const body = await evaluate(() => document.body?.innerText).catch(() => "");
      throw new Error(error.message + "\n" + body, { cause: error });
    }
    assert.deepEqual(pageErrors, []);
  } finally {
    socket?.close();
    if (browser.exitCode === null) browser.kill();
    await Promise.race([closed, sleep(3000, undefined, { ref: false })]);
  }
}

async function checkBrowser(origin, cdp, evaluate) {
  const visible = text => until(text, () => evaluate(label => document.body?.innerText.includes(label), text));
  const key = async (name, code, options = {}) => {
    const event = { key: name, code: options.code ?? name, windowsVirtualKeyCode: code, modifiers: options.modifiers ?? 0 };
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", ...event, ...(options.text ? { text: options.text } : {}) });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", ...event });
  };
  const enter = () => key("Enter", 13, { text: "\r" });
  // Reach a control only by pressing Tab, as a keyboard user would.
  const tabTo = async (label, tag = "") => {
    for (let press = 0; press < 150; press++) {
      const found = await evaluate((name, kind) => {
        const el = document.activeElement;
        if (!el || (kind && el.tagName !== kind)) return false;
        const text = kind === "SELECT" || kind === "TEXTAREA" ? el.closest("label")?.innerText ?? "" : el.getAttribute("aria-label") ?? el.innerText ?? "";
        return text.trim().startsWith(name);
      }, label, tag);
      if (found) return;
      await key("Tab", 9);
    }
    assert.fail("Tab never reached " + label);
  };
  const focusRing = () => evaluate(() => {
    const style = getComputedStyle(document.activeElement);
    return style.outlineStyle !== "none" && style.outlineWidth !== "0px" || style.boxShadow !== "none";
  });
  const selectByKeyboard = async (label, optionText) => {
    await until("model option " + optionText, () => evaluate(wanted => [...document.querySelectorAll("select:not(:disabled) option")]
      .some(item => item.textContent === wanted), optionText));
    await tabTo(label, "SELECT");
    for (let press = 0; press < 12; press++) {
      const current = await evaluate(() => document.activeElement.selectedOptions[0]?.textContent);
      if (current === optionText) return;
      await key("ArrowDown", 40);
    }
    assert.fail("Arrow keys never reached " + optionText);
  };
  // The lowest contrast ratio among the text in the Claude Code card.
  const contrast = () => evaluate(() => {
    const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    const paint = colors => {
      canvas.clearRect(0, 0, 1, 1);
      for (const color of colors) { canvas.fillStyle = color; canvas.fillRect(0, 0, 1, 1); }
      return [...canvas.getImageData(0, 0, 1, 1).data].slice(0, 3);
    };
    const light = rgb => rgb.map(value => value / 255)
      .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
      .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    const heading = [...document.querySelectorAll("h3")].find(item => item.textContent === "Claude Code (automatic)");
    let lowest = 21;
    for (const el of heading.closest("section").querySelectorAll("*")) {
      if (el.disabled || el.closest(":disabled") || ![...el.childNodes].some(node => node.nodeType === 3 && node.textContent.trim())) continue;
      const layers = [];
      for (let parent = el; parent; parent = parent.parentElement) layers.unshift(getComputedStyle(parent).backgroundColor);
      const [a, b] = [light(paint(layers)), light(paint([...layers, getComputedStyle(el).color]))];
      lowest = Math.min(lowest, (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05));
    }
    return lowest;
  });
  const shot = async name => {
    if (!shots) return;
    const { data } = await cdp("Page.captureScreenshot", { format: "png" });
    await writeFile(path.join(shots, name + ".png"), Buffer.from(data, "base64"));
  };
  const open = async page => {
    await cdp("Page.navigate", { url: "about:blank" });
    await until("blank page", () => evaluate(() => location.href === "about:blank"));
    await cdp("Page.navigate", { url: origin + "/o/" + org + page });
    await until("page " + page, () => evaluate(() => document.readyState === "complete" && Boolean(document.querySelector("h1, h2")) &&
      !document.body.innerText.includes("Loading page")));
  };
  const card = () => evaluate(() => [...document.querySelectorAll("h3")]
    .find(item => item.textContent === "Claude Code (automatic)")?.closest("section").innerText);

  await cdp("Emulation.setDeviceMetricsOverride", { width: 1100, height: 1000, deviceScaleFactor: 1, mobile: false });
  await open("/settings");
  for (const theme of ["light", "dark"]) {
    await evaluate(value => localStorage.setItem("rr.theme.v1", value), theme);
    for (const state of states) {
      stub.row = state.row;
      await open("/settings");
      await until(state.name + " label", async () => (await card())?.includes(state.label));
      assert.equal(await evaluate(() => document.documentElement.dataset.theme), theme);
      const text = await card();
      assert.ok(text.includes(state.text), state.name + ": " + text);
      // The paste choice is always there, separate and usable.
      await visible("Claude chat (copy and paste)");
      await visible("No setup needed");
      const controls = await evaluate(() => [...document.querySelectorAll("h3")]
        .find(item => item.textContent === "Claude Code (automatic)").closest("section").querySelectorAll("button, a").length);
      if (state.row.models.length) {
        await tabTo("Claude model", "SELECT");
      } else {
        assert.equal(controls, state.control ? 1 : 0, state.name + " offers one next step");
        await tabTo(state.control ?? "Refresh status");
      }
      assert.ok(await focusRing(), state.name + " shows keyboard focus");
      const ratio = await contrast();
      assert.ok(ratio >= 4.5, theme + " " + state.name + " contrast " + ratio.toFixed(2));
      await evaluate(() => [...document.querySelectorAll("h3")]
        .find(item => item.textContent === "Claude Code (automatic)").scrollIntoView({ block: "center" }));
      await shot(theme + "-" + state.name);
    }

    // A failed model test names the cause in Claude Code's own terms.
    await selectByKeyboard("Claude model", "Sonnet");
    await tabTo("Test model", "BUTTON");
    await enter();
    await visible("Claude Code loaded extra settings or tools");

    // Draft by keyboard alone. A failure keeps the text and offers, but never
    // makes, the switch to copy and paste.
    const [billing, billingText, option] = theme === "light"
      ? ["subscription", "Uses your Claude subscription.", "Claude Sonnet · Claude Code"]
      : ["api", "You pay for each request.", "claude-sonnet-5-6 · Claude Code"];
    stub.row = ready(billing);
    stub.sent = [];
    stub.reply = { status: 503, payload: { ok: false, error: "REFUSE_TOOL_ISOLATION" } };
    await evaluate(() => sessionStorage.clear());
    await open("/studio?tab=policies");
    await visible("Draft with Agent");
    await tabTo("Draft with Agent", "BUTTON");
    await enter();
    await visible("Describe what you want to enforce or automate");
    await selectByKeyboard("Model", option);
    await visible("Studio sends the request through Claude Code on this computer.");
    await visible(billingText);
    await visible("Drafting shares the description and relevant definition IDs with " + option + ".");
    await tabTo("Describe what you want", "TEXTAREA");
    await cdp("Input.insertText", { text: prompt });
    assert.equal(stub.sent.length, 0);
    await shot(theme + "-before-first-run");
    await tabTo("Generate Draft", "BUTTON");
    await enter();
    await visible("Claude Code loaded extra settings or tools");
    await visible("Your text is still here.");
    const draft = () => evaluate(() => [...document.querySelectorAll("textarea")]
      .find(item => item.closest("label")?.innerText.startsWith("Describe what you want"))?.value);
    const chosen = () => evaluate(() => [...document.querySelectorAll("select")]
      .find(item => item.closest("label")?.innerText.startsWith("Model")).selectedOptions[0].textContent);
    assert.equal(await draft(), prompt);
    assert.equal(await chosen(), option);
    assert.deepEqual(stub.sent.map(item => item.provider), ["claude-local"]);
    await shot(theme + "-failed");
    await tabTo("Switch to copy and paste", "BUTTON");
    await enter();
    await until("paste choice", async () => await chosen() === "Claude Sonnet · Copy and paste");
    assert.equal(await draft(), prompt);
    await visible("Ask Claude");
    assert.equal(await evaluate(() => document.activeElement.tagName), "SELECT", "Focus moves to the model");
    await sleep(1500);
    assert.equal(stub.sent.length, 1, "Switching sends nothing by itself");

    // A saved copy and paste default still opens that path.
    stub.fallback = { provider: "claude-code", model: "sonnet" };
    await open("/studio?tab=policies");
    await visible("Draft with Agent");
    await tabTo("Draft with Agent", "BUTTON");
    await enter();
    await until("saved paste default", async () => await chosen() === "Claude Sonnet · Copy and paste");
    await visible("prepare a prompt for you to copy into Claude");

    // A saved Claude Code default that is signed out offers the same switch.
    stub.fallback = { provider: "claude-local", model: "claude-sonnet-5-6" };
    stub.row = local({ refusal: "REFUSE_SIGNED_OUT" });
    await open("/studio?tab=policies");
    await visible("Draft with Agent");
    await tabTo("Draft with Agent", "BUTTON");
    await enter();
    await visible("Switch to copy and paste");
    assert.equal(stub.sent.length, 1);
    stub.fallback = null;
  }
}

const root = await mkdtemp(path.join(fixtureParent, fixturePrefix));
const previousHost = process.env.RR_DASHBOARD_HOST;
const previousPath = process.env.PYTHONPATH;
let server;
let worker;
try {
  process.env.RR_DASHBOARD_HOST = host;
  process.env.PYTHONPATH = "";
  const pythonPath = await fixture(root);
  const client = path.join(root, "client");
  await build({
    configFile: false, root: dashboard, publicDir: false, logLevel: "error",
    resolve: { alias: { "@": path.join(dashboard, "src") } },
    plugins: [react(), tailwindcss()], build: { outDir: client },
  });
  worker = catalogWorker(process.env.RR_PYTHON || "python", root,
    { ...process.env, PYTHONPATH: pythonPath, PYTHONIOENCODING: "utf-8" });
  server = await createServer({
    configFile: false, root: client, publicDir: false, cacheDir: path.join(root, "vite-cache"), logLevel: "error",
    plugins: [stubPlugin(worker), authoringPlugin(root)],
    server: { host, port: 0, strictPort: true, ws: false, fs: { allow: [client] } },
  });
  await server.listen(0);
  const { port } = server.httpServer.address();
  assert.notEqual(port, 5173);
  const origin = "http://" + host + ":" + port;
  await withBrowser(root, (cdp, evaluate) => checkBrowser(origin, cdp, evaluate));
  console.log("Claude connection browser smoke passed in light and dark themes and by keyboard.");
} finally {
  await server?.close();
  worker?.close();
  if (previousHost === undefined) delete process.env.RR_DASHBOARD_HOST;
  else process.env.RR_DASHBOARD_HOST = previousHost;
  if (previousPath === undefined) delete process.env.PYTHONPATH;
  else process.env.PYTHONPATH = previousPath;
  assert.equal(path.dirname(path.resolve(root)), fixtureParent);
  assert.ok(path.basename(root).startsWith(fixturePrefix));
  await rm(root, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
}
