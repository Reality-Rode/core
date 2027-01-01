import { jsonWorker } from "./panelWorker.ts";
import { dashboardUpdater } from "./dashboardUpdate.ts";
import { GENERATION, studioJobs, usesStudioWorker, type StudioReply } from "./studioJobs.ts";
import { liveOrganizationRegistries, recordsDir } from "./liveDataPlugin.ts";
import { phoneAccess } from "./phoneAccess.ts";
import { projectBoardSavers, sampleRunners, showcaseSavers } from "./projectBoardPlugin.ts";
import type { Plugin } from "vite";
import { execFile, execFileSync, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { MAX_ORGANIZATION_PACK_BYTES } from "../src/lib/organizationPack.ts";

const MAX_BODY_BYTES = 262_144;
const MAX_GUIDE_REQUEST_BYTES = 16 * 1024 * 1024;
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1"]);
const ID_RE = /^[a-z0-9][a-z0-9-]*$/;
const STUDIO_OWNER_ACTIONS = new Map([
  ["approve-manager", "from pipeline.authoring import studio_approve_manager; raise SystemExit(studio_approve_manager())"],
  ["approve-feedback", "from pipeline.feedback_review import studio_approve_feedback; raise SystemExit(studio_approve_feedback())"],
  ["policy-metadata", "from pipeline.policy_metadata import studio_edit_metadata; raise SystemExit(studio_edit_metadata())"],
  ["manage-sessions", "from pipeline.session_management import studio_manage_sessions; raise SystemExit(studio_manage_sessions())"],
]);
const MANAGED_RUN_BRIDGE = "from pipeline.run_management import studio_manage_runs; raise SystemExit(studio_manage_runs())";
const STUDIO_GET = new Set(["provider/status", "provider/catalog", "workflow/run"]);
const STUDIO_POST = new Set([
  "provider/configure", "provider/login/start", "provider/login/poll", "provider/login/cancel",
  "provider/default", "provider/disconnect", "provider/gemini/setup", "provider/claude/cancel",
  "provider/test", "workflow/preview", "workflow/start", "workflow/dispatch", "workflow/demo",
  "shadow/scenarios", "project/instructions", "workflow/documents",
]);

function resolveRepoRoot(): string {
  const here = path.dirname(fileURLToPath(import.meta.url));
  return path.resolve(here, "..", "..");
}

// Names the folders that hold Studio documents, for the default organization and then
// the others, so that a browser never offers one checkout's drafts in another.
export function draftScope(repoRoot: string): string {
  return [repoRoot, recordsDir(repoRoot, "orgs")].map(folder =>
    crypto.createHash("sha256").update(path.resolve(folder)).digest("hex").slice(0, 12)).join(" ");
}

function resolvePrimaryCheckout(repoRoot: string): string | null {
  try {
    const out = execFileSync("git", ["-C", repoRoot, "rev-parse", "--git-common-dir"], {
      encoding: "utf-8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
    if (!out) return null;
    const commonDir = path.isAbsolute(out) ? out : path.resolve(repoRoot, out);
    return path.dirname(commonDir);
  } catch {
    return null;
  }
}

function resolvePythonExe(repoRoot: string): string {
  if (process.env.RR_PYTHON && process.env.RR_PYTHON.trim()) {
    return process.env.RR_PYTHON.trim();
  }
  const venvRel =
    process.platform === "win32"
      ? path.join(".venv", "Scripts", "python.exe")
      : path.join(".venv", "bin", "python");

  const localVenv = path.join(repoRoot, venvRel);
  if (fs.existsSync(localVenv)) {
    return localVenv;
  }
  const primary = resolvePrimaryCheckout(repoRoot);
  if (primary) {
    const primaryVenv = path.join(primary, venvRel);
    if (fs.existsSync(primaryVenv)) {
      return primaryVenv;
    }
  }
  return "python";
}

function buildPythonPath(repoRoot: string): string {
  const pkgs = ["pipeline", "knowledge", "harness", "metrics", "closedloop", "runtime"].map((p) =>
    path.join(repoRoot, "packages", p, "src"),
  );
  const existing = process.env.PYTHONPATH ? [process.env.PYTHONPATH] : [];
  return [...pkgs, ...existing].join(path.delimiter);
}

export function extractHostname(hostHeader: string): string {
  const trimmed = hostHeader.trim().toLowerCase();
  if (trimmed.startsWith("[")) {
    const close = trimmed.indexOf("]");
    return close > 0 ? trimmed.slice(1, close) : trimmed;
  }
  const colon = trimmed.indexOf(":");
  return colon > 0 ? trimmed.slice(0, colon) : trimmed;
}

export function isAllowedHost(hostname: string): boolean {
  let norm = hostname.trim().toLowerCase();
  if (norm.startsWith("[") && norm.endsWith("]")) {
    norm = norm.slice(1, -1);
  }
  return LOOPBACK_HOSTS.has(norm);
}

export function isAuthoringEnabled(): boolean {
  const configured = process.env.RR_DASHBOARD_HOST?.trim();
  if (!configured) return true;
  return isAllowedHost(extractHostname(configured));
}

export function isResolvedServerHostLoopback(host: unknown): boolean {
  if (host === undefined || host === false) return true;
  if (host === true) return false;
  if (typeof host !== "string") return false;
  return isAllowedHost(host);
}

export function isLoopbackRemoteAddress(remoteAddress: string | undefined): boolean {
  if (!remoteAddress) return false;
  const norm = remoteAddress.trim().toLowerCase();
  return norm === "127.0.0.1" || norm === "::1" || norm === "::ffff:127.0.0.1";
}

export function verifyBearerToken(authHeader: string | undefined, expectedToken: string): boolean {
  if (!authHeader || !authHeader.startsWith("Bearer ")) {
    return false;
  }
  const provided = authHeader.slice("Bearer ".length).trim();
  const a = Buffer.from(provided, "utf-8");
  const b = Buffer.from(expectedToken, "utf-8");
  if (a.length !== b.length) {
    return false;
  }
  return crypto.timingSafeEqual(a, b);
}

export function isForwarded(req: IncomingMessage): boolean {
  return Boolean(req.headers.forwarded) || Object.keys(req.headers).some((key) => key.startsWith("x-forwarded-"));
}

export function isLocalOrigin(req: IncomingMessage, host: string): boolean {
  if (req.headers["sec-fetch-site"] === "cross-site" || isForwarded(req)) return false;
  if (req.headers.origin === undefined) return true;
  try {
    const encrypted = (req.socket as { encrypted?: boolean }).encrypted === true;
    const protocol = encrypted ? "https:" : "http:";
    const expected = new URL(protocol + "//" + host);
    return req.headers.origin === expected.origin;
  } catch {
    return false;
  }
}

export function sendJson(res: ServerResponse, status: number, payload: unknown): void {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(payload));
}

export function readBody(req: IncomingMessage, limit = MAX_BODY_BYTES): Promise<{ ok: true; body: string } | { ok: false; status: number; error: string }> {
  return new Promise((resolve) => {
    const chunks: Buffer[] = [];
    let total = 0;
    let settled = false;

    req.on("data", (chunk: Buffer) => {
      if (settled) return;
      total += chunk.length;
      if (total > limit) {
        settled = true;
        resolve({ ok: false, status: 413, error: `Request body exceeds ${limit} bytes` });
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (settled) return;
      settled = true;
      resolve({ ok: true, body: Buffer.concat(chunks).toString("utf-8") });
    });
    req.on("error", () => {
      if (settled) return;
      settled = true;
      resolve({ ok: false, status: 400, error: "Could not read request body" });
    });
  });
}

function runPythonModule(
  repoRoot: string,
  moduleName: string,
  args: string[],
  stdinPayload?: string,
  timeout?: number,
  signal?: AbortSignal,
): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((resolve) => {
    const py = resolvePythonExe(repoRoot);
    // Only the fixed run-control bridge receives the host's operator grant.
    const managedRuns = moduleName === "studio-manage-runs";
    const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot), PYTHONIOENCODING: "utf-8" };
    if (!managedRuns) delete env.RR_WORKFLOW_OPERATOR_TOKEN;
    const bridge = managedRuns ? MANAGED_RUN_BRIDGE : STUDIO_OWNER_ACTIONS.get(moduleName);
    const entry = bridge ? ["-c", bridge] : ["-m", moduleName];
    const child = spawn(py, ["-B", ...entry, ...args], {
      cwd: repoRoot,
      env,
      shell: false,
      timeout,
      ...(signal ? { signal } : {}),
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    });

    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (d: Buffer) => {
      stdout += d.toString("utf-8");
    });
    child.stderr.on("data", (d: Buffer) => {
      stderr += d.toString("utf-8");
    });
    child.on("error", (err) => {
      resolve({ code: 1, stdout: "", stderr: String(err) });
    });
    child.on("close", (code) => {
      resolve({ code: code ?? 1, stdout, stderr });
    });

    child.stdin.on("error", () => resolve({ code: 1, stdout: "", stderr: "Request stream closed" }));
    if (stdinPayload !== undefined) {
      child.stdin.write(stdinPayload);
    }
    child.stdin.end();
  });
}

const GENERATION_WATCHDOG_MS = 330_000;

export function studioWorker(repoRoot: string) {
  // At most eight handoffs can exist. A cancellation must survive a busy
  // worker and run before another request, including a poll for this task.
  const cancellations = new Map<string, { send: () => void; fail: () => void; reply: Promise<StudioReply> }>();
  let child: ReturnType<typeof spawn> | undefined;
  let pending: ((reply: StudioReply) => void) | undefined;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  const error = (status: number, message: string): StudioReply => ({
    status, payload: { ok: false, error: message },
  });

  const finish = (reply: StudioReply) => {
    clearTimeout(timeout);
    const complete = pending;
    pending = undefined;
    complete?.(reply);
    if (!child) {
      for (const entry of cancellations.values()) entry.fail();
      cancellations.clear();
    } else {
      cancellations.values().next().value?.send();
    }
  };

  const stop = () => {
    const worker = child;
    child = undefined;
    if (worker) {
      worker.stdin?.end();
      // EOF lets Python close its owned provider process before a forced stop.
      const deadline = setTimeout(() => worker.kill(), 5_000);
      deadline.unref();
      worker.once("close", () => clearTimeout(deadline));
    }
    finish(error(503, "REFUSE_BACKEND"));
  };

  const start = () => {
    const worker = spawn(resolvePythonExe(repoRoot), [
      "-B", "-m", "pipeline.drafter", "--repo", repoRoot, "studio-worker",
    ], {
      cwd: repoRoot,
      env: { ...process.env, PYTHONPATH: buildPythonPath(repoRoot), PYTHONIOENCODING: "utf-8" },
      shell: false,
      stdio: ["pipe", "pipe", "ignore"],
      windowsHide: true,
    });
    child = worker;
    const output = createInterface({ input: worker.stdout, crlfDelay: Infinity });
    const unavailable = () => {
      if (child === worker) stop();
    };
    worker.once("error", unavailable);
    worker.once("close", () => {
      if (child === worker) {
        child = undefined;
        finish(error(503, "REFUSE_BACKEND"));
      }
    });
    worker.stdin.on("error", unavailable);
    output.on("line", (line) => {
      if (child !== worker) return;
      try {
        const payload = JSON.parse(line) as Record<string, unknown>;
        if (!pending || typeof payload?.ok !== "boolean") {
          stop();
          return;
        }
        const status = payload.ok ? 200 : payload.error === "REFUSE_ORGANIZATION" ? 404 : 400;
        finish({ status, payload });
      } catch {
        stop();
      }
    });
    return worker;
  };

  function request(org: string, command: string, payload: Record<string, unknown>, browser = ""): Promise<StudioReply> {
    if (pending) {
      if (command !== "provider/claude/cancel") return Promise.resolve(error(503, "REFUSE_BACKEND_BUSY"));
      if (Object.keys(payload).length !== 1 || typeof payload.handoff !== "string" || !/^[a-f0-9]{32}$/.test(payload.handoff)) {
        return Promise.resolve(error(400, "REFUSE_REQUEST"));
      }
      const key = org + "/" + payload.handoff;
      const queued = cancellations.get(key);
      if (queued) return queued.reply;
      if (cancellations.size >= 8) return Promise.resolve(error(503, "REFUSE_BACKEND_BUSY"));
      let complete!: (reply: StudioReply) => void;
      const reply = new Promise<StudioReply>(resolve => { complete = resolve; });
      cancellations.set(key, {
        reply,
        fail: () => complete(error(503, "REFUSE_BACKEND")),
        send: () => {
          cancellations.delete(key);
          request(org, command, payload).then(complete);
        },
      });
      return reply;
    }
    return new Promise((resolve) => {
      const worker = child ?? start();
      pending = resolve;
      const wait = command === "workflow/dispatch" ? 915_000 : GENERATION.has(command) ? GENERATION_WATCHDOG_MS : 75_000;
      timeout = setTimeout(stop, wait);
      worker.stdin?.write(JSON.stringify({ org, command, payload, ...(browser && { browser }) }) + "\n");
    });
  }

  return { stop, request };
}

export default function authoringPlugin(repoRoot = resolveRepoRoot(), userFolder = os.homedir()): Plugin {
  const bootToken = crypto.randomBytes(32).toString("hex");
  let resolvedHostAllowsAuthoring = true;

  const authoringEnabled = (): boolean => resolvedHostAllowsAuthoring && isAuthoringEnabled();

  return {
    name: "rr-authoring",
    apply: "serve",
    configResolved(config) {
      resolvedHostAllowsAuthoring = isResolvedServerHostLoopback(config.server?.host);
    },
    transformIndexHtml(html) {
      if (!authoringEnabled()) {
        return html;
      }
      return {
        html,
        tags: [
          {
            tag: "meta",
            attrs: { name: "rr-author-token", content: bootToken },
            injectTo: "head",
          },
          { tag: "meta", attrs: { name: "rr-draft-scope", content: draftScope(repoRoot) }, injectTo: "head" },
        ],
      };
    },
    configureServer(server) {
      const studio = studioWorker(repoRoot);
      const updates = dashboardUpdater(repoRoot);
      const readEnv: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot), PYTHONIOENCODING: "utf-8" };
      delete readEnv.RR_WORKFLOW_OPERATOR_TOKEN;
      const reader = () => jsonWorker(resolvePythonExe(repoRoot), repoRoot, readEnv, ["-m", "pipeline.authoring", "panel-reads"]);
      const documents = reader();
      // A dry run can take seconds. It must never queue ordinary document reads.
      const previews = reader();
      const overflow = reader();
      server.httpServer?.once("close", () => { documents.close(); previews.close(); overflow.close(); });
      const jobs = studioJobs();
      const ownAddress = () => {
        const { address, port, family } = server.httpServer!.address() as AddressInfo;
        return `http://${family === "IPv6" ? `[${address}]` : address}:${port}`;
      };
      // The phone page has no access to this server. It asks through the same checked routes as the dashboard.
      const phones = phoneAccess({
        // Kept per checkout and outside it, so another checkout's dashboard never opens a port on its own.
        file: path.join(userFolder, ".reality-rode", "phone-access", draftScope(repoRoot).split(" ")[0] + ".json"),
        pages: path.join(repoRoot, "dashboard", "server", "phone"),
        port: Number(process.env.RR_PHONE_PORT) || undefined,
        backend: {
          organizations: async () => {
            const orgs = await liveOrganizationRegistries.get(server)?.();
            if (!orgs) throw new Error("The list of organizations is unavailable. Try again.");
            return orgs;
          },
          data: pathname => fetch(ownAddress() + pathname, { redirect: "error" }),
          build: folder => new Promise((resolve, reject) => {
            const vite = path.join(repoRoot, "dashboard", "node_modules", "vite", "bin", "vite.js");
            const env: NodeJS.ProcessEnv = { ...process.env };
            // This process runs in development mode, and the operator grant is not for a build.
            delete env.NODE_ENV;
            delete env.RR_WORKFLOW_OPERATOR_TOKEN;
            execFile(process.execPath, [vite, "build", "--outDir", folder, "--emptyOutDir", "--logLevel", "error"], {
              cwd: path.join(repoRoot, "dashboard"), env, windowsHide: true, timeout: 120_000,
            }, error => error ? reject(error) : resolve());
          }),
          author: async (org, target, body) => {
            const reply = await fetch(`${ownAddress()}/api/orgs/${org}/author/${target}`, {
              method: body ? "POST" : "GET", redirect: "error", body: body && JSON.stringify(body),
              headers: { Authorization: `Bearer ${bootToken}`, "Content-Type": "application/json" },
            });
            const payload = await reply.json() as { ok?: boolean; error?: string };
            if (!reply.ok || payload.ok === false) throw new Error(payload.error || "The dashboard could not do this. Try again.");
            return payload;
          },
        },
      });
      if (authoringEnabled()) server.httpServer?.once("listening", () => void phones.start());
      server.httpServer?.once("close", () => void phones.stop());
      server.httpServer?.once("close", studio.stop);
      server.middlewares.use(async (req, res, next) => {
        let rawUrl = req.url || "";
        const scoped = rawUrl.match(/^\/api\/orgs\/([^/]+)\/author\/(.*)$/);
        if (scoped) {
          rawUrl = `/api/author/${scoped[2]}`;
        }
        // Parsing other addresses can throw, for example on "//".
        if (!rawUrl.startsWith("/api/author/")) return next();
        let parsed: URL;
        try { parsed = new URL(rawUrl, "http://127.0.0.1"); } catch { return next(); }
        const pathname = parsed.pathname;

        if (!pathname.startsWith("/api/author/")) {
          return next();
        }

        // Hard-disable whenever RR_DASHBOARD_HOST or the resolved Vite server host is non-loopback
        if (!authoringEnabled()) {
          return sendJson(res, 403, {
            ok: false,
            error: "Authoring API is hard-disabled when the dashboard is bound to a non-loopback host",
          });
        }

        // Reject non-loopback client sockets
        if (!isLoopbackRemoteAddress(req.socket?.remoteAddress)) {
          return sendJson(res, 403, { ok: false, error: "Forbidden remote address" });
        }

        // Loopback-only Host check
        const hostHeader = typeof req.headers.host === "string" ? req.headers.host : "";
        if (!hostHeader || !isAllowedHost(extractHostname(hostHeader))) {
          return sendJson(res, 403, { ok: false, error: "Forbidden host" });
        }

        if (!isLocalOrigin(req, hostHeader)) {
          return sendJson(res, 403, { ok: false, error: "Forbidden origin" });
        }

        // Constant-time per-boot Bearer token verification
        const authHeader = typeof req.headers.authorization === "string" ? req.headers.authorization : undefined;
        if (!verifyBearerToken(authHeader, bootToken)) {
          return sendJson(res, 401, { ok: false, error: "Unauthorized" });
        }

        const method = (req.method || "GET").toUpperCase();
        const org = scoped?.[1] ?? "default";
        const command = pathname.slice("/api/author/".length);
        const ownerAction = STUDIO_OWNER_ACTIONS.has(command);
        if (ownerAction && (!scoped || method !== "POST" || req.headers["x-studio-job"] !== undefined ||
            (command === "approve-manager" && org === "default"))) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        if ((command === "pack" || command === "manage-runs") && (!scoped || method !== "POST")) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        if (command === "watchdog" && (!scoped || (method !== "GET" && method !== "POST"))) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        const showcase = command === "showcase";
        const sample = command === "sample";
        const boardSave = command === "project-board" || showcase || sample;
        if (boardSave && (!scoped || method !== "POST")) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        const session = req.headers["x-studio-session"];
        const browser = typeof session === "string" && /^[0-9a-f-]{36}$/.test(session)
          ? crypto.createHash("sha256").update(session).digest("hex") : "";
        const geminiSetup = command === "provider/gemini/setup";
        const wizard = command === "project/plan" || command === "project/folder" || command === "create-guided-project";
        const guidedUpgrade = command === "upgrade-guided-project";
        const jobHeader = req.headers["x-studio-job"];
        if (command === "guides" && (!scoped || method !== "POST" || jobHeader !== undefined)) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        if (((wizard || geminiSetup) && (!scoped || org !== "default" || method !== "POST")) ||
            (guidedUpgrade && (!scoped || org === "default" || method !== "POST")) ||
            ((wizard || guidedUpgrade || geminiSetup) && command !== "project/plan" && jobHeader !== undefined)) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        if (!ID_RE.test(org)) return sendJson(res, 404, { ok: false, error: "Organization not found" });
        if (boardSave) {
          const contentType = req.headers["content-type"]?.split(";")[0].trim().toLowerCase();
          if (contentType !== "application/json") {
            return sendJson(res, 415, { ok: false, error: "Expected application/json" });
          }
          // Take the body before anything slow. Leaving the page then no longer loses the save.
          const result = await readBody(req, (showcase || sample ? 16 : 64) * 1024);
          if (!result.ok) return sendJson(res, result.status, { ok: false, error: result.error });
          let payload: unknown;
          try {
            payload = JSON.parse(result.body);
          } catch {
            return sendJson(res, 400, { ok: false, error: "Invalid JSON" });
          }
          if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
            return sendJson(res, 400, { ok: false, error: "Expected a JSON object" });
          }
          try {
            if (org !== "default") {
              const orgs = await liveOrganizationRegistries.get(server)?.();
              if (!orgs) return sendJson(res, 503, { ok: false, error: "Organization registry unavailable" });
              if (!orgs.some(item => item.id === org)) {
                return sendJson(res, 404, { ok: false, error: "Organization not found" });
              }
            }
            if (sample) {
              const run = sampleRunners.get(server);
              if (!run) return sendJson(res, 503, { ok: false, error: "Samples can't run here." });
              const reply = await run(org, payload, req.headers.origin ?? `http://${hostHeader}`);
              return sendJson(res, reply.ok ? 200 : 400, reply);
            }
            const save = (showcase ? showcaseSavers : projectBoardSavers).get(server);
            if (!save) return sendJson(res, 503, { ok: false, error: "Projects are unavailable" });
            const reply = await save(org, payload);
            return sendJson(res, reply.ok ? 200 : 400, reply);
          } catch {
            return sendJson(res, 503, { ok: false, error: sample ? "Could not run this sample. Try again." : showcase
              ? "Could not save this change. Try again." : "Could not save the board. Refresh and try again." });
          }
        }
        // The default organization is built in. Named reads can reuse the live
        // registry, and the Python command still resolves the selected org.
        if (org !== "default") {
          try {
            const readRegistry = method === "GET" && liveOrganizationRegistries.get(server);
            let registered: boolean;
            if (readRegistry) {
              registered = (await readRegistry()).some(item => item.id === org);
            } else {
              const registry = await runPythonModule(repoRoot, "pipeline.orgs", ["list"]);
              if (registry.code !== 0) return sendJson(res, 503, { ok: false, error: "Organization registry unavailable" });
              const orgs = JSON.parse(registry.stdout) as { id: string; valid: boolean }[];
              registered = orgs.some(item => item.id === org && item.valid);
            }
            if (!registered) return sendJson(res, 404, { ok: false, error: "Organization not found" });
          } catch { return sendJson(res, 503, { ok: false, error: "Organization registry unavailable" }); }
        }
        if (command === "phone-access") {
          if (!scoped || (method !== "GET" && method !== "POST")) {
            return sendJson(res, 404, { ok: false, error: "Not found" });
          }
          if (method === "GET") return sendJson(res, 200, phones.status());
          const result = await readBody(req, 1024);
          if (!result.ok) return sendJson(res, result.status, { ok: false, error: result.error });
          try {
            const reply = await phones.change(JSON.parse(result.body) ?? {});
            return sendJson(res, reply.ok ? 200 : 400, reply);
          } catch {
            return sendJson(res, 400, { ok: false, error: "Could not save this change. Try again." });
          }
        }
        if (command === "dashboard-update") {
          if (!scoped || (method !== "GET" && method !== "POST")) {
            return sendJson(res, 404, { ok: false, error: "Not found" });
          }
          if (method === "GET") return sendJson(res, 200, { ok: true, available: await updates.available() });
          const error = await updates.apply();
          return error ? sendJson(res, 409, { ok: false, error }) : sendJson(res, 200, { ok: true });
        }
        if (method === "GET" && (command === "doc" || command === "proposals")) {
          const id = parsed.searchParams.get("id");
          const docKind = parsed.searchParams.get("kind");
          const status = parsed.searchParams.get("status");
          const preview = command === "proposals" && !!id && parsed.searchParams.get("preview") === "1";
          if (command === "doc" && !["policy", "role", "workflow"].includes(docKind || "")) {
            return sendJson(res, 400, { ok: false, error: "Invalid kind" });
          }
          if ((command === "doc" || id) && !ID_RE.test(id || "")) {
            return sendJson(res, 400, { ok: false, error: command === "doc" ? "Invalid doc id" : "Invalid proposal id" });
          }
          const query = command === "doc" ? { kind: "get-doc", org, docKind, id }
            : id ? { kind: "get", org, id, preview }
            : { kind: "list", org, status: status && ["staged", "promoted", "discarded"].includes(status) ? status : null };
          const controller = new AbortController();
          const cancel = () => controller.abort();
          res.once?.("close", cancel);
          try {
            // Overlap interpreter startup with the list request, without reading any proposal early.
            if (query.kind === "list") previews.warm();
            const worker = !preview ? documents : previews.pending <= overflow.pending ? previews : overflow;
            const reply = await worker.request(query, preview ? 120_000 : 30_000, controller.signal) as StudioReply;
            return sendJson(res, reply.status, reply.payload);
          } catch {
            if (controller.signal.aborted) return;
            return sendJson(res, 503, { ok: false, error: "Authoring backend unavailable" });
          } finally {
            res.off?.("close", cancel);
          }
        }
        if ((command.startsWith("provider/") || command === "shadow/scenarios" || command === "project/instructions" || command === "workflow/documents") && !scoped) {
          return sendJson(res, 404, { ok: false, error: "Not found" });
        }
        const orgArgs = ["--repo", repoRoot, "--org", org];
        const baseAuthorArgs = orgArgs;
        const baseDrafterArgs = orgArgs;

        const pythonReply = async (mod: string, args: string[], body?: string): Promise<StudioReply> => {
          const timeout = GENERATION.has(command) ? GENERATION_WATCHDOG_MS : command === "guides" ? 120_000 : undefined;
          // Abandon network reads when the owner cancels or leaves the team.
          // Never interrupt a save, publication or withdrawal on disconnect.
          let cancel: AbortController | undefined;
          if (command === "guides" && body) {
            try {
              const action = JSON.parse(body)?.action;
              if (action === "discover" || action === "import") cancel = new AbortController();
            } catch {
              return { status: 400, payload: { ok: false, error: "Invalid Guide request." } };
            }
          }
          const onClose = () => cancel?.abort();
          if (cancel) {
            res.once("close", onClose);
            if (res.destroyed) cancel.abort();
          }
          const result = await runPythonModule(repoRoot, mod, args, body, timeout, cancel?.signal)
            .finally(() => { if (cancel) res.off("close", onClose); });
          try {
            const parsedOut = JSON.parse(result.stdout.trim());
            const status = result.code === 0 && parsedOut?.ok !== false ? 200 : 400;
            return { status, payload: parsedOut };
          } catch {
            return { status: 500, payload: { ok: false, error: "Authoring backend failed" } };
          }
        };
        const forwardPython = async (mod: string, args: string[], body?: string) => {
          const reply = await pythonReply(mod, args, body);
          return sendJson(res, reply.status, reply.payload);
        };

        if (ownerAction) {
          const contentType = req.headers["content-type"]?.split(";")[0].trim().toLowerCase();
          if (contentType !== "application/json") {
            return sendJson(res, 415, { ok: false, error: "Expected application/json" });
          }
          const managesSessions = command === "manage-sessions";
          const result = await readBody(req, managesSessions ? 1024 : command === "policy-metadata" ? 128 * 1024 : 32 * 1024);
          if (!result.ok) return sendJson(res, result.status, { ok: false, error: result.error });
          try {
            const payload: unknown = JSON.parse(result.body);
            if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
              return sendJson(res, 400, { ok: false, error: "Expected a JSON object" });
            }
            if (command !== "policy-metadata" && !managesSessions) {
              const { id, revision } = payload as { id?: unknown; revision?: unknown };
              const pattern = command === "approve-feedback" ? /^feedback-[a-f0-9]{32}$/ : /^manager-[a-f0-9]{32}$/;
              if (Object.keys(payload).length !== 2 || typeof id !== "string" || !pattern.test(id) ||
                  typeof revision !== "string" || !/^[a-f0-9]{64}$/.test(revision)) {
                return sendJson(res, 400, { ok: false, error: "Expected a proposal ID and reviewed revision" });
              }
            }
          } catch {
            return sendJson(res, 400, { ok: false, error: "Invalid JSON" });
          }
          return forwardPython(command, [org], result.body);
        }

        const forwardStudio = async (payload: Record<string, unknown> = {}) => {
          const reply = await studio.request(org, command, payload, browser);
          return sendJson(res, reply.status, reply.payload);
        };

        if (command === "guides") {
          const contentType = req.headers["content-type"]?.split(";")[0].trim().toLowerCase();
          if (contentType !== "application/json") {
            return sendJson(res, 415, { ok: false, error: "Expected application/json" });
          }
          const result = await readBody(req, MAX_GUIDE_REQUEST_BYTES);
          if (!result.ok) return sendJson(res, result.status, { ok: false, error: result.error });
          return forwardPython("pipeline.authoring", [...orgArgs, "guides"], result.body);
        }

        if (command === "watchdog") {
          if (method === "GET") {
            return forwardPython("pipeline.watchdog_profiles", [...orgArgs, "show"]);
          }
          const contentType = req.headers["content-type"]?.split(";")[0].trim().toLowerCase();
          if (contentType !== "application/json") {
            return sendJson(res, 415, { ok: false, error: "Expected application/json" });
          }
          const result = await readBody(req, 4096);
          if (!result.ok) return sendJson(res, result.status, { ok: false, error: result.error });
          try {
            const payload: unknown = JSON.parse(result.body);
            if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
              return sendJson(res, 400, { ok: false, error: "Expected a JSON object" });
            }
          } catch {
            return sendJson(res, 400, { ok: false, error: "Invalid JSON" });
          }
          return forwardPython("pipeline.watchdog_profiles", [...orgArgs, "save"], result.body);
        }

        if (method === "GET" && STUDIO_GET.has(command)) {
          return forwardStudio(command === "workflow/run" ? { id: parsed.searchParams.get("id") } : {});
        }


        if (method === "GET" && pathname === "/api/author/providers") {
          return forwardPython("pipeline.drafter", [...baseDrafterArgs, "providers"]);
        }


        if (method === "POST") {
          const directories = command === "team-directories" || command === "save-team-directories";
          const isSetup = directories || command === "create-organization" || command === "create-team" || command === "add-team-workflow";
          // Allow for escaping the JSON pack inside a request and for its review token.
          const limit = command === "pack" ? 2 * MAX_ORGANIZATION_PACK_BYTES + 1024 :
            command === "create-guided-project" ? 128 * 1024 :
            guidedUpgrade || command === "manage-runs" ? 1024 : (wizard && command !== "project/plan") || isSetup || geminiSetup ? 16 * 1024 : MAX_BODY_BYTES;
          const readRes = await readBody(req, limit);
          if (!readRes.ok) {
            return sendJson(res, readRes.status, { ok: false, error: readRes.error });
          }

          if (command === "manage-runs") {
            return forwardPython("studio-manage-runs", [org], readRes.body);
          }
          if (command === "pack") {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "pack"], readRes.body);
          }

          if (command === "project/folder") {
            // The selected path is data on stdin. The helper runs in isolation.
            const helper = path.join(repoRoot, "dashboard", "server", "pickFolder.py");
            const picker = execFile(resolvePythonExe(repoRoot), ["-I", "-B", helper],
              { cwd: repoRoot, windowsHide: true, timeout: 15_000, maxBuffer: 2_000_000 }, (error, stdout) => {
                if (res.destroyed) return;
                if (!error) {
                  try {
                    const result = JSON.parse(stdout);
                    return sendJson(res, result.ok ? 200 : 400, result);
                  } catch { /* Report the fallback below. */ }
                }
                sendJson(res, 503, { ok: false, error: "Could not load folders. Paste the parent folder path instead." });
              });
            picker.stdin?.on("error", () => { /* The callback reports helper failures. */ });
            picker.stdin?.end(readRes.body);
            return;
          }
          if (guidedUpgrade) {
            let payload: { action?: unknown; team_id?: unknown; version?: unknown } | null = null;
            try { payload = JSON.parse(readRes.body); } catch { /* Reject malformed requests below. */ }
            const preview = payload?.action === "preview" && Object.keys(payload).length === 2;
            const apply = payload?.action === "apply" && Object.keys(payload).length === 3 &&
              typeof payload.version === "string" && Boolean(payload.version);
            if ((!preview && !apply) || payload?.team_id !== org) {
              return sendJson(res, 400, { ok: false, error: "Select this organization's guided team and preview or confirm the upgrade." });
            }
            return forwardPython("pipeline.team_setup", ["--org", org, command], readRes.body);
          }
          if (command === "create-guided-project") {
            return forwardPython("pipeline.team_setup", ["--org", org, command], readRes.body);
          }
          if (STUDIO_POST.has(command) || GENERATION.has(command) || command === "jobs/status") {
            try {
              const payload = JSON.parse(readRes.body || "{}") as Record<string, unknown>;
              if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
                return sendJson(res, 400, { ok: false, error: "REFUSE_REQUEST" });
              }
              if (command === "provider/claude/cancel" && jobHeader !== undefined) {
                return sendJson(res, 400, { ok: false, error: "REFUSE_REQUEST" });
              }
              if (GENERATION.has(command) && (payload.provider === "claude-code" || "handoff" in payload || "answer" in payload)) {
                // A manual exchange must never enter the retryable job cache or legacy fallback.
                if (!scoped || jobHeader !== undefined || payload.provider !== "claude-code") {
                  return sendJson(res, 400, { ok: false, error: "REFUSE_REQUEST" });
                }
                return forwardStudio(payload);
              }
              if (command === "project/plan" && readRes.body.length > 16 * 1024) {
                return sendJson(res, 413, { ok: false, error: "REFUSE_REQUEST" });
              }
              const useStudio = usesStudioWorker(command, payload);
              if (command === "jobs/status" || jobHeader !== undefined) {
                if (!scoped) return sendJson(res, 404, { ok: false, error: "Not found" });
                const reply = command === "jobs/status"
                  ? jobs.status(org, payload.command, payload.id)
                  : jobs.submit(org, command, typeof jobHeader === "string" ? jobHeader : "", readRes.body, () =>
                      useStudio
                        ? studio.request(org, command, payload, browser)
                        : pythonReply("pipeline.drafter", [...baseDrafterArgs, command], readRes.body));
                return sendJson(res, reply.status, reply.payload);
              }
              if (STUDIO_POST.has(command) || useStudio) {
                return forwardStudio(payload);
              }
            } catch {
              return sendJson(res, 400, { ok: false, error: "REFUSE_REQUEST" });
            }
          }

          if (isSetup) {
            if (!scoped || (command === "create-organization" && org !== "default")) {
              return sendJson(res, 403, { ok: false, error: "Choose the correct organization before setup." });
            }
            return forwardPython(directories ? "pipeline.team_directories" : "pipeline.team_setup", ["--org", org, command], readRes.body);
          }
          if (pathname === "/api/author/workflow-draft" && scoped) {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "workflow-draft"], readRes.body);
          }
          if (pathname === "/api/author/preview") {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "preview"], readRes.body);
          }
          if (pathname === "/api/author/stage") {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "stage"], readRes.body);
          }
          if (pathname === "/api/author/promote") {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "promote"], readRes.body);
          }
          if (pathname === "/api/author/order") {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "order"], readRes.body);
          }
          if (pathname === "/api/author/discard") {
            return forwardPython("pipeline.authoring", [...baseAuthorArgs, "discard"], readRes.body);
          }
          if (pathname === "/api/author/draft") {
            return forwardPython("pipeline.drafter", [...baseDrafterArgs, "draft"], readRes.body);
          }
          if (pathname === "/api/author/refine") {
            return forwardPython("pipeline.drafter", [...baseDrafterArgs, "refine"], readRes.body);
          }
        }

        return sendJson(res, 404, { ok: false, error: "Not found" });
      });
    },
  };
}
