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

      let timer: ReturnType<typeof setTimeout> | null = null;
      let running = false;
      let pending = false;
      let closed = false;
      const watchers: fs.FSWatcher[] = [];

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

      for (const relDir of ["data", "traces"]) {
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
        const rel = pathname.slice("/data/".length);
        if (!SAFE_JSON_NAME.test(rel)) {
          return next();
        }
        const candidate = path.join(outDir, rel);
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
