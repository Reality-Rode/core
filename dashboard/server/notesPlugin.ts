import type { Plugin } from "vite";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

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

export default function notesPlugin(): Plugin {
  return {
    name: "notes",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (req.method !== "POST" || req.url !== "/api/notes") {
          return next();
        }

        let body = "";
        req.on("data", (chunk) => {
          body += chunk;
        });
        req.on("end", () => {
          const cwd = resolveRepoRoot();
          const pythonExe = resolvePythonExe(cwd);
          const srcDirs = [
            path.join("packages", "pipeline", "src"),
            path.join("packages", "knowledge", "src"),
            path.join("packages", "harness", "src"),
            path.join("packages", "metrics", "src"),
            path.join("packages", "closedloop", "src"),
            path.join("packages", "runtime", "src"),
          ];
          const pythonPath = srcDirs
            .map((p) => path.join(cwd, p))
            .join(path.delimiter);

          const env = { ...process.env, PYTHONPATH: pythonPath };

          const proc = spawn(pythonExe, ["-m", "pipeline.page_notes"], {
            cwd,
            env,
            stdio: ["pipe", "pipe", "pipe"],
            shell: false,
          });

          proc.stdin.write(body);
          proc.stdin.end();

          let stdout = "";
          let stderr = "";
          proc.stdout.on("data", (d) => {
            stdout += d;
          });
          proc.stderr.on("data", (d) => {
            stderr += d;
          });

          proc.on("close", (code) => {
            res.setHeader("Content-Type", "application/json");
            if (code !== 0 && stdout.trim() === "") {
              res.statusCode = 400;
              res.end(JSON.stringify({ ok: false, error: stderr }));
            } else {
              res.end(stdout);
            }
          });
        });
      });
    },
  };
}
