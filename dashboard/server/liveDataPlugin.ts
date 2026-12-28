import type { Plugin } from "vite";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const DEBOUNCE_MS = 400;
const SAFE_JSON_NAME = /^[a-zA-Z0-9._-]+\.json$/;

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
  if (fs.existsSync(localVenv)) return localVenv;

  const primary = resolvePrimaryCheckout(repoRoot);
  if (primary) {
    const primaryVenv = path.join(primary, venvRel);
    if (fs.existsSync(primaryVenv)) return primaryVenv;
  }
  return "python";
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
  if (norm === "127.0.0.1" || norm === "localhost" || norm === "::1") {
    return true;
  }
  const configured = process.env.RR_DASHBOARD_HOST?.trim().toLowerCase();
  if (configured && norm === configured) {
    return true;
  }
  return false;
}

function buildPythonPath(repoRoot: string): string {
  const srcDirs = [
    path.join("packages", "pipeline", "src"),
    path.join("packages", "knowledge", "src"),
    path.join("packages", "harness", "src"),
    path.join("packages", "metrics", "src"),
    path.join("packages", "closedloop", "src"),
    path.join("packages", "runtime", "src"),
  ];
  return srcDirs.map((p) => path.join(repoRoot, p)).join(path.delimiter);
}

export default function liveDataPlugin(): Plugin {
  return {
    name: "rr-live-data",
    apply: "serve",
    configureServer(server) {
      const repoRoot = resolveRepoRoot();
      const outDir = fs.mkdtempSync(path.join(os.tmpdir(), "rr-live-data-"));

      const pythonExe = resolvePythonExe(repoRoot);
      const env = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot) };
      const refreshPrices = () => {
        const child = spawn(pythonExe, ["-B", "-m", "pipeline.pricing"], {
          cwd: repoRoot, env, windowsHide: true, stdio: "ignore",
        });
        child.on("error", () => {});
      };
      refreshPrices();
      const priceTimer = setInterval(refreshPrices, 60 * 60 * 1000);

      let timer: ReturnType<typeof setTimeout> | null = null;
      let running = false;
      let pending = false;
      let closed = false;
      const watchers: fs.FSWatcher[] = [];
      let lastMeter = 0;
      let metering = false;
      const generations = new Map<string, number>();
      let globalGeneration = 0;
      const generationFor = (org: string) => `${globalGeneration}:${generations.get(org) ?? 0}`;
      const invalidate = (org: string) => generations.set(org, (generations.get(org) ?? 0) + 1);
      let legacyExport: ReturnType<typeof spawn> | null = null;
      let meterExport: ReturnType<typeof spawn> | null = null;

      const runExport = () => {
        if (closed) return;
        if (running) {
          pending = true;
          return;
        }
        running = true;
        pending = false;

        const proc = spawn(pythonExe, ["-B", "-m", "pipeline.export_ui", "--out", outDir], {
          cwd: repoRoot,
          env,
          stdio: ["ignore", "ignore", "pipe"],
          shell: false,
        });

        legacyExport = proc;
        proc.on("error", () => {
          legacyExport = null;
          running = false;
          if (pending && !closed) {
            pending = false;
            runExport();
          }
        });

        proc.on("close", () => {
          legacyExport = null;
          running = false;
          if (pending && !closed) {
            pending = false;
            runExport();
          }
        });
      };

      const scheduleExport = () => {
        if (closed) return;
        if (timer) clearTimeout(timer);
        timer = setTimeout(() => {
          timer = null;
          runExport();
        }, DEBOUNCE_MS);
      };

      for (const relDir of ["data", "traces", "knowledge", "evals", "orgs"]) {
        const target = path.join(repoRoot, relDir);
        if (!fs.existsSync(target)) continue;
        try {
          const w = fs.watch(target, { recursive: true }, (_event, filename) => {
            if (relDir === "orgs") {
              const org = filename?.toString().split(/[\\/]/)[0];
              if (org) invalidate(org); else globalGeneration += 1;
            } else {
              invalidate("default");
              scheduleExport();
            }
          });
          w.on("error", () => {
            // Tolerate watcher errors cleanly in dev mode
          });
          watchers.push(w);
        } catch {
          // Tolerate platforms or missing subdirs without crashing dev server
        }
      }

      // Kick off an initial background export into the temp dir
      scheduleExport();

      const cleanupOnExit = () => {
        legacyExport?.kill();
        meterExport?.kill();
        for (const child of scopedChildren) child.kill();
        try { fs.rmSync(outDir, { recursive: true, force: true }); } catch { /* Abrupt termination may leave temporary files. */ }
      };
      process.once("exit", cleanupOnExit);
      server.httpServer?.on("close", () => {
        process.removeListener("exit", cleanupOnExit);
        clearInterval(priceTimer);
        closed = true;
        if (timer) {
          clearTimeout(timer);
          timer = null;
        }
        const children = [legacyExport, meterExport, ...scopedChildren].filter((child): child is ReturnType<typeof spawn> => child !== null);
        const stopped = children.map((child) => new Promise<void>((resolve) => {
          child.once("close", () => resolve());
          child.once("error", () => resolve());
          child.kill();
        }));
        void Promise.allSettled(stopped).then(() => {
          fs.rmSync(outDir, { recursive: true, force: true });
        });
        for (const w of watchers) {
          try {
            w.close();
          } catch {
            // ignore close error
          }
        }
      });

      const exports = new Map<string, Promise<string | null>>();
      const cache = new Map<string, { dest: string; generation: string; expires: number }>();
      const scopedChildren = new Set<ReturnType<typeof spawn>>();
      const reportScopedFailure = (code: string, org?: string) => {
        // Log only fixed reason codes and validated organization IDs. Never log
        // subprocess stderr, paths, request headers, or environment values.
        console.warn(`[rr-live-data] ${code}${org ? ` org=${org}` : ""}`);
      };
      const listOrgs = (): { id: string; name: string; valid: boolean }[] => {
        const raw = execFileSync(pythonExe, ["-B", "-m", "pipeline.orgs", "list"], {
          cwd: repoRoot, env, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"],
        });
        return JSON.parse(raw).filter((item: { valid: boolean }) => item.valid);
      };
      const exportOrg = (org: string): Promise<string | null> => {
        const existing = exports.get(org);
        if (existing) return existing;
        const cached = cache.get(org);
        if (cached && cached.generation === generationFor(org) && cached.expires > Date.now()) {
          return Promise.resolve(cached.dest);
        }
        const dest = cached?.dest ?? fs.mkdtempSync(path.join(outDir, `${org}-`));
        const startedGeneration = generationFor(org);
        // Keep history between exports, but never return stale files if an
        // exporter stops producing one of its other outputs.
        for (const name of fs.readdirSync(dest)) {
          if (name !== "history.jsonl") fs.rmSync(path.join(dest, name), { force: true });
        }
        const result = new Promise<string | null>((resolve) => {
          const finish = (value: string | null) => {
            // Remove before resolving so a waiter that observes a generation
            // change can immediately start a fresh export.
            exports.delete(org);
            resolve(value);
          };
          const proc = spawn(pythonExe, ["-B", "-m", "pipeline.export_ui", "--repo", repoRoot, "--org", org, "--out", dest], {
            cwd: repoRoot, env, stdio: "ignore", shell: false,
          });
          scopedChildren.add(proc);
          proc.on("error", (error) => {
            scopedChildren.delete(proc);
            reportScopedFailure(error.code === "ENOENT" ? "export_python_not_found" : "export_spawn_failed", org);
            finish(null);
          });
          proc.on("close", (code) => {
            scopedChildren.delete(proc);
            if (code === 0 && !closed) {
              cache.set(org, { dest, generation: startedGeneration, expires: Date.now() + 5000 });
              finish(dest);
            } else {
              cache.set(org, { dest, generation: "invalid", expires: 0 });
              reportScopedFailure(closed ? "export_cancelled" : `export_failed_exit_${code ?? "unknown"}`, org);
              finish(null);
            }
          });
        });
        exports.set(org, result);
        return result;
      };
      server.middlewares.use(async (req, res, next) => {
        if (req.method !== "GET" || !req.url) return next();
        const pathname = req.url.split("?")[0];
        if (pathname !== "/api/orgs" && !pathname.startsWith("/data/orgs/")) return next();
        const host = typeof req.headers.host === "string" ? req.headers.host : "";
        const origin = typeof req.headers.origin === "string" ? req.headers.origin : "";
        let originAllowed = true;
        try { if (origin) originAllowed = isAllowedHost(new URL(origin).hostname); } catch { originAllowed = false; }
        if (!host || !isAllowedHost(extractHostname(host)) || !originAllowed) {
          res.statusCode = 403; res.end(); return;
        }
        try {
          let orgs: { id: string; name: string; valid: boolean }[];
          try {
            orgs = listOrgs();
          } catch {
            reportScopedFailure("organization_list_failed");
            res.statusCode = 503;
            res.setHeader("Cache-Control", "no-store");
            res.setHeader("Content-Type", "application/json; charset=utf-8");
            res.end(JSON.stringify({ error: "organization_data_unavailable", code: "organization_list_failed" }));
            return;
          }
          res.setHeader("Cache-Control", "no-store");
          if (pathname === "/api/orgs") {
            res.setHeader("Content-Type", "application/json; charset=utf-8");
            res.end(JSON.stringify(orgs.map(({ id, name }) => ({ id, name })))); return;
          }
          const match = pathname.match(/^\/data\/orgs\/([a-z0-9][a-z0-9-]*)\/([a-zA-Z0-9._-]+\.(?:json|jsonl))$/);
          if (!match || !orgs.some((item) => item.id === match[1])) { res.statusCode = 404; res.end(); return; }
          let dest: string | null = null;
          for (let attempt = 0; attempt < 2; attempt += 1) {
            dest = await exportOrg(match[1]);
            if (dest && cache.get(match[1])?.generation === generationFor(match[1])) break;
            dest = null;
          }
          if (!dest) {
            reportScopedFailure("export_invalidated_during_request", match[1]);
            res.statusCode = 503;
            res.setHeader("Content-Type", "application/json; charset=utf-8");
            res.end(JSON.stringify({ error: "organization_data_changed_during_export", code: "export_invalidated_during_request" }));
            return;
          }
          const candidate = path.join(dest, match[2]);
          if (!fs.existsSync(candidate)) { res.statusCode = 404; res.end(); return; }
          res.setHeader("Content-Type", match[2].endsWith(".jsonl") ? "application/x-ndjson" : "application/json; charset=utf-8");
          res.end(fs.readFileSync(candidate));
        } catch {
          reportScopedFailure("organization_data_read_failed");
          res.statusCode = 503;
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.end(JSON.stringify({ error: "organization_data_unavailable", code: "organization_data_read_failed" }));
        }
      });

      server.middlewares.use((req, res, next) => {
        if (req.method !== "GET" || !req.url) {
          return next();
        }
        const pathname = req.url.split("?")[0];
        if (!pathname.startsWith("/data/")) {
          return next();
        }

        const hostHeader = typeof req.headers.host === "string" ? req.headers.host : "";
        if (!hostHeader || !isAllowedHost(extractHostname(hostHeader))) {
          res.statusCode = 403;
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify({ error: "Forbidden host" }));
          return;
        }

        const originHeader = typeof req.headers.origin === "string" ? req.headers.origin : "";
        if (originHeader) {
          let originHost = "";
          try {
            originHost = new URL(originHeader).hostname;
          } catch {
            originHost = "";
          }
          if (!originHost || !isAllowedHost(originHost)) {
            res.statusCode = 403;
            res.setHeader("Content-Type", "application/json");
            res.end(JSON.stringify({ error: "Forbidden origin" }));
            return;
          }
        }

        const rel = pathname.slice("/data/".length);
        if (!SAFE_JSON_NAME.test(rel)) {
          return next();
        }
        const candidate = path.join(outDir, rel);
        // Codex writes the last usage event after the agent's final tool call.
        if (rel === "usage.json" && !metering && Date.now() - lastMeter > 5000) {
          metering = true;
          lastMeter = Date.now();
          const meter = spawn(pythonExe, ["-B", "-m", "pipeline.usage", candidate], {
            cwd: repoRoot, env, windowsHide: true, stdio: "ignore",
          });
          meterExport = meter;
          const done = () => { metering = false; meterExport = null; };
          meter.on("error", done);
          meter.on("close", done);
        }
        if (!fs.existsSync(candidate)) {
          return next();
        }
        try {
          const content = fs.readFileSync(candidate);
          res.statusCode = 200;
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.setHeader("Cache-Control", "no-store");
          res.end(content);
        } catch {
          return next();
        }
      });
    },
  };
}
