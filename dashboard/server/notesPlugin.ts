import type { Plugin } from "vite";
import { execFileSync, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const MAX_BODY_BYTES = 65536;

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

export default function notesPlugin(): Plugin {
  const bootToken = crypto.randomBytes(32).toString("hex");

  return {
    name: "notes",
    apply: "serve",
    transformIndexHtml(html) {
      return {
        html,
        tags: [
          {
            tag: "meta",
            attrs: { name: "rr-notes-token", content: bootToken },
            injectTo: "head",
          },
        ],
      };
    },
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const scoped = (req.url || "").match(/^\/api\/orgs\/([^/]+)\/notes$/);
        if (req.method !== "POST" || (req.url !== "/api/notes" && !scoped)) {
          return next();
        }

        const hostHeader = typeof req.headers.host === "string" ? req.headers.host : "";
        if (!hostHeader || !isAllowedHost(extractHostname(hostHeader))) {
          res.statusCode = 403;
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify({ ok: false, error: "Forbidden host" }));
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
            res.end(JSON.stringify({ ok: false, error: "Forbidden origin" }));
            return;
          }
        }

        const authHeader =
          typeof req.headers.authorization === "string" ? req.headers.authorization : undefined;
        if (!verifyBearerToken(authHeader, bootToken)) {
          res.statusCode = 401;
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify({ ok: false, error: "Unauthorized" }));
          return;
        }

        const org = scoped?.[1] ?? "default";
        if (scoped) {
          if (!/^[a-z0-9][a-z0-9-]*$/.test(org)) {
            res.statusCode = 404; res.end(JSON.stringify({ ok: false, error: "Organization not found" })); return;
          }
          const cwd = resolveRepoRoot();
          const srcDirs = ["pipeline", "knowledge", "harness", "metrics", "closedloop", "runtime"].map((p) => path.join(cwd, "packages", p, "src"));
          try {
            const output = execFileSync(resolvePythonExe(cwd), ["-B", "-m", "pipeline.orgs", "list"], {
              cwd, env: { ...process.env, PYTHONPATH: srcDirs.join(path.delimiter) }, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"],
            });
            const orgs = JSON.parse(output) as { id: string; valid: boolean }[];
            if (!orgs.some((item) => item.id === org && item.valid)) {
              res.statusCode = 404; res.end(JSON.stringify({ ok: false, error: "Organization not found" })); return;
            }
          } catch {
            res.statusCode = 503; res.end(JSON.stringify({ ok: false, error: "Organization registry unavailable" })); return;
          }
        }

        const chunks: Buffer[] = [];
        let totalBytes = 0;
        let tooLarge = false;

        req.on("data", (chunk: Buffer | string) => {
          if (tooLarge) return;
          const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk, "utf-8");
          totalBytes += buf.length;
          if (totalBytes > MAX_BODY_BYTES) {
            tooLarge = true;
            res.statusCode = 413;
            res.setHeader("Content-Type", "application/json");
            res.end(JSON.stringify({ ok: false, error: "Payload too large" }));
            req.resume();
            return;
          }
          chunks.push(buf);
        });

        req.on("end", () => {
          if (tooLarge) return;
          const body = Buffer.concat(chunks).toString("utf-8");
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
          const pythonPath = srcDirs.map((p) => path.join(cwd, p)).join(path.delimiter);
          const env = { ...process.env, PYTHONPATH: pythonPath };

          const proc = spawn(pythonExe, ["-B", "-m", "pipeline.page_notes", "--repo", cwd, "--org", org], {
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
