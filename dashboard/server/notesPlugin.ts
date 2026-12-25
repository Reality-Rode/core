import type { Plugin } from "vite";
import { spawn } from "child_process";
import path from "node:path";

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
          const pythonExe =
            "D:\\reality-rode\\core\\.venv\\Scripts\\python.exe";
          const cwd = "D:\\reality-rode\\core";
          const srcDirs = [
            "packages/pipeline/src",
            "packages/knowledge/src",
            "packages/harness/src",
            "packages/metrics/src",
            "packages/closedloop/src",
            "packages/runtime/src",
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
