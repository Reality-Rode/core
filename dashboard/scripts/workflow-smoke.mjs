import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { request as sendHttpRequest } from "node:http";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import react from "@vitejs/plugin-react";
import { createServer } from "vite";

const dashboard = fileURLToPath(new URL("../", import.meta.url));
const repo = path.resolve(dashboard, "..");
const host = "127.0.0.1";
const workflow = "workflow-smoke";
const task = { workflow_id: workflow, task: "Implement the smoke fixture" };
const organizations = ["alpha", "beta"].map((id) => ({ id, name: id }));
const policyDocument = (id, type) => ({ id, type, source: "smoke", owner: "smoke", confidence: 1, effective_from: "2025-01-01" });

async function fixture(root) {
  // Copies keep organization discovery, subprocess data and provider injection in the same disposable checkout.
  for (const name of await readdir(path.join(repo, "packages"))) {
    const source = path.join("packages", name, "src");
    try {
      await cp(path.join(repo, source), path.join(root, source), { recursive: true });
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
  }
  await cp(path.join(repo, "pyproject.toml"), path.join(root, "pyproject.toml"));
  const plugin = path.join(root, "dashboard", "server", "authoringPlugin.ts");
  await mkdir(path.dirname(plugin), { recursive: true });
  await cp(path.join(dashboard, "server", "authoringPlugin.ts"), plugin);
  await cp(path.join(repo, "packages", "pipeline", "tests", "test_workflow_provider_api.py"),
    path.join(root, "studio_fixture.py"));
  await writeFile(path.join(root, "sitecustomize.py"), `
import json
import os
try:
    from pipeline import codex_provider

    def refuse_live_transport(*args, **kwargs):
        raise AssertionError("The smoke fixture cannot open a live Codex transport")

    codex_provider.StdioTransport.__init__ = refuse_live_transport
    from studio_fixture import FakeConnection, document

    class OfflineConnection(FakeConnection):
        def wait_login(self, *, timeout_seconds):
            self.signed_in = True
            return super().wait_login(timeout_seconds=timeout_seconds)

        def run_turn(self, *, task_input, validate_result, **kwargs):
            inputs = json.loads(task_input)
            if "proposal" not in inputs:
                return super().run_turn(task_input=task_input, validate_result=validate_result, **kwargs)
            assert self.passed
            proposal = inputs["proposal"]
            markdown = document({"id": proposal["target_id"], "type": proposal["kind"]})
            return {"result": validate_result({"artifact_markdown": markdown + "\\n" + inputs["feedback"],
                                              "summary": "Refined offline fixture"}),
                    "usage": {"status": "unavailable"}}

    codex_provider.CodexProvider = OfflineConnection
except Exception:
    os._exit(88)
`);
  // Import only after the disposable checkout exists so the plugin derives its root from that checkout.
  const { default: authoringPlugin } = await import(pathToFileURL(plugin).href);
  for (const { id } of organizations) {
    const organization = path.join(root, "orgs", id);
    const knowledge = path.join(organization, "knowledge");
    await mkdir(path.join(knowledge, "workflows"), { recursive: true });
    await writeFile(path.join(organization, "org.yaml"), `id: ${id}\nname: ${id}\nactive_roles: [role-smoke]\n`);
    const doc = (data) => `---\n${JSON.stringify(data)}\n---\nSynthetic smoke fixture.\n`;
    await writeFile(path.join(knowledge, "role-smoke.md"), doc(policyDocument("role-smoke", "role")));
    await writeFile(path.join(knowledge, "policy-smoke.md"), doc(policyDocument("policy-smoke", "policy")));
    const step = (step_id) => ({
      step_id, role_id: "role-smoke", required_policy_ids: ["policy-smoke"], exclusive_paths: [],
      output_contract: "report", required_checks: ["artifact-nonempty"], attempt_limit: 2,
    });
    await writeFile(path.join(knowledge, "workflows", `${workflow}.md`), doc({
      ...policyDocument(workflow, "workflow"), schema_version: 2, steps: [step("test"), step("review")],
      communication: { default: "deny", edges: [
        { from_step_id: "test", to_step_id: "review", kinds: ["question"], max_rounds: 2, max_body_bytes: 512 },
      ] },
      budgets: { max_corrective_retries_per_edge: 2, max_rejection_events: 4, max_transport_retries: 2 },
      completion: { hook_id: "none", require_all_steps_accepted: true },
    }));
  }
  return authoringPlugin();
}

const syntheticDashboardData = {
  name: "rr-workflow-smoke-data",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      const { pathname } = new URL(req.url, `http://${host}`);
      const data = pathname === "/api/orgs" ? organizations :
        pathname.endsWith("/knowledge.json") ? [] :
          pathname.endsWith("/workflow.json") ? { workflows: [{ id: workflow }] } : undefined;
      if (data === undefined) return next();
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify(data));
    });
  },
};

async function httpChecks(origin) {
  const page = await fetch(`${origin}/o/alpha/studio`);
  assert.equal(page.status, 200);
  const session = (await page.text()).match(/name="rr-author-token" content="([a-f0-9]+)"/)?.[1];
  assert.ok(session, "The local Studio page supplies a fresh authoring session");
  async function request(org, command, { body, status = 200, headers = {} } = {}) {
    const response = await fetch(`${origin}/api/orgs/${org}/author/${command}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { Authorization: `Bearer ${session}`, Origin: origin, "Content-Type": "application/json", ...headers },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(20_000),
    });
    const result = await response.json();
    assert.equal(response.status, status, `${command} returned ${result.error ?? "an unexpected status"}`);
    assert.equal(result.ok, status === 200, `${command} response outcome`);
    return result;
  }

  const start = { body: task };
  await request("alpha", "workflow/start", { ...start, status: 401, headers: { Authorization: "" } });
  await request("alpha", "workflow/start", { ...start, status: 401, headers: { Authorization: "Bearer invalid" } });
  await request("alpha", "workflow/start", { ...start, status: 403, headers: { Origin: "https://external.invalid" } });
  await request("alpha", "workflow/start", { ...start, status: 403, headers: { "X-Forwarded-For": host } });
  // Fetch owns the Host header. Use the HTTP client to exercise the server's host check.
  const externalHost = sendHttpRequest(`${origin}/api/author/workflow/start`, {
    method: "POST", headers: { Host: "external.invalid", Authorization: `Bearer ${session}` },
    signal: AbortSignal.timeout(5000),
  });
  externalHost.end(JSON.stringify(task));
  const [forbidden] = await once(externalHost, "response");
  forbidden.resume();
  assert.equal(forbidden.statusCode, 403);
  await request("missing", "workflow/start", { ...start, status: 404 });
  process.env.RR_DASHBOARD_HOST = "0.0.0.0";
  try {
    await request("alpha", "workflow/start", { ...start, status: 403 });
  } finally {
    process.env.RR_DASHBOARD_HOST = host;
  }

  const { preview } = await request("alpha", "workflow/preview", start);
  assert.deepEqual(preview.workflow.steps.map((step) => step.step_id), ["test", "review"]);
  const { run } = await request("alpha", "workflow/start", start);
  const runQuery = `workflow/run?id=${encodeURIComponent(run.run_id)}`;
  assert.equal((await request("beta", runQuery, { status: 400 })).error, "REFUSE_RUN");
  const dispatch = { id: run.run_id, expected_version: run.version };
  await request("alpha", "workflow/dispatch", { body: dispatch, status: 400 });
  await request("alpha", "workflow/dispatch", { body: { ...dispatch, provider: "codex-local" }, status: 400 });
  assert.equal((await request("alpha", runQuery)).run.version, run.version);
  const mock = await request("alpha", "workflow/dispatch", { body: { ...dispatch, provider: "mock" } });
  assert.equal(mock.dispatch.assignment.provider.transport_kind, "mock");
  assert.equal(mock.dispatch.assignment.step_id, "test");

  const { draft } = await request("alpha", "draft", { body: {
    provider: "mock", kind: "policy", target_id: "policy-offline", prompt: "Draft an offline fixture",
  } });
  assert.equal(draft.provider, "mock");
  const { draft: refined } = await request("alpha", "refine", { body: {
    provider: "mock", proposal: draft, feedback: "Add a fixture check",
  } });
  assert.match(refined.artifact_markdown, /Add a fixture check/);
  await request("alpha", "doc?kind=policy&id=policy-offline", { status: 400 });
  return request;
}

async function until(label, read) {
  const deadline = Date.now() + 20_000;
  do {
    const result = await read();
    if (result) return result;
    await sleep(100);
  } while (Date.now() < deadline);
  assert.fail(`Timed out waiting for ${label}`);
}

async function browserChecks(root, origin, request) {
  const executable = process.env.RR_SMOKE_BROWSER || (process.platform === "win32"
    ? "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
    : process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "chromium");
  const profile = path.join(root, "browser");
  const studioUrl = `${origin}/o/alpha/studio?tab=workflows`;
  const browser = spawn(executable, [
    "--headless", "--no-first-run", "--disable-background-networking", `--user-data-dir=${profile}`,
    "--remote-debugging-port=0", `--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE ${host}`,
    studioUrl,
  ], { stdio: "ignore", windowsHide: true });
  let exitError;
  const closed = once(browser, "close").catch((error) => { exitError = error; });
  let socket;
  try {
    const port = await until("Chromium DevTools (set RR_SMOKE_BROWSER to override the browser executable)", async () => {
      if (exitError) throw exitError;
      if (browser.exitCode !== null) throw new Error(`Headless browser exited (${browser.exitCode})`);
      try {
        return (await readFile(path.join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0];
      } catch (error) {
        if (error.code !== "ENOENT") throw error;
      }
    });
    const studioTab = await until("Studio DevTools target", async () => {
      const response = await fetch(`http://${host}:${port}/json/list`, { signal: AbortSignal.timeout(5000) });
      return (await response.json()).find((tab) => tab.type === "page" && tab.url === studioUrl);
    });
    socket = new WebSocket(studioTab.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, { once: true });
      socket.addEventListener("error", reject, { once: true });
    });
    let next = 0;
    async function cdp(method, params) {
      const id = ++next;
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => finish(reject, new Error(`DevTools timed out: ${method}`)), 15_000);
        const finish = (callback, value) => {
          clearTimeout(timer);
          socket.removeEventListener("message", receive);
          callback(value);
        };
        const receive = ({ data }) => {
          const message = JSON.parse(data);
          if (message.id !== id) return;
          if (message.error) finish(reject, new Error(message.error.message));
          else finish(resolve, message.result);
        };
        socket.addEventListener("message", receive);
        socket.send(JSON.stringify({ id, method, params }));
      });
    }
    async function evaluate(fn, ...args) {
      const response = await cdp("Runtime.evaluate", {
        expression: `(${fn})(...${JSON.stringify(args)})`, returnByValue: true,
      });
      assert.ok(!response.exceptionDetails, "Studio DOM action raised an exception");
      return response.result.value;
    }
    const visible = (text) => until(text, () => evaluate((value) => document.body?.innerText.includes(value), text));
    const click = (label) => until(`enabled ${label} button`, () => evaluate((name) => {
      const button = [...document.querySelectorAll("button")].find((el) => el.textContent.trim() === name);
      if (!button || button.disabled) return false;
      button.click();
      return true;
    }, label));
    const input = (selector, value) => until(selector, () => evaluate((query, text) => {
      const el = document.querySelector(query);
      if (!el || el.disabled) return false;
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el, text);
      el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
      return el.value === text;
    }, selector, value));

    await visible("Plan a workflow run");
    await input("#workflow-setup ~ form textarea", task.task);
    await input("#workflow-setup ~ form select", workflow);
    await click("Preview workflow");
    for (const text of ["policy-smoke", "Rejection returns to", "test → review", "2 corrective retries"]) {
      await visible(text);
    }
    await click("Start workflow");
    await visible("Started run");

    await input('section[aria-labelledby="codex-setup"] input', "smoke-model");
    await click("Save model");
    await click("Connect Codex");
    await visible("Open ChatGPT sign-in");
    await click("Cancel sign-in");
    await click("Connect Codex");
    await click("Check sign-in");
    await click("Run live probe");
    await visible("Probe usage is unavailable.");
    assert.equal((await request("alpha", "provider/status")).states.execution_permitted, true);

    await click("Draft with Agent");
    await input('select:has(option[value="codex-local"])', "codex-local");
    await input('select:has(option[value="policy"][value]:not(:disabled))', "policy");
    await input('input[placeholder="e.g. policy-audit-log"]', "policy-studio-smoke");
    await input('textarea[placeholder^="e.g. Require all API routes"]', "Draft a synthetic policy");
    await click("Generate Draft");
    await visible("Drafted policy-studio-smoke via codex-local");
    await click("Preview Dry-Run");
    await visible("Dry-Run Impact");
    await visible("+Synthetic test content.");
    await click("Stage Proposal");
    await visible("Staged proposal");
    await input('select[aria-label="Refinement provider"]', "codex-local");
    await input('textarea[placeholder="Describe refinements for the agent..."]', "Keep the smoke fixture isolated");
    await click("Refine & Re-stage");
    await visible("Refined and re-staged");
    const staged = (await request("alpha", "proposals?status=staged")).proposals;
    assert.equal(staged.length, 1);
    const detail = await request("alpha", `proposals?id=${staged[0].id}&preview=1`);
    assert.match(detail.artifact_markdown, /Keep the smoke fixture isolated/);
    await request("alpha", "doc?kind=policy&id=policy-studio-smoke", { status: 400 });

    await input('select[aria-label="Organization"]', "beta");
    await until("Studio in the second organization", () => evaluate(() => location.pathname === "/o/beta/studio"));
    await until("provider status in the second organization", () => evaluate(() => {
      const section = document.querySelector('section[aria-labelledby="codex-setup"]');
      return [...(section?.querySelectorAll("button") ?? [])].some(
        (button) => button.textContent.trim() === "Connect Codex" && !button.disabled,
      );
    }));
    assert.equal((await request("beta", "provider/status")).model, "");
    assert.deepEqual((await request("beta", "proposals?status=staged")).proposals, []);
    assert.equal(await evaluate(() => document.querySelector('section[aria-labelledby="codex-setup"] input').value), "");
  } finally {
    socket?.close();
    if (browser.exitCode === null) browser.kill();
    await Promise.race([closed, sleep(3000, undefined, { ref: false })]);
  }
}

const fixtureParent = path.dirname(repo);
const fixturePrefix = ".rr-workflow-smoke-";
const root = await mkdtemp(path.join(fixtureParent, fixturePrefix));
let server;
const env = { ...process.env };
try {
  process.env.RR_DASHBOARD_HOST = host;
  process.env.PYTHONPATH = root;
  process.env.RR_DRAFTER_CONFIG = path.join(root, "drafter.json");
  await writeFile(process.env.RR_DRAFTER_CONFIG, "{}");
  server = await createServer({
    configFile: false, root: dashboard, publicDir: false, cacheDir: path.join(root, "vite-cache"),
    resolve: { alias: { "@": path.join(dashboard, "src") } },
    plugins: [react(), syntheticDashboardData, await fixture(root)],
    server: { host, port: 0, strictPort: true, ws: false, fs: { allow: [dashboard, root] } },
  });
  await server.listen(0);
  const { port } = server.httpServer.address();
  assert.notEqual(port, 5173);
  const origin = `http://${host}:${port}`;
  const request = await httpChecks(origin);
  console.log("Managed workflow HTTP checks passed");
  await browserChecks(root, origin, request);
  console.log("Studio workflow browser checks passed with a synthetic provider");
} finally {
  await server?.close();
  for (const key of ["RR_DASHBOARD_HOST", "PYTHONPATH", "RR_DRAFTER_CONFIG"]) {
    if (env[key] === undefined) delete process.env[key];
    else process.env[key] = env[key];
  }
  assert.equal(path.dirname(path.resolve(root)), fixtureParent);
  assert.ok(path.basename(root).startsWith(fixturePrefix));
  await rm(root, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
}
