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
      const outDir = path.join(os.tmpdir(), `rr-live-data-${process.pid}`);
      fs.mkdirSync(outDir, { recursive: true });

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

        proc.on("error", () => {
          running = false;
          if (pending && !closed) {
            pending = false;
            runExport();
          }
        });

        proc.on("close", () => {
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

      for (const relDir of ["data", "traces", "knowledge", "evals"]) {
        const target = path.join(repoRoot, relDir);
        if (!fs.existsSync(target)) continue;
        try {
          const w = fs.watch(target, { recursive: true }, () => {
            scheduleExport();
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

      server.httpServer?.on("close", () => {
        clearInterval(priceTimer);
        closed = true;
        if (timer) {
          clearTimeout(timer);
          timer = null;
        }
        for (const w of watchers) {
          try {
            w.close();
          } catch {
            // ignore close error
          }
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
          const done = () => { metering = false; };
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
