import type { Plugin } from "vite";
import { execFile, execFileSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const REFRESH_MS = 5000;
const MAX_SNAPSHOT_AGE_MS = 60_000;
const EXPORT_TIMEOUT_MS = 30_000;
const ORG_LIST_TIMEOUT_MS = 10_000;
const PRICING_TIMEOUT_MS = 60_000;
const RETRY_MS = 1000;
const DEBOUNCE_MS = 400;
const SAFE_ORG_ID = /^[a-z0-9][a-z0-9-]*$/;
// Own the exporter's legacy JSON routes even when live data is unavailable.
const LEGACY_LIVE_JSON = new Set([
  "agents.json", "economics.json", "evals.json", "experiments.json",
  "injection_benchmark.json", "knowledge.json", "metrics.json", "proposals.json",
  "traces.json", "usage.json", "workflow.json",
]);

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

type Organization = { id: string; name: string };
type Snapshot = { dest: string; generation: number; startedAt: number; expires: number };
type ExportState = {
  generation: number;
  dirty: boolean;
  retryAt: number;
  snapshot?: Snapshot;
  refresh?: { generation: number; done: Promise<void> };
  timer?: ReturnType<typeof setTimeout>;
};

export default function liveDataPlugin(): Plugin {
  let stop: (() => Promise<void>) | undefined;
  return {
    name: "rr-live-data",
    apply: "serve",
    closeBundle() {
      return stop?.();
    },
    configureServer(server) {
      const repoRoot = resolveRepoRoot();
      const outDir = fs.mkdtempSync(path.join(os.tmpdir(), "rr-live-data-"));
      const pythonExe = resolvePythonExe(repoRoot);
      const env = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot) };
      const children = new Set<ChildProcess>();
      const watchers = new Map<string, fs.FSWatcher>();
      const exports = new Map<string, ExportState>();
      let closed = false;
      let stopped: Promise<void> | undefined;
      let listGeneration = 0;
      let orgList: { rows: Organization[]; generation: number; expires: number } | undefined;
      let listRefresh: Promise<void> | undefined;

      const reportFailure = (code: string, org?: string) => {
        // Subprocess errors can contain paths, environment values and private data.
        console.warn(`[rr-live-data] ${code}${org ? ` org=${org}` : ""}`);
      };
      const removeTemp = (dest: string) => {
        try { fs.rmSync(dest, { recursive: true, force: true }); }
        catch { /* Retry removal when the server closes. */ }
      };
      const runPython = (args: string[], timeout: number) =>
        new Promise<string>((resolve, reject) => {
          const child = execFile(pythonExe, ["-B", "-m", ...args], {
            cwd: repoRoot, env, windowsHide: true, timeout, killSignal: "SIGKILL",
          }, (error, stdout) => {
            if (error) reject(error);
            else resolve(stdout);
          });
          children.add(child);
          child.once("close", () => children.delete(child));
        });

      const listOrgs = async () => {
        for (let attempt = 0; attempt < 2 && !closed; attempt += 1) {
          const generation = listGeneration;
          if (orgList?.generation === generation && orgList.expires > Date.now()) return orgList.rows;
          listRefresh ??= runPython(["pipeline.orgs", "list"], ORG_LIST_TIMEOUT_MS)
            .then((raw) => {
              const rows = (JSON.parse(raw) as (Organization & { valid: boolean })[])
                .filter(({ valid, id, name }) => valid === true && typeof id === "string" &&
                  SAFE_ORG_ID.test(id) && typeof name === "string")
                .map(({ id, name }) => ({ id, name }));
              if (!closed && generation === listGeneration) {
                const ids = new Set(rows.map(({ id }) => id));
                for (const [id, state] of exports) {
                  if (id !== "default" && !ids.has(id)) invalidate(state, true);
                }
                orgList = { rows, generation, expires: Date.now() + REFRESH_MS };
              }
            })
            .finally(() => { listRefresh = undefined; });
          await listRefresh;
          if (orgList?.generation === listGeneration && !closed) return orgList.rows;
        }
        throw new Error("Organization list invalidated");
      };

      const exportState = (org: string) => {
        let state = exports.get(org);
        if (!state) {
          state = { generation: 0, dirty: false, retryAt: 0 };
          exports.set(org, state);
        }
        return state;
      };
      const refreshExport = (org: string, state: ExportState) => {
        if (state.refresh || closed) return state.refresh?.done;
        const { generation } = state;
        const startedAt = Date.now();
        state.dirty = false;
        const done = (async () => {
          let stage: string | undefined;
          try {
            stage = fs.mkdtempSync(path.join(outDir, `${org}-`));
            const previous = state.snapshot?.dest;
            const history = previous && path.join(previous, "history.jsonl");
            if (history && fs.existsSync(history)) fs.copyFileSync(history, path.join(stage, "history.jsonl"));
            await runPython(["pipeline.export_ui", "--repo", repoRoot, "--org", org, "--out", stage], EXPORT_TIMEOUT_MS);
            if (!closed && state.generation === generation) {
              state.snapshot = { dest: stage, generation, startedAt, expires: Date.now() + REFRESH_MS };
              stage = undefined;
              if (previous) removeTemp(previous);
            }
          } catch {
            if (!closed) reportFailure("export_failed", org);
          } finally {
            if (stage) removeTemp(stage);
            if (state.generation === generation) state.retryAt = Date.now() + RETRY_MS;
          }
        })().finally(() => {
          state.refresh = undefined;
          if (state.dirty) scheduleRefresh(org, state);
        });
        state.refresh = { generation, done };
        return done;
      };
      const scheduleRefresh = (org: string, state: ExportState) => {
        if (closed || state.refresh || state.timer) return;
        if (org !== "default" && state.snapshot?.generation !== state.generation) return;
        state.timer = setTimeout(() => {
          state.timer = undefined;
          if (state.dirty) void refreshExport(org, state);
        }, Math.max(DEBOUNCE_MS, state.retryAt - Date.now()));
      };
      const currentSnapshot = (state: ExportState) => {
        const snapshot = state.snapshot;
        if (snapshot?.generation === state.generation &&
            Date.now() - snapshot.startedAt < MAX_SNAPSHOT_AGE_MS) return snapshot;
      };
      const refreshIfNeeded = async (org: string, state: ExportState) => {
        const snapshot = currentSnapshot(state);
        if (snapshot) {
          // A telemetry write during export triggers a subsequent refresh, but
          // does not discard the finished snapshot or delay this request.
          if ((state.dirty || snapshot.expires <= Date.now()) && state.retryAt <= Date.now()) {
            void refreshExport(org, state);
          }
        } else {
          const { generation } = state;
          if (state.refresh && state.refresh.generation !== generation) await state.refresh.done;
          if (state.generation === generation && state.retryAt <= Date.now()) await refreshExport(org, state);
        }
      };

      const invalidate = (state: ExportState, discardHistory = false) => {
        state.generation += 1;
        state.retryAt = 0;
        state.dirty = false;
        clearTimeout(state.timer);
        state.timer = undefined;
        if (discardHistory && state.snapshot) {
          removeTemp(state.snapshot.dest);
          state.snapshot = undefined;
        }
      };
      const markDirty = (org: string) => {
        const state = exports.get(org);
        if (state) {
          state.dirty = true;
          scheduleRefresh(org, state);
        }
      };
      const onChange = (dir: string, filename: string) => {
        if (dir === "data" || dir === "traces") {
          if (dir === "data" && filename === "teams.yaml") {
            const state = exports.get("default");
            if (state) invalidate(state);
          }
          markDirty("default");
        } else if (dir === "orgs") {
          const [org, section, file] = filename.split(/[\\/]/);
          if (file && (section === "data" || section === "traces")) {
            if (section === "data" && file === "teams.yaml") {
              const state = exports.get(org);
              if (state) invalidate(state);
            }
            markDirty(org);
            return;
          }
          listGeneration += 1;
          if (org && section) {
            const state = exports.get(org);
            if (state) invalidate(state);
          } else {
            // A directory rename (including a case-only change) can change
            // which IDs are valid. A replacement must not inherit history.
            for (const [id, state] of exports) {
              if (id !== "default") invalidate(state, !org || id === org.toLowerCase());
            }
          }
        } else {
          const state = exports.get("default");
          if (state) invalidate(state);
          markDirty("default");
        }
      };
      const watchedDirs = ["data", "traces", "knowledge", "evals", "orgs"];
      const watch = (dir: string, listener: (event: string, filename: string) => void) => {
        watchers.get(dir)?.close();
        watchers.delete(dir);
        try {
          const watcher = fs.watch(path.join(repoRoot, dir), { recursive: Boolean(dir) }, (event, filename) => {
            listener(event, filename?.toString() ?? "");
          });
          watcher.on("error", () => {
            if (closed || watchers.get(dir) !== watcher) return;
            watcher.close();
            watchers.delete(dir);
            if (dir) onChange(dir, "");
          });
          watchers.set(dir, watcher);
        } catch {
          // Directories may be absent. The root watcher notices their creation.
        }
      };
      for (const dir of watchedDirs) watch(dir, (_event, filename) => onChange(dir, filename));
      watch("", (event, filename) => {
        if (event === "rename" && watchedDirs.includes(filename)) {
          onChange(filename, "");
          watch(filename, (_event, child) => onChange(filename, child));
        }
      });

      const refreshPrices = () => { void runPython(["pipeline.pricing"], PRICING_TIMEOUT_MS).catch(() => {}); };
      refreshPrices();
      const priceTimer = setInterval(refreshPrices, 60 * 60 * 1000);
      void refreshExport("default", exportState("default"));

      const cleanupOnExit = () => {
        for (const child of children) child.kill("SIGKILL");
        removeTemp(outDir);
      };
      process.once("exit", cleanupOnExit);
      stop = () => {
        if (stopped) return stopped;
        closed = true;
        process.removeListener("exit", cleanupOnExit);
        clearInterval(priceTimer);
        for (const state of exports.values()) clearTimeout(state.timer);
        for (const watcher of watchers.values()) watcher.close();
        const stops = [...children].map((child) => new Promise<void>((resolve) => {
          child.once("close", () => resolve());
          child.kill("SIGKILL");
        }));
        stopped = Promise.all(stops).then(() => removeTemp(outDir));
        return stopped;
      };
      server.httpServer?.once("close", stop);

      server.middlewares.use(async (req, res, next) => {
        if (req.method !== "GET" || !req.url) return next();
        const pathname = req.url.split("?")[0];
        const orgListRequest = pathname === "/api/orgs";
        if (!orgListRequest && !pathname.startsWith("/data/")) return next();
        const scoped = pathname.startsWith("/data/orgs/");
        const host = typeof req.headers.host === "string" ? req.headers.host : "";
        const origin = typeof req.headers.origin === "string" ? req.headers.origin : "";
        const hostAllowed = Boolean(host) && isAllowedHost(extractHostname(host));
        let originAllowed = true;
        try { if (origin) originAllowed = isAllowedHost(new URL(origin).hostname); } catch { originAllowed = false; }
        if (!hostAllowed || !originAllowed) {
          res.statusCode = 403;
          if (orgListRequest || scoped) { res.end(); return; }
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify({ error: hostAllowed ? "Forbidden origin" : "Forbidden host" }));
          return;
        }
        const legacyName = pathname.slice("/data/".length);
        const legacy = LEGACY_LIVE_JSON.has(legacyName);
        if (!legacy && !orgListRequest && !scoped) return next();
        const fail = (error: string, code: string) => {
          res.statusCode = 503;
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.end(JSON.stringify({ error, code }));
        };
        const validatedOrgs = async () => {
          try {
            return await listOrgs();
          } catch {
            reportFailure("organization_list_failed");
            fail("organization_data_unavailable", "organization_list_failed");
          }
        };

        res.setHeader("Cache-Control", "no-store");
        try {
          if (orgListRequest) {
            const orgs = await validatedOrgs();
            if (orgs) {
              res.setHeader("Content-Type", "application/json; charset=utf-8");
              res.end(JSON.stringify(orgs));
            }
            return;
          }
          const match = pathname.match(/^\/data\/orgs\/([a-z0-9][a-z0-9-]*)\/([a-zA-Z0-9._-]+\.(?:json|jsonl))$/);
          if (!legacy && !match) { res.statusCode = 404; res.end(); return; }
          const org = match?.[1] ?? "default";
          const name = match?.[2] ?? legacyName;
          for (let attempt = 0; attempt < 2; attempt += 1) {
            const validatedGeneration = listGeneration;
            if (org !== "default") {
              const orgs = await validatedOrgs();
              if (!orgs) return;
              if (validatedGeneration !== listGeneration) continue;
              if (!orgs.some((item) => item.id === org)) { res.statusCode = 404; res.end(); return; }
            }
            const state = exportState(org);
            const generation = state.generation;
            await refreshIfNeeded(org, state);
            if (state.generation !== generation || (org !== "default" && validatedGeneration !== listGeneration)) continue;
            const snapshot = currentSnapshot(state);
            if (!snapshot) break;
            const candidate = path.join(snapshot.dest, name);
            if (!fs.existsSync(candidate)) {
              res.statusCode = 404; res.end(); return;
            }
            res.setHeader("Content-Type", name.endsWith(".jsonl") ? "application/x-ndjson" : "application/json; charset=utf-8");
            res.end(fs.readFileSync(candidate));
            return;
          }
          fail("organization_data_changed_during_export", "export_invalidated_during_request");
        } catch {
          reportFailure("organization_data_read_failed");
          fail("organization_data_unavailable", "organization_data_read_failed");
        }
      });
    },
  };
}
