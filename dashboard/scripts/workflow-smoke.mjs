import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { once } from "node:events";
import { cp, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { request as sendHttpRequest } from "node:http";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { build, createServer } from "vite";

const dashboard = fileURLToPath(new URL("../", import.meta.url));
const repo = path.resolve(dashboard, "..");
const host = "127.0.0.1";
const workflow = "workflow-smoke";
const workflowDraft = "workflow-studio-smoke";
const task = { workflow_id: workflow, task: "Implement the smoke fixture" };
const organizations = ["alpha", "beta"].map((id) => ({ id, name: id }));
const policyDocument = (id, type) => ({ id, type, source: "smoke", owner: "smoke", confidence: 1, effective_from: "2025-01-01" });
const sharedPolicies = ["policy-destructive-ops", "policy-secrets"];

async function configureMockAccess(root) {
  const token = randomBytes(32).toString("hex");
  const accessFile = path.join(root, "workflow-access.json");
  const verifier = createHash("sha256").update(token).digest("hex");
  await writeFile(accessFile, JSON.stringify({
    version: 1,
    organizations: organizations.map(({ id }) => ({
      organization_id: id, repository_id: root, enabled: true, allow_mock: id === "alpha",
      operator_token_sha256: verifier, expires_at: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
    })),
  }), { mode: 0o600 });
  process.env.RR_STUDIO_FIXTURE_ACCESS_FILE = accessFile;
  process.env.RR_WORKFLOW_OPERATOR_TOKEN = token;
}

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
  await cp(path.join(repo, "shared", "policies"), path.join(root, "shared", "policies"), { recursive: true });
  const plugin = path.join(root, "dashboard", "server", "authoringPlugin.ts");
  await mkdir(path.dirname(plugin), { recursive: true });
  await cp(path.join(dashboard, "server", "authoringPlugin.ts"), plugin);
  await cp(path.join(dashboard, "server", "studioJobs.ts"), path.join(path.dirname(plugin), "studioJobs.ts"));
  await cp(path.join(repo, "packages", "pipeline", "tests", "test_workflow_provider_api.py"),
    path.join(root, "studio_fixture.py"));
  await writeFile(path.join(root, "sitecustomize.py"), `
import json
import os
from pathlib import Path
try:
    from pipeline import codex_provider, workflow_access

    workflow_access._access_path = lambda: Path(os.environ["RR_STUDIO_FIXTURE_ACCESS_FILE"])

    def refuse_live_transport(*args, **kwargs):
        raise AssertionError("The smoke fixture cannot open a live Codex transport")

    codex_provider.StdioTransport.__init__ = refuse_live_transport
    from studio_fixture import FakeConnection, document

    class OfflineConnection(FakeConnection):
        listed_models = ("smoke-model", "smoke-api-model")

        def wait_login(self, *, timeout_seconds):
            self.signed_in = True
            return super().wait_login(timeout_seconds=timeout_seconds)

        def run_turn(self, *, task_input, validate_result, **kwargs):
            inputs = json.loads(task_input)
            if inputs.get("prompt") == "Recover this synthetic policy":
                # Make the page's initial provider status read race the active job.
                import time
                time.sleep(5)
            if inputs.get("kind") == "workflow":
                assert self.passed
                assert set(kwargs["output_schema"]["required"]) == {"steps", "channels", "guidance", "summary"}
                fields = {
                    "steps": [{"step_id": step, "role_id": "role-smoke", "output_contract": "report",
                               "required_policy_ids": ["policy-smoke"]} for step in ("test", "review")],
                    "channels": [{"senders": ["test"], "recipients": ["review"], "kinds": ["question"]}],
                    "summary": "Drafted an offline workflow fixture", "guidance": "Check the synthetic role."
                }
                if inputs["prompt"] == "Use an unavailable role":
                    fields["steps"][0]["role_id"] = "role-missing"
                return {"result": validate_result(fields), "usage": {"status": "unavailable"}}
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
    for (const policyId of sharedPolicies) {
      await cp(path.join(root, "shared", "policies", policyId, "1.0.0.md"), path.join(knowledge, `${policyId}.md`));
    }
    const doc = (data) => `---\n${JSON.stringify(data)}\n---\nSynthetic smoke fixture.\n`;
    await writeFile(path.join(knowledge, "role-smoke.md"), doc(policyDocument("role-smoke", "role")));
    await writeFile(path.join(knowledge, "policy-smoke.md"), doc(policyDocument("policy-smoke", "policy")));
    const step = (step_id) => ({
      step_id, role_id: "role-smoke", required_policy_ids: ["policy-smoke"], exclusive_paths: [],
      output_contract: "report", required_checks: ["artifact-nonempty"], attempt_limit: 2,
    });
    const definition = {
      ...policyDocument(workflow, "workflow"), schema_version: 2, steps: [step("test"), step("review")],
      communication: { default: "deny", edges: [
        { from_step_id: "test", to_step_id: "review", kinds: ["question"], max_rounds: 2, max_body_bytes: 512 },
      ] },
      budgets: { max_corrective_retries_per_edge: 2, max_rejection_events: 4, max_transport_retries: 2 },
      completion: { hook_id: "none", require_all_steps_accepted: true },
    };
    await writeFile(path.join(knowledge, "workflows", `${workflow}.md`), doc(definition));
  }
  return authoringPlugin();
}

const smokeTeam = { id: "delivery", name: "Delivery", workflow_ids: [workflow], role_ids: ["role-smoke"] };
const historySteps = ["scene-lead", "producer", "game-designer", "gameplay-engineer", "ui-artist",
  "qa-tester", "security-reviewer", "reviewer"].map((role, i) => ({
  step_id: "step-" + i, role_id: "role-" + role, status: i < 2 ? "done" : i === 2 ? "current" : "pending",
}));
const historyRun = {
  run_id: "history-demo", organization_id: "alpha", team_id: smokeTeam.id, workflow_id: "scene-review",
  revision: 1, status: "ready", active_step_id: "step-2", pending_checks: [], steps: historySteps,
  attempts: historySteps.slice(0, 2).map(step => ({
    ...step, attempt: 1, revision: 1, status: "accepted", predecessor_submission_ids: [],
    provider_method: "mock", usage_status: "unavailable",
  })),
};
const historyTeam = {
  ...smokeTeam, workflow_ids: [historyRun.workflow_id], role_ids: historySteps.map(step => step.role_id),
};
const historyMap = {
  roles: historyTeam.role_ids.map(id => ({ id, policies: [], forbidden: [], responsibility: "", output: "" })),
  policies: [],
  workflows: [{
    id: historyRun.workflow_id, returns: [], communication: [], recovery: "", completion: "", guidance: "", monitor: "",
    steps: historySteps.map(step => ({
      id: step.step_id, role: step.role_id, policies: [], checks: [], output: "report", attempts: 2,
    })),
  }],
};
let showHistory = false;
const syntheticDashboardData = {
  name: "rr-workflow-smoke-data",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      const { pathname } = new URL(req.url, `http://${host}`);
      const data = pathname === "/api/orgs" ? organizations :
        pathname.endsWith("/knowledge.json") ? [
          policyDocument("role-smoke", "role"), policyDocument("policy-smoke", "policy"),
        ] :
          pathname.endsWith("/workflow.json") ? {
            ok: true, workflows: [{ id: workflow }],
            ...(pathname.includes("/orgs/alpha/") && {
              teams: [showHistory ? historyTeam : smokeTeam], workflow_assignment_team_ids: [smokeTeam.id],
              ...(showHistory && { managed_runs: [historyRun], team_maps: { current: historyMap } }),
            }),
          } : undefined;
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
    if (command === "jobs/status" && response.status === 202 && status === 200) {
      assert.deepEqual(result, { ok: true, pending: true });
      return result;
    }
    assert.equal(response.status, status, `${command} returned ${result.error ?? "an unexpected status"}`);
    assert.equal(result.ok, status === 200 || status === 202, `${command} response outcome`);
    return result;
  }

  const id = randomUUID();
  const body = { provider: "mock", kind: "policy", target_id: "policy-async", prompt: "Make a smoke policy" };
  const headers = { "X-Studio-Job": id };
  const ticket = { body: { id, command: "draft" } };
  await request("alpha", "draft", { body, headers, status: 202 });
  await request("alpha", "jobs/status", { ...ticket, headers: { Authorization: "" }, status: 401 });
  await request("beta", "jobs/status", { ...ticket, status: 404 });
  await request("alpha", "draft", { body: { ...body, prompt: "Conflicting request" }, headers, status: 409 });
  const result = await until("background mock result", async () => {
    const reply = await request("alpha", "jobs/status", ticket);
    return reply.pending ? undefined : reply;
  });
  assert.equal(result.draft.target_id, body.target_id);
  assert.deepEqual(await request("alpha", "draft", { body, headers }), result);

  await request("alpha", "create-team", { body: smokeTeam });
  const assignment = { body: { team_id: smokeTeam.id, workflow_id: workflowDraft } };
  await request("alpha", "add-team-workflow", { ...assignment, status: 401, headers: { Authorization: "" } });
  await request("alpha", "add-team-workflow", { ...assignment, status: 400 });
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

  const demoRequest = { body: {} };
  await request("alpha", "workflow/demo", { ...demoRequest, status: 401, headers: { Authorization: "" } });
  await request("alpha", "workflow/demo", { body: { provider: "codex-local" }, status: 400 });
  assert.equal((await request("beta", "workflow/demo", { ...demoRequest, status: 400 })).error, "REFUSE_ROLLOUT");
  const { demo } = await request("alpha", "workflow/demo", demoRequest);
  assert.notEqual(demo.linear.run_id, demo.collaborative.run_id);
  assert.deepEqual(demo.linear.events.map(({ kind }) => kind),
    ["accepted", "accepted", "rejected", "retry", "accepted", "accepted", "completed"]);
  assert.deepEqual(demo.collaborative.events.map(({ kind }) => kind),
    ["accepted", "question", "answer", "accepted", "rejected", "retry", "accepted", "accepted", "completed"]);
  for (const scenario of [demo.linear, demo.collaborative]) {
    assert.equal(scenario.status, "complete");
    const [implementation, initialTest, correctedTest, review] = scenario.events.filter(({ kind }) => kind === "accepted");
    assert.deepEqual([implementation, initialTest, correctedTest, review].map(({ step_id, attempt }) => [step_id, attempt]),
      [["implement", 1], ["test", 1], ["test", 2], ["review", 2]]);
    assert.deepEqual(scenario.events.find(({ kind }) => kind === "rejected"),
      { kind: "rejected", step_id: "review", target_step_id: "test", submission_id: initialTest.submission_id });
    assert.deepEqual(scenario.events.find(({ kind }) => kind === "retry"), { kind: "retry", step_id: "test", attempt: 2 });
    assert.notEqual(correctedTest.submission_id, initialTest.submission_id);
    assert.equal((await request("alpha", `workflow/run?id=${encodeURIComponent(scenario.run_id)}`, { status: 400 })).error, "REFUSE_RUN");
  }
  const [, question, answer] = demo.collaborative.events;
  assert.deepEqual([question.from_step_id, question.to_step_id, answer.from_step_id, answer.to_step_id],
    ["test", "review", "review", "test"]);
  assert.equal(question.correlation_id, answer.correlation_id);
  assert.doesNotMatch(JSON.stringify(demo), /"(session_id|assignment_id|repository_id|provider)"\s*:/);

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

async function workflowApprovalChecks(request) {
  const target_id = "workflow-api-smoke";
  await request("alpha", "provider/login/start", { body: {} });
  const signedIn = await request("alpha", "provider/login/poll", { body: {} });
  assert.deepEqual(signedIn.available_models, ["smoke-model", "smoke-api-model"]);
  assert.equal((await request("alpha", "provider/configure", { body: { model: "unlisted-model" }, status: 400 })).error, "REFUSE_MODEL");
  await request("alpha", "provider/configure", { body: { model: "smoke-api-model" } });
  await request("alpha", "provider/test", { body: {} });
  const { draft } = await request("alpha", "draft", { body: {
    provider: "codex-local", kind: "workflow", target_id, prompt: "Draft a managed workflow for the smoke fixture",
  } });
  const proposal = { kind: draft.kind, target_id: draft.target_id, artifact_markdown: draft.artifact_markdown };
  const workflowRequest = { body: { task: task.task, workflow_id: target_id } };
  const preview = await request("alpha", "preview", { body: proposal });
  assert.deepEqual(preview.workflow.steps.map(({ step_id }) => step_id), ["test", "review"]);
  const { proposal: staged } = await request("alpha", "stage", { body: proposal });
  assert.equal(staged.status, "staged");
  await request("alpha", "workflow/start", { ...workflowRequest, status: 400 });
  await request("alpha", "promote", { body: { id: staged.id } });
  const { run } = await request("alpha", "workflow/start", workflowRequest);
  assert.equal(run.workflow_id, target_id);
  await request("beta", "workflow/preview", { ...workflowRequest, status: 400 });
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
    "--headless", "--no-first-run", "--disable-background-networking", "--disable-gpu", "--no-proxy-server",
    `--user-data-dir=${profile}`,
    "--remote-debugging-port=0", `--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE ${host}`,
    "about:blank",
  ], { stdio: "ignore", windowsHide: true,
    env: { ...process.env, RR_WORKFLOW_OPERATOR_TOKEN: "", RR_STUDIO_FIXTURE_ACCESS_FILE: "" } });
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
        // Chromium briefly holds this file exclusively during Windows startup.
        if (error.code !== "ENOENT" && error.code !== "EBUSY") throw error;
      }
    });
    const studioTab = await until("Studio DevTools target", async () => {
      const response = await fetch(`http://${host}:${port}/json/list`, { signal: AbortSignal.timeout(5000) });
      return (await response.json()).find((tab) => tab.type === "page" && tab.url === "about:blank");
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
        const disconnected = () => finish(reject, new Error(`DevTools disconnected: ${method}`));
        const finish = (callback, value) => {
          clearTimeout(timer);
          socket.removeEventListener("message", receive);
          socket.removeEventListener("close", disconnected);
          callback(value);
        };
        const receive = ({ data }) => {
          const message = JSON.parse(data);
          if (message.id !== id) return;
          if (message.error) finish(reject, new Error(message.error.message));
          else finish(resolve, message.result);
        };
        socket.addEventListener("message", receive);
        socket.addEventListener("close", disconnected);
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
    const pageErrors = [];
    const requests = new Map();
    let acceptedDrafts = 0;
    socket.addEventListener("message", ({ data }) => {
      const { method, params } = JSON.parse(data);
      if (method === "Runtime.exceptionThrown") {
        pageErrors.push(params.exceptionDetails.exception?.description ?? params.exceptionDetails.text);
      }
      if (method === "Network.requestWillBeSent") {
        requests.set(params.requestId, new URL(params.request.url).pathname);
      }
      if (method === "Network.loadingFailed" && !params.canceled) {
        pageErrors.push(`${requests.get(params.requestId)} · ${params.errorText}`);
      }
      if (method === "Network.responseReceived" && params.response.status === 202 &&
          requests.get(params.requestId)?.endsWith("/author/draft")) acceptedDrafts++;
      if (method === "Network.responseReceived" && params.response.status >= 400) {
        pageErrors.push(`${requests.get(params.requestId)} · HTTP ${params.response.status}`);
      }
    });
    await cdp("Runtime.enable", {});
    await cdp("Network.enable", {});
    await cdp("Page.navigate", { url: studioUrl });
    const visible = (text) => until(text, () => evaluate((value) => document.body?.innerText.includes(value), text));
    const click = (label) => until(`enabled ${label} button`, () => evaluate((name) => {
      const button = [...document.querySelectorAll("button")]
        .find((el) => el.textContent.trim() === name || el.getAttribute("aria-label") === name);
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

    try {
      await visible("Plan a workflow run");
    } catch (error) {
      const pageText = await evaluate(() => document.body?.innerText).catch(() => "");
      throw new Error(`Studio did not start. ${pageErrors.join("\n")} ${pageText || ""}`, { cause: error });
    }
    await input("#workflow-setup ~ form textarea", task.task);
    await input("#workflow-setup ~ form select", workflow);
    await click("Preview workflow");
    for (const text of ["policy-smoke", "Rejection returns to", "test → review", "2 corrective retries"]) {
      await visible(text);
    }
    await click("Start workflow");
    await visible("Started run");
    await click("Run mock workflow demo");
    await visible("Mock workflow completed");
    for (const text of [
      "Linear trace", "Collaborative trace",
      "Question from test to review", "Answer from review to test",
      "review rejected submission test-1 and returned it to test", "test retried on attempt 2",
      "review accepted submission review-2 on attempt 2",
    ]) {
      await visible(text);
    }

    await click("Connect Codex");
    await visible("Open ChatGPT sign-in");
    await click("Cancel sign-in");
    await click("Connect Codex");
    await click("Check sign-in");
    await click("Draft with Agent");
    await input('select:has(option[value="codex-local"])', "codex-local");
    await input('select:has(option[value="smoke-model"])', "smoke-model");
    await click("Save model");
    await click("Run live probe");
    await visible("Probe usage is unavailable.");
    const provider = await request("alpha", "provider/status");
    assert.equal(provider.states.execution_permitted, true);
    assert.equal(provider.model, "smoke-model");

    // Reload after the initial acknowledgement, before polling the result.
    await input('select:has(option[value="policy"][value]:not(:disabled))', "policy");
    await input('input[placeholder="e.g. policy-audit-log"]', "policy-reload-smoke");
    await input('textarea[placeholder^="e.g. Require all API routes"]', "Recover this synthetic policy");
    await click("Generate Draft");
    await until("accepted draft", () => acceptedDrafts === 1);
    await cdp("Page.reload", {});
    await visible("Recovered draft policy-reload-smoke");
    assert.equal(acceptedDrafts, 1);

    await click("Draft with Agent");
    await input('select:has(option[value="codex-local"]:not(:disabled))', "codex-local");

    await input('select:has(option[value="policy"][value]:not(:disabled))', "policy");
    await input('input[placeholder="e.g. policy-audit-log"]', "policy-studio-smoke");
    await input('textarea[placeholder^="e.g. Require all API routes"]', "Draft a synthetic policy");
    await click("Generate Draft");
    await visible("Generating your draft");
    assert.ok(await evaluate(() => document.querySelector('textarea[placeholder^="e.g. Require all API routes"]').matches(":disabled")));
    await visible("Drafted policy-studio-smoke via codex-local");
    await click("Start shadowing");
    await input("dialog.shadow-interview input", "A customer requests a refund after the deadline");
    await click("Start on this device");
    await visible("Preparing scenarios");
    assert.ok(await evaluate(() => document.querySelector("dialog.shadow-interview input").matches(":disabled")));
    await visible("Skip");
    await click("Close Shadowing");
    await click("Preview Dry-Run");
    await visible("Newly passing checks");
    await evaluate(() => [...document.querySelectorAll("summary")]
      .find(item => item.textContent.trim() === "Technical diff and source")?.click());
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

    await click("Close drawer");
    await click("Draft with Agent");
    await input('select:has(option[value="workflow"])', "workflow");
    await input('input[placeholder="e.g. policy-audit-log"]', workflowDraft);
    const proposedTask = { body: { task: task.task, workflow_id: workflowDraft } };
    const promptSelector = 'textarea[placeholder^="e.g. Require all API routes"]';
    await input(promptSelector, "Use an unavailable role");
    await click("Generate Draft");
    await visible("The workflow failed validation.");
    assert.equal(await evaluate(selector => document.querySelector(selector).value, promptSelector), "Use an unavailable role");
    assert.equal((await request("alpha", "provider/status")).states.execution_permitted, true);
    await input(promptSelector, "Draft a managed workflow that uses the synthetic role");
    await click("Generate Draft");
    await visible(`Drafted ${workflowDraft} via codex-local`);
    assert.ok([...requests.values()].some(url => url.endsWith("/author/jobs/status")));
    const newRole = "role-new-smoke";
    const roleDoc = { ...policyDocument(newRole, "role"), required_ids: [], allowed_tags: ["custom"],
      forbidden: [], output_contract: "Report findings" };
    const { proposal } = await request("alpha", "stage", { body: {
      kind: "role", target_id: newRole, artifact_markdown: `---\n${JSON.stringify(roleDoc)}\n---\nReport findings.\n`,
    } });
    await request("alpha", "promote", { body: { id: proposal.id } });
    await click("Edit visually");
    await input(`dialog select:has(option[value="${newRole}"])`, newRole);
    await click("Close editor");
    await click("Discard changes");
    await click("Preview Dry-Run");
    await visible("Newly passing checks");
    await click("Stage Proposal");
    await visible("Staged proposal");
    await request("alpha", "workflow/start", { ...proposedTask, status: 400 });
    await input('select[aria-label="Workflow team"]', smokeTeam.id);
    await click("Promote to Live and add to Delivery");
    await visible(`Promoted ${workflowDraft} to live knowledge.`);
    await visible("Added to Delivery.");
    const teamFile = await readFile(path.join(root, "orgs", "alpha", "data", "teams.yaml"), "utf8");
    assert.equal(teamFile.split(workflowDraft).length - 1, 1);
    const approved = await request("alpha", "workflow/preview", proposedTask);
    assert.deepEqual(approved.preview.workflow.steps.map(({ step_id }) => step_id), ["test", "review"]);
    await request("alpha", "workflow/start", proposedTask);
    await request("beta", "workflow/preview", { ...proposedTask, status: 400 });
    await click("Close drawer");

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
    assert.equal(await evaluate(() => document.querySelector('section[aria-labelledby="codex-setup"] select').value), "");

    showHistory = true;
    await cdp("Page.navigate", { url: origin + "/o/alpha/workflow?group=delivery&view=runs&run=history-demo" });
    await until("team-scoped custom run with two accepted attempts", () => evaluate(() =>
      document.body.innerText.includes("Attempts (2)")));
    const history = await evaluate(() => document.body.innerText);
    for (const label of ["Scene Review", "Scene Lead · Attempt 1", "Producer · Attempt 1", "3 of 8 · Game Designer",
      "Gameplay Engineer", "UI Artist", "QA Tester", "Security reviewer", "Code reviewer"]) {
      assert.ok(history.includes(label), "Missing run history label " + label);
    }
    assert.doesNotMatch(history, /(?:Role|Workflow) · Name unavailable/);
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
  await configureMockAccess(root);
  const client = path.join(root, "client");
  await build({
    configFile: false, root: dashboard, publicDir: false, logLevel: "error",
    resolve: { alias: { "@": path.join(dashboard, "src") } },
    plugins: [react(), tailwindcss()],
    build: { outDir: client },
  });
  server = await createServer({
    configFile: false, root: client, publicDir: false, cacheDir: path.join(root, "vite-cache"),
    plugins: [syntheticDashboardData, await fixture(root)],
    server: { host, port: 0, strictPort: true, ws: false, fs: { allow: [client] } },
  });
  await server.listen(0);
  const { port } = server.httpServer.address();
  assert.notEqual(port, 5173);
  const origin = `http://${host}:${port}`;
  const request = await httpChecks(origin);
  console.log("Managed workflow HTTP checks passed");
  if (process.argv.includes("--browser")) {
    await browserChecks(root, origin, request);
    console.log("Studio workflow browser checks passed with a synthetic provider");
  }
  await workflowApprovalChecks(request);
  console.log("Studio workflow draft, dry run, explicit approval, and start passed over HTTP");
} finally {
  await server?.close();
  for (const key of [
    "RR_DASHBOARD_HOST", "PYTHONPATH", "RR_DRAFTER_CONFIG", "RR_STUDIO_FIXTURE_ACCESS_FILE", "RR_WORKFLOW_OPERATOR_TOKEN",
  ]) {
    if (env[key] === undefined) delete process.env[key];
    else process.env[key] = env[key];
  }
  assert.equal(path.dirname(path.resolve(root)), fixtureParent);
  assert.ok(path.basename(root).startsWith(fixturePrefix));
  await rm(root, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
}
