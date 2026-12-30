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
const fixturePrefix = ".rr-role-tag-smoke-";
const primaryRole = "role-tag-smoke";
const emptyRole = "role-empty-smoke";
const donorRole = "role-donor-smoke";
const originalTag = "Alpha intake";
const existingTag = "Alpha review";
const otherOrgTag = "Beta triage";
const createdTag = " Release Ready ";
const savedTag = "Release Ready";
const yamlTag = "Manual review";
const blockerTag = "Pending review";
const blockerSession = "smoke-tag-publication-blocker";
const markdownSelector = "label:has(> span) textarea[rows='12']";
const pickerSelector = '[role="combobox"][aria-label="Find or add a role tag"]';
const searchSelector = 'input[aria-label="Search roles"]';

const source = (id, title, metadata) => [
  "---",
  "id: " + id,
  "type: role",
  "name: " + title,
  "source: guided-setup",
  "owner: smoke",
  "confidence: 1",
  "effective_from: 2025-01-01",
  "required_ids: [policy-destructive-ops, policy-secrets]",
  "allowed_tags: [routing-only]",
  "forbidden: [synthetic-forbidden-action]",
  "output_contract: Report findings",
  ...metadata,
  "---",
  "",
  "Preserve this synthetic role body.",
  "",
].join("\n");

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
  for (const [org, firstTag] of [["alpha", originalTag], ["beta", otherOrgTag]]) {
    const orgDir = path.join(root, "orgs", org);
    const knowledge = path.join(orgDir, "knowledge");
    await mkdir(knowledge, { recursive: true });
    const roleIds = [primaryRole, emptyRole, ...(org === "alpha" ? [donorRole] : [])];
    await writeFile(path.join(orgDir, "org.yaml"),
      "id: " + org + "\nname: " + org + "\nactive_roles: [" + roleIds.join(", ") + "]\n");
    for (const id of ["policy-destructive-ops", "policy-secrets"]) {
      await cp(path.join(root, "shared", "policies", id, "1.0.0.md"), path.join(knowledge, id + ".md"));
    }
    const [, metadata, body] = source(primaryRole, "Cross-team operator",
      ["tags: [" + firstTag + ", " + firstTag.toLowerCase() + "]", "metadata: {1: first}", "..."])
      .replace("allowed_tags: [routing-only]", "access: &access {allowed_tags: [routing-only]}\n<<: *access")
      .split("---\n");
    const fields = metadata.replace(/^(?!\.\.\.$)(?=\S)/gm, "  ");
    await writeFile(path.join(knowledge, primaryRole + ".md"), "---\n# Synthetic role\n" + fields + "---\n" + body);
    await writeFile(path.join(knowledge, emptyRole + ".md"), source(emptyRole, "Blank slate", []));
    if (org === "alpha") {
      const [, fields, body] = source(donorRole, "Release coordinator",
        ["studio_tags: &labels [" + existingTag + "]", "allowed_tags: *labels"])
        .replace("allowed_tags: [routing-only]\n", "")
        .split("---\n");
      const flow = "{" + fields.trimEnd().split("\n").join(", ") + "}";
      await writeFile(path.join(knowledge, donorRole + ".md"), "---\n" + flow + "\n---\n" + body);
    }
  }
  return packageNames.map(name => path.join(root, "packages", name, "src")).join(path.delimiter);
}

function catalogPlugin(worker) {
  return {
    name: "rr-role-tag-smoke-catalog",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const pathname = new URL(req.url, "http://" + host).pathname;
        const match = pathname.match(/^\/data\/orgs\/(alpha|beta)\/(catalog|workflow)\.json$/);
        // Studio requests provider status on mount. Keep model access outside this fixture.
        const provider = pathname.match(/^\/api\/(?:orgs\/(?:alpha|beta)\/)?author\/(provider\/.*|providers|draft|refine|shadow\/scenarios)$/);
        if (provider) {
          res.setHeader("Content-Type", "application/json");
          if (provider[1] === "provider/catalog") {
            res.end(JSON.stringify({ ok: true, providers: [], default: null }));
          } else if (provider[1] === "providers") {
            res.end(JSON.stringify({ ok: true, providers: [] }));
          } else {
            res.statusCode = 403;
            res.end(JSON.stringify({ ok: false, error: "Providers are disabled in the role tag fixture" }));
          }
          return;
        }
        if (!match && pathname !== "/api/orgs") return next();
        try {
          const data = match ? await worker.request(match[2], match[1]) : await worker.request("orgs", "default");
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify(data));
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

function withoutStudioTags(markdown) {
  return markdown.replace(/\r\n/g, "\n").replace(/^[ \t]*studio_tags:[^\n]*\n/m, "").trimEnd();
}

async function checkBrowser(root, origin, cdp, evaluate) {
  const visible = (text) => until(text, () => evaluate(label => document.body?.innerText.includes(label), text));
  const hidden = (text) => until(text + " to leave the page",
    () => evaluate(label => !document.body?.innerText.includes(label), text));
  const click = (text) => until("enabled " + text + " control", () => evaluate(label => {
    const el = [...document.querySelectorAll("button, a")].find(
      item => item.textContent.trim() === label || item.getAttribute("aria-label") === label);
    if (!el || el.disabled) return false;
    el.click();
    return true;
  }, text));
  const input = (selector, value) => until(selector, () => evaluate((query, text) => {
    const el = document.querySelector(query);
    if (!el || el.disabled) return false;
    el.focus();
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el, text);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
    return el.value === text;
  }, selector, value));
  const markdown = () => evaluate(query => document.querySelector(query)?.value, markdownSelector);
  const emptyTags = async () => {
    await until("empty studio_tags preserved in source", async () => /^[ \t]*studio_tags:\s*\[\s*\]/m.test(await markdown()));
    await visible("No tags");
  };
  const tagButton = (tag) => "Remove tag " + tag;
  const hasTag = (tag) => until("editable tag " + tag,
    () => evaluate(label => [...document.querySelectorAll("button")].some(
      button => button.getAttribute("aria-label") === label), tagButton(tag)));
  const hasOption = (tag, present = true) => until("option " + tag + " presence " + present,
    () => evaluate((label, expected) => [...document.querySelectorAll('[role="option"]')].some(
      option => option.textContent.trim() === label) === expected, tag, present));
  const key = async (value) => {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: value, code: value });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: value, code: value });
  };
  const edit = (title, id) => until("edit " + id, () => evaluate((name, roleId) => {
    const headings = [...document.querySelectorAll("h2, h3, h4, span, strong")];
    for (const heading of headings.filter(el => [name, roleId].includes(el.textContent.trim()))) {
      for (let row = heading.parentElement; row && row.tagName !== "SECTION"; row = row.parentElement) {
        const button = [...row.querySelectorAll("button")].find(el => el.textContent.trim() === "Edit");
        if (!button || button.disabled) continue;
        button.click();
        return true;
      }
    }
    return false;
  }, title, id));
  const goToRoles = (org) => cdp("Page.navigate", { url: origin + "/o/" + org + "/studio?tab=roles" });
  const liveFile = (org) => path.join(root, "orgs", org, "knowledge", primaryRole + ".md");
  const alphaSource = await readFile(liveFile("alpha"), "utf8");
  const betaSource = await readFile(liveFile("beta"), "utf8");

  await cdp("Emulation.setDeviceMetricsOverride", { width: 430, height: 900, deviceScaleFactor: 1, mobile: true });
  await cdp("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 1 });
  await goToRoles("alpha");
  await visible(originalTag);
  await input(searchSelector, "ALPHA INTAKE");
  await hidden(existingTag);
  await visible(originalTag);
  await input(searchSelector, "release coordinator");
  await visible(existingTag);
  await hidden(originalTag);
  await input(searchSelector, primaryRole);
  await visible(originalTag);
  await hidden(existingTag);
  await input(searchSelector, "");
  await click("+ New role");
  await until("starter role opened", async () => (await markdown())?.includes("id: role-custom"));
  await input(pickerSelector, "Starter tag");
  await key("ArrowDown");
  await key("Enter");
  await hasTag("Starter tag");
  assert.match(await markdown(), /studio_tags:.*Starter tag/);

  await edit("Blank slate", emptyRole);
  await until("role without tags opened", async () => (await markdown())?.includes("id: " + emptyRole));
  await visible("No tags");

  await edit("Release coordinator", donorRole);
  await hasTag(existingTag);
  await input(pickerSelector, "Straße");
  await key("Enter");
  await hasTag("Straße");
  assert.match(await markdown(), /\{id:.*studio_tags: \[Alpha review, Straße\], allowed_tags: &labels \[Alpha review\]\}/);
  await input(pickerSelector, "STRASSE");
  await hasOption("Tag already added");
  await hasOption("Add “STRASSE”", false);
  await key("Escape");
  await click("Cancel tag changes");
  await hasTag(existingTag);
  assert.doesNotMatch(await markdown(), /Straße/);

  await edit("Cross-team operator", primaryRole);
  await hasTag(originalTag);
  assert.equal((await markdown()).trimEnd(), alphaSource.trimEnd());
  await input(pickerSelector, "");
  await hasOption(existingTag);
  await hasOption(otherOrgTag, false);

  const option = await evaluate(label => {
    const element = [...document.querySelectorAll('[role="option"]')].find(item => item.textContent.trim() === label);
    element.scrollIntoView({ block: "center" });
    const rect = element.getBoundingClientRect();
    return { x: Math.round(rect.left + rect.width / 2), y: Math.round(rect.top + rect.height / 2) };
  }, existingTag);
  await cdp("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [option] });
  await cdp("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await hasTag(existingTag);

  await click(tagButton(originalTag));
  await click(tagButton(existingTag));
  await emptyTags();
  await click("Cancel tag changes");
  await hasTag(originalTag);
  assert.equal((await markdown()).trimEnd(), alphaSource.trimEnd());

  await input(pickerSelector, createdTag);
  await hasOption("Add “" + savedTag + "”");
  await key("ArrowDown");
  await key("Enter");
  await hasTag(savedTag);
  assert.equal(withoutStudioTags(await markdown()), alphaSource.trimEnd());
  await input(pickerSelector, "release READY");
  await hasOption("Tag already added");
  await hasOption("Add “release READY”", false);
  await key("Escape");
  await click("Clear tags");
  await emptyTags();
  await input(markdownSelector, (await markdown()).replace(/^([ \t]*)studio_tags:\s*\[\s*\]/m, "$1studio_tags: [" + yamlTag + "]"));
  await hasTag(yamlTag);

  await click("Preview Dry-Run");
  await visible("Newly passing checks");
  await click("Stage Proposal");
  await visible("This is a staged proposal");
  assert.equal(await readFile(liveFile("alpha"), "utf8"), alphaSource);
  await click("Promote to Live");
  await visible("Promoted " + primaryRole + " to live knowledge.");
  const promoted = await readFile(liveFile("alpha"), "utf8");
  assert.equal(withoutStudioTags(promoted), alphaSource.trimEnd());
  assert.match(promoted, new RegExp(yamlTag));

  await goToRoles("alpha");
  await input(searchSelector, yamlTag.toLowerCase());
  await visible(yamlTag);
  await hidden(originalTag);
  await hidden(existingTag);
  await edit("Cross-team operator", primaryRole);
  await hasTag(yamlTag);
  await input(pickerSelector, blockerTag);
  await key("ArrowDown");
  await key("Enter");
  await hasTag(blockerTag);

  const directory = path.join(root, "orgs", "alpha", "data", "role-sessions");
  await mkdir(directory, { recursive: true });
  await writeFile(path.join(directory, blockerSession + ".json"), JSON.stringify({
    session_id: blockerSession, org_id: "alpha", role_id: primaryRole, workflow_id: "legacy",
    completed: false, updated_at: new Date().toISOString(),
  }));
  await click("Stage Proposal");
  await visible("This session has the changed role in its assignment.");
  const blocked = await evaluate(() => [...document.querySelectorAll("button")]
    .find(el => el.textContent.trim() === "Promote to Live")?.disabled);
  assert.equal(blocked, true);
  await click("Keep draft");
  await hidden("This session has the changed role in its assignment.");
  assert.equal(await readFile(liveFile("alpha"), "utf8"), promoted);

  await input('select[aria-label="Organization"]', "beta");
  await until("beta organization selected", () => evaluate(() => location.pathname === "/o/beta/studio"));
  await goToRoles("beta");
  await visible(otherOrgTag);
  await hidden(yamlTag);
  await hidden(blockerTag);
  await input(searchSelector, yamlTag);
  await hidden(otherOrgTag);
  await input(searchSelector, "beta");
  await visible(otherOrgTag);
  await edit("Cross-team operator", primaryRole);
  await hasTag(otherOrgTag);
  await input(pickerSelector, "");
  await hasOption(existingTag, false);
  await hasOption(originalTag, false);
  assert.equal(await readFile(liveFile("beta"), "utf8"), betaSource);

  await cdp("Page.navigate", { url: origin + "/o/alpha/studio?tab=proposals" });
  await visible("Edit role " + primaryRole);
  const staged = await evaluate(() => [...document.querySelectorAll("tbody tr")]
    .some(row => row.innerText.includes("Edit role role-tag-smoke") && /\bstaged\b/i.test(row.innerText)));
  assert.equal(staged, true, "The blocked proposal survives dismissal, organization switch, and reload");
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
    plugins: [catalogPlugin(worker), authoringPlugin(root)],
    server: { host, port: 0, strictPort: true, ws: false, fs: { allow: [client] } },
  });
  await server.listen(0);
  const { port } = server.httpServer.address();
  assert.notEqual(port, 5173);
  const origin = "http://" + host + ":" + port;
  await withBrowser(root, (cdp, evaluate) => checkBrowser(root, origin, cdp, evaluate));
  console.log("Studio role tag browser smoke passed in two disposable organizations.");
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
