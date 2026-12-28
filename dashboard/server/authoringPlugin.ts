import type { Plugin } from "vite";
import { execFileSync, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const MAX_BODY_BYTES = 262_144;
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1"]);
const ID_RE = /^[a-z0-9][a-z0-9-]*$/;

function resolveRepoRoot(): string {
  const here = path.dirname(fileURLToPath(import.meta.url));
  return path.resolve(here, "..", "..");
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

function extractHostname(hostHeader: string): string {
  const trimmed = hostHeader.trim().toLowerCase();
  if (trimmed.startsWith("[")) {
    const close = trimmed.indexOf("]");
    return close > 0 ? trimmed.slice(1, close) : trimmed;
  }
  const colon = trimmed.indexOf(":");
  return colon > 0 ? trimmed.slice(0, colon) : trimmed;
}

function isAllowedHost(hostname: string): boolean {
  let norm = hostname.trim().toLowerCase();
  if (norm.startsWith("[") && norm.endsWith("]")) {
    norm = norm.slice(1, -1);
  }
  return LOOPBACK_HOSTS.has(norm);
}

function isAuthoringEnabled(): boolean {
  const configured = process.env.RR_DASHBOARD_HOST?.trim();
  if (!configured) return true;
  return isAllowedHost(extractHostname(configured));
}

function isResolvedServerHostLoopback(host: unknown): boolean {
  if (host === undefined || host === false) return true;
  if (host === true) return false;
  if (typeof host !== "string") return false;
  return isAllowedHost(host);
}

function isLoopbackRemoteAddress(remoteAddress: string | undefined): boolean {
  if (!remoteAddress) return false;
  const norm = remoteAddress.trim().toLowerCase();
  return norm === "127.0.0.1" || norm === "::1" || norm === "::ffff:127.0.0.1";
}

function verifyBearerToken(authHeader: string | undefined, expectedToken: string): boolean {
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

function sendJson(res: ServerResponse, status: number, payload: unknown): void {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(payload));
}

function readBody(req: IncomingMessage): Promise<{ ok: true; body: string } | { ok: false; status: number; error: string }> {
  return new Promise((resolve) => {
    const chunks: Buffer[] = [];
    let total = 0;
    let settled = false;

    req.on("data", (chunk: Buffer) => {
      if (settled) return;
      total += chunk.length;
      if (total > MAX_BODY_BYTES) {
        settled = true;
        resolve({ ok: false, status: 413, error: `Request body exceeds ${MAX_BODY_BYTES} bytes` });
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (settled) return;
      settled = true;
      resolve({ ok: true, body: Buffer.concat(chunks).toString("utf-8") });
    });
    req.on("error", (err) => {
      if (settled) return;
      settled = true;
      resolve({ ok: false, status: 400, error: String(err) });
    });
  });
}

function runPythonModule(
  repoRoot: string,
  moduleName: string,
  args: string[],
  stdinPayload?: string,
): Promise<{ code: number; stdout: string; stderr: string }> {
  return new Promise((resolve) => {
    const py = resolvePythonExe(repoRoot);
    const child = spawn(py, ["-B", "-m", moduleName, ...args], {
      cwd: repoRoot,
      env: { ...process.env, PYTHONPATH: buildPythonPath(repoRoot) },
      shell: false,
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

    if (stdinPayload !== undefined) {
      child.stdin.write(stdinPayload);
    }
    child.stdin.end();
  });
}

export default function authoringPlugin(): Plugin {
  const bootToken = crypto.randomBytes(32).toString("hex");
  const repoRoot = resolveRepoRoot();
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
        ],
      };
    },
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        let rawUrl = req.url || "";
        const scoped = rawUrl.match(/^\/api\/orgs\/([^/]+)\/author\/(.*)$/);
        if (scoped) {
          rawUrl = `/api/author/${scoped[2]}`;
        }
        const parsed = new URL(rawUrl, "http://127.0.0.1");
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

        // Loopback-only Origin check when present
        const originHeader = typeof req.headers.origin === "string" ? req.headers.origin : "";
        if (originHeader) {
          try {
            const originUrl = new URL(originHeader);
            if (!isAllowedHost(originUrl.hostname)) {
              return sendJson(res, 403, { ok: false, error: "Forbidden origin" });
            }
          } catch {
            return sendJson(res, 403, { ok: false, error: "Invalid origin" });
          }
        }

        // Constant-time per-boot Bearer token verification
        const authHeader = typeof req.headers.authorization === "string" ? req.headers.authorization : undefined;
        if (!verifyBearerToken(authHeader, bootToken)) {
          return sendJson(res, 401, { ok: false, error: "Unauthorized" });
        }

        const org = scoped?.[1] ?? "default";
        if (scoped) {
          if (!ID_RE.test(org)) return sendJson(res, 404, { ok: false, error: "Organization not found" });
          const registry = await runPythonModule(repoRoot, "pipeline.orgs", ["list"]);
          if (registry.code !== 0) return sendJson(res, 503, { ok: false, error: "Organization registry unavailable" });
          try {
            const orgs = JSON.parse(registry.stdout) as { id: string; valid: boolean }[];
            if (!orgs.some((item) => item.id === org && item.valid)) return sendJson(res, 404, { ok: false, error: "Organization not found" });
          } catch { return sendJson(res, 503, { ok: false, error: "Organization registry unavailable" }); }
        }
        const method = (req.method || "GET").toUpperCase();
        const orgArgs = ["--repo", repoRoot, "--org", org];
        const baseAuthorArgs = orgArgs;
        const baseDrafterArgs = orgArgs;

        const forwardPython = async (mod: string, args: string[], body?: string) => {
          const result = await runPythonModule(repoRoot, mod, args, body);
          try {
            const parsedOut = JSON.parse(result.stdout.trim());
            const status = result.code === 0 && parsedOut?.ok !== false ? 200 : 400;
            return sendJson(res, status, parsedOut);
          } catch {
            return sendJson(res, 500, {
              ok: false,
              error: result.stderr.trim() || result.stdout.trim() || "Authoring backend failed",
            });
          }
        };

        if (method === "GET" && pathname === "/api/author/proposals") {
          const idParam = parsed.searchParams.get("id");
          if (idParam) {
            if (!ID_RE.test(idParam)) {
              return sendJson(res, 400, { ok: false, error: "Invalid proposal id" });
            }
            const args = [...baseAuthorArgs, "get", "--id", idParam];
            if (parsed.searchParams.get("preview") === "1") {
              args.push("--preview");
            }
            return forwardPython("pipeline.authoring", args);
          }
          const statusParam = parsed.searchParams.get("status");
          const args = [...baseAuthorArgs, "list"];
          if (statusParam && ["staged", "promoted", "discarded"].includes(statusParam)) {
            args.push("--status", statusParam);
          }
          return forwardPython("pipeline.authoring", args);
        }

        if (method === "GET" && pathname === "/api/author/providers") {
          return forwardPython("pipeline.drafter", [...baseDrafterArgs, "providers"]);
        }

        if (method === "GET" && pathname === "/api/author/doc") {
          const kindParam = parsed.searchParams.get("kind") || "";
          const idParam = parsed.searchParams.get("id") || "";
          if (!["policy", "role", "workflow"].includes(kindParam)) {
            return sendJson(res, 400, { ok: false, error: "Invalid kind" });
          }
          if (!ID_RE.test(idParam)) {
            return sendJson(res, 400, { ok: false, error: "Invalid doc id" });
          }
          return forwardPython("pipeline.authoring", [
            ...baseAuthorArgs,
            "get-doc",
            "--kind",
            kindParam,
            "--id",
            idParam,
          ]);
        }

        if (method === "POST") {
          const readRes = await readBody(req);
          if (!readRes.ok) {
            return sendJson(res, readRes.status, { ok: false, error: readRes.error });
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
