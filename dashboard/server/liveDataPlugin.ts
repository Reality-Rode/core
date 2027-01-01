import type { Plugin, ViteDevServer } from "vite";
import { execFile, execFileSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { catalogWorker } from "./catalogWorker.ts";

const REFRESH_MS = 5000;
const MAX_SNAPSHOT_AGE_MS = 60_000;
const EXPORT_TIMEOUT_MS = 60_000;
const BACKGROUND_TIMEOUT_MS = 300_000;
const SOURCE_DEBOUNCE_MS = 10_000;
const PRICING_TIMEOUT_MS = 60_000;
const RETRY_MS = 1000;
const DEBOUNCE_MS = 400;
const PREWARM_DELAY_MS = 1500;
const KEEP_WARM_MS = 90_000;
const RENEW_AFTER_MS = 30_000;
const RECORDS_POINTER = ".records-location.json";
const SAFE_ORG_ID = /^[a-z0-9][a-z0-9-]*$/;
const ECONOMICS_REPORTS = new Set(["economics.json", "usage.json"]);
// Own the exporter's legacy JSON routes even when live data is unavailable.
const LEGACY_LIVE_JSON = new Set([
  "agents.json", "economics.json", "evals.json", "experiments.json",
  "injection_benchmark.json", "knowledge.json", "metrics.json", "proposals.json",
  "traces.json", "usage.json", "workflow.json",
]);

export function resolveRepoRoot(): string {
  const here = path.dirname(fileURLToPath(import.meta.url));
  return path.resolve(here, "..", "..");
}

// The folder the records were moved to, or null while they are in the checkout. Throws when there
// is a setting that can't be followed. The copy left in the checkout is out of date then.
function recordsHome(repoRoot: string): string | null {
  let text: string;
  try {
    text = fs.readFileSync(path.join(repoRoot, RECORDS_POINTER), "utf-8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
  const { home } = JSON.parse(text);
  if (typeof home !== "string" || !path.isAbsolute(home)) throw new Error("Unusable records setting");
  return home;
}

// Where to read saved previews. Unlike watching, this never falls back to the checkout.
export function previewsDir(repoRoot: string, org: string): string {
  const home = recordsHome(repoRoot);
  if (home !== null && !fs.existsSync(home)) throw new Error("The records folder is missing");
  const data = org === "default" ? path.join(home ?? repoRoot, home === null ? "" : "default", "data")
    : path.join(home ?? repoRoot, "orgs", org, "data");
  return path.join(data, "previews");
}

// Python validates the setting. This only finds the folders to watch.
export function recordsDir(repoRoot: string, dir: string): string {
  if (dir === "data" || dir === "orgs") {
    try {
      const home = recordsHome(repoRoot);
      if (home !== null) return dir === "data" ? path.join(home, "default", "data") : path.join(home, "orgs");
    } catch { /* Python reports a setting that can't be used. */ }
  }
  return path.join(repoRoot, dir);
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

export function resolvePythonExe(repoRoot: string): string {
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
  if (norm === "127.0.0.1" || norm === "localhost" || norm === "::1") {
    return true;
  }
  const configured = process.env.RR_DASHBOARD_HOST?.trim().toLowerCase();
  if (configured && norm === configured) {
    return true;
  }
  return false;
}

export function buildPythonPath(repoRoot: string): string {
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
export const liveOrganizationRegistries = new WeakMap<ViteDevServer, () => Promise<Organization[]>>();

type Snapshot = { dest: string; generation: number; startedAt: number; expires: number };
type Projection = { text?: string; updatedAt: number; dirty?: boolean; pending?: Promise<void> };
type ExportFailure = "export_failed" | "export_timed_out";
type ExportState = {
  usage?: ExportState;
  usageOnly?: boolean;
  catalog?: Projection;
  workflow?: Projection;
  reportRequestedAt?: number;
  generation: number;
  dirty: boolean;
  retryAt: number;
  failure?: ExportFailure;
  snapshot?: Snapshot;
  refresh?: { generation: number; done: Promise<void>; background: boolean; promote?: () => void };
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
      const readEnv: NodeJS.ProcessEnv = { ...env };
      delete readEnv.RR_WORKFLOW_OPERATOR_TOKEN;
      // A large activity history must never queue ahead of the team picker.
      const catalog = catalogWorker(pythonExe, repoRoot, readEnv);
      const activity = catalogWorker(pythonExe, repoRoot, readEnv);
      const children = new Set<ChildProcess>();
      const watchers = new Map<string, fs.FSWatcher>();
      const exports = new Map<string, ExportState>();
      let closed = false;
      let stopped: Promise<void> | undefined;
      let listGeneration = 0;
      let orgList: { rows: Organization[]; generation: number; expires: number } | undefined;
      let listRefresh: Promise<void> | undefined;
      let prewarmTimer: ReturnType<typeof setTimeout> | undefined;
      let sourceTimer: ReturnType<typeof setTimeout> | undefined;
      let sourceReady = false;
      const prewarmQueue = new Map<string, { generation: number; startup: boolean }>();

      // Windows also reports a file as changed when it is only read, because that updates its access time.
      // Without this check, an export that reads the definitions would discard its own result.
      const signatures = new Map<string, string>();
      const signature = (file: string) => {
        try {
          const found = fs.statSync(file, { bigint: true });
          return `${found.ino} ${found.size} ${found.mtimeNs}`;
        } catch { return undefined; }
      };
      const wasOnlyRead = (file: string, event: string) => {
        const before = signatures.get(file);
        const now = signature(file);
        if (now) signatures.set(file, now);
        else signatures.delete(file);
        return event === "change" && now !== undefined && now === before;
      };
      const remember = (file: string) => {
        // A known file may have an edit that is not reported yet. Its event must still find a difference.
        const now = signatures.has(file) ? undefined : signature(file);
        if (now) signatures.set(file, now);
      };
      const rememberTree = (folder: string, skip: string[] = []) => {
        let entries: fs.Dirent[] = [];
        try { entries = fs.readdirSync(folder, { withFileTypes: true }); } catch { return; }
        remember(folder);
        for (const entry of entries) {
          if (skip.includes(entry.name)) continue;
          const file = path.join(folder, entry.name);
          if (entry.isDirectory()) rememberTree(file);
          else remember(file);
        }
      };
      // Runs before anything of this organization is read, so there is no older result to protect.
      const rememberDefinitions = (org: string) => {
        if (org === "default") {
          for (const dir of ["knowledge", "evals", "templates"]) rememberTree(recordsDir(repoRoot, dir));
          remember(path.join(recordsDir(repoRoot, "data"), "teams.yaml"));
        } else {
          const folder = path.join(recordsDir(repoRoot, "orgs"), org);
          // The organization list may have read an older org.yaml, so an unknown one counts as edited.
          rememberTree(folder, ["data", "traces", "org.yaml"]);
          remember(path.join(folder, "data", "teams.yaml"));
        }
      };
      const reportFailure = (code: string, org?: string) => {
        // Subprocess errors can contain paths, environment values and private data.
        console.warn(`[rr-live-data] ${code}${org ? ` org=${org}` : ""}`);
      };
      const removeTemp = (dest: string) => {
        try { fs.rmSync(dest, { recursive: true, force: true }); }
        catch { /* Retry removal when the server closes. */ }
      };
      const startBackground = (child: ChildProcess) => {
        const setPriority = (pid: number | undefined, priority: number) => {
          if (!pid || child.exitCode != null || child.signalCode != null) return;
          try { os.setPriority(pid, priority); } catch { /* Best effort on this platform. */ }
        };
        setPriority(child.pid, os.constants.priority.PRIORITY_LOW);

        // The Windows venv launcher starts a separate interpreter. Either the
        // waiting page or the interpreter's first stdout line can arrive first.
        let waiting = false;
        let interpreter: number | undefined;
        let line = "";
        const readPid = (chunk: Buffer | string) => {
          line += chunk.toString();
          const end = line.indexOf("\n");
          if (end < 0 && line.length <= 16) return;
          child.stdout?.off("data", readPid);
          if (end < 0) return;
          const first = line.slice(0, end);
          if (!/^[1-9]\d*\r?$/.test(first)) return;
          const pid = Number(first);
          if (!Number.isSafeInteger(pid) || pid === child.pid) return;
          interpreter = pid;
          if (waiting) setPriority(pid, os.constants.priority.PRIORITY_NORMAL);
        };
        child.stdout?.on("data", readPid);
        return () => {
          if (waiting) return;
          waiting = true;
          setPriority(child.pid, os.constants.priority.PRIORITY_NORMAL);
          setPriority(interpreter, os.constants.priority.PRIORITY_NORMAL);
        };
      };
      const runPython = (args: string[], timeout: number, onStart?: (child: ChildProcess) => void) =>
        new Promise<string>((resolve, reject) => {
          const child = execFile(pythonExe, ["-B", "-m", ...args], {
            cwd: repoRoot, env, windowsHide: true, timeout, killSignal: "SIGKILL",
          }, (error, stdout) => {
            if (error) reject(error);
            else resolve(stdout);
          });
          children.add(child);
          onStart?.(child);
          child.once("close", () => children.delete(child));
        });

      const listOrgs = async () => {
        for (let attempt = 0; attempt < 2 && !closed; attempt += 1) {
          const generation = listGeneration;
          if (orgList?.generation === generation && orgList.expires > Date.now()) return orgList.rows;
          listRefresh ??= catalog.request("orgs", "default")
            .then((raw) => {
              const rows = (raw as (Organization & { valid?: boolean })[])
                .filter(({ valid, id, name }) => (valid === undefined || valid === true) && typeof id === "string" &&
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
      liveOrganizationRegistries.set(server, listOrgs);

      const exportState = (org: string) => {
        let state = exports.get(org);
        if (!state) {
          rememberDefinitions(org);
          state = { generation: 0, dirty: false, retryAt: 0 };
          exports.set(org, state);
        }
        return state;
      };
      const readProjection = async (org: string, state: ExportState, kind: "catalog" | "workflow"): Promise<string | undefined> => {
        const entry: Projection = state[kind] ??= { updatedAt: 0 };
        const age = Date.now() - entry.updatedAt;
        const refreshAfterPending = kind === "workflow" && entry.dirty && entry.pending;
        if (entry.text && !entry.pending && !entry.dirty && age < REFRESH_MS) return entry.text;
        if (!entry.pending) {
          entry.dirty = false;
          const worker = kind === "catalog" ? catalog : activity;
          entry.pending = worker.request(kind, org).then(data => {
            if (state[kind] !== entry || closed) return;
            entry.text = JSON.stringify(data);
            entry.updatedAt = Date.now();
          }).catch(() => reportFailure("interactive_read_failed", org))
            .finally(() => { entry.pending = undefined; });
        }
        // Only serve a previous result from this exact generation. Definitions,
        // team ownership or org changes discard both cache and pending result.
        // Trace detail reads history only once. Wait for a requested activity
        // refresh here while the independent team picker remains interactive.
        if (kind === "workflow" || !entry.text || age >= MAX_SNAPSHOT_AGE_MS) await entry.pending;
        if (refreshAfterPending && !closed && state[kind] === entry) return readProjection(org, state, kind);
        if (state[kind] === entry && Date.now() - entry.updatedAt < MAX_SNAPSHOT_AGE_MS) return entry.text;
      };

      const refreshExport = (org: string, state: ExportState, background = false) => {
        if (state.refresh || closed) return state.refresh?.done;
        const { generation } = state;
        let promote: (() => void) | undefined;
        const startedAt = Date.now();
        state.dirty = false;
        const done = (async () => {
          let stage: string | undefined;
          try {
            stage = fs.mkdtempSync(path.join(outDir, `${org}-`));
            const previous = state.snapshot?.dest;
            const history = !state.usageOnly && previous && path.join(previous, "history.jsonl");
            if (history && fs.existsSync(history)) fs.copyFileSync(history, path.join(stage, "history.jsonl"));
            const options = ["--repo", repoRoot, "--org", org, "--out", stage];
            // The built-in controls test the code, so this server keeps their passing results between exports.
            await runPython(state.usageOnly
              ? ["pipeline.export_ui", ...options, "--usage-only", "--include-economics", "--keep-receipts"]
              : ["pipeline.control_reuse", path.join(outDir, "controls"), ...options, "--skip-usage"],
              background ? BACKGROUND_TIMEOUT_MS : EXPORT_TIMEOUT_MS,
              background ? child => { promote = startBackground(child); } : undefined);
            if (state.usageOnly) {
              for (const filename of ECONOMICS_REPORTS) {
                if (!fs.statSync(path.join(stage, filename), { throwIfNoEntry: false })?.isFile()) {
                  throw new Error("Incomplete economics export");
                }
              }
            }
            if (!closed && state.generation === generation) {
              state.snapshot = { dest: stage, generation, startedAt, expires: Date.now() + REFRESH_MS };
              state.failure = undefined;
              stage = undefined;
              if (previous) removeTemp(previous);
            }
          } catch (error) {
            if (!closed) {
              const subprocess = error as { code?: unknown; killed?: boolean; signal?: string } | null;
              const failure = subprocess?.code == null && subprocess?.killed && subprocess.signal === "SIGKILL"
                ? "export_timed_out" : "export_failed";
              if (state.generation === generation) {
                if (background) {
                  state.failure = undefined;
                  state.retryAt = 0;
                } else state.failure = failure;
              }
              reportFailure(failure, org);
            }
          } finally {
            if (stage) removeTemp(stage);
            if (!background && state.generation === generation) state.retryAt = Date.now() + RETRY_MS;
          }
        })().finally(() => {
          state.refresh = undefined;
          if (state.dirty) scheduleRefresh(org, state);
          // Let waiting pages start their normal export first if this attempt failed.
          if (sourceReady) void done.then(refreshSourcesWhenIdle);
        });
        state.refresh = { generation, done, background, promote };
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
      const exportRunning = (includeUsage: boolean) =>
        [...exports.values()].some(state => state.refresh || (includeUsage && state.usage?.refresh));
      const refreshSourcesWhenIdle = () => {
        if (closed || !sourceReady || exportRunning(true)) return;
        sourceReady = false;
        void refreshExport("default", exportState("default"), true);
      };
      const schedulePrewarm = () => {
        if (closed || prewarmTimer || !prewarmQueue.size) return;
        prewarmTimer = setTimeout(() => {
          prewarmTimer = undefined;
          const [org, { generation, startup }] = prewarmQueue.entries().next().value!;
          if (exportRunning(startup)) return schedulePrewarm();
          prewarmQueue.delete(org);
          const state = exports.get(org);
          const stillRegistered = org === "default" ||
            (orgList?.generation === listGeneration && orgList.rows.some(row => row.id === org));
          if (state && stillRegistered && state.generation === generation &&
              (state.snapshot?.generation !== generation ||
               Date.now() - state.snapshot.startedAt >= RENEW_AFTER_MS) && state.retryAt <= Date.now()) {
            void refreshExport(org, state, startup);
          }
          schedulePrewarm();
        }, PREWARM_DELAY_MS);
      };
      const prewarm = (org: string, state: ExportState, startup = false) => {
        if (!state.refresh && (state.snapshot?.generation !== state.generation ||
                               Date.now() - state.snapshot.startedAt >= RENEW_AFTER_MS)) {
          prewarmQueue.set(org, {
            generation: state.generation,
            startup: startup || !!prewarmQueue.get(org)?.startup,
          });
          schedulePrewarm();
        }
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
          const running = state.refresh;
          if (running?.background) {
            running.promote?.();
            await running.done;
            if (currentSnapshot(state)) return;
          } else if (running && running.generation !== generation) await running.done;
          if (state.generation === generation && state.retryAt <= Date.now()) await refreshExport(org, state);
        }
      };

      const invalidate = (state: ExportState, discardHistory = false) => {
        if (state.usage) invalidate(state.usage, discardHistory);
        state.generation += 1;
        state.catalog = undefined;
        state.workflow = undefined;
        state.retryAt = 0;
        state.failure = undefined;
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
          if (state.workflow) state.workflow.dirty = true;
          for (const source of [state, state.usage]) {
            if (!source?.reportRequestedAt || Date.now() - source.reportRequestedAt >= KEEP_WARM_MS) continue;
            source.dirty = true;
            scheduleRefresh(org, source);
          }
        }
      };
      const onChange = (dir: string, filename: string, event = "rename") => {
        // The owner's project board, saved previews, chat names and waiting chats are not telemetry.
        if (/(?:^|[\\/])data[\\/](?:project-board|previews|waiting|chat-names)(?:[\\/]|$)/.test(`${dir}/${filename}`)) return;
        // Windows also reports parent folders as changed. Their entries report themselves.
        if (dir === "orgs" && event === "change" && /^[^\\/]+(?:[\\/]data)?$/.test(filename)) return;
        // Numeric receipt files are exporter cache artifacts, not telemetry.
        if (/(?:^|[\\/])data[\\/]experiments[\\/]usage(?:[\\/]|$)/.test(`${dir}/${filename}`)) return;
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
      const watchedDirs = ["data", "traces", "knowledge", "evals", "orgs", "templates"];
      const watch = (dir: string, listener: (event: string, filename: string) => void) => {
        watchers.get(dir)?.close();
        watchers.delete(dir);
        try {
          const folder = recordsDir(repoRoot, dir);
          const watcher = fs.watch(folder, { recursive: Boolean(dir) }, (event, filename) => {
            const name = filename?.toString() ?? "";
            if (dir && name && wasOnlyRead(path.join(folder, name), event)) return;
            listener(event, name);
          });
          watcher.on("error", () => {
            if (closed || watchers.get(dir) !== watcher) return;
            watcher.close();
            watchers.delete(dir);
            if (dir && dir !== "packages") onChange(dir, "");
          });
          watchers.set(dir, watcher);
        } catch {
          // Directories may be absent. The root watcher notices their creation.
        }
      };
      for (const dir of watchedDirs) watch(dir, (event, filename) => onChange(dir, filename, event));
      const watchSources = () => {
        const packages = path.join(repoRoot, "packages");
        try {
          for (const pkg of fs.readdirSync(packages)) rememberTree(path.join(packages, pkg, "src"));
        } catch { /* A checkout may have no packages yet. */ }
        watch("packages", (event, filename) => {
          const parts = filename.split(/[\\/]/);
          if (closed || parts[1] !== "src" || parts.includes("__pycache__") || filename.endsWith(".pyc")) return;
          // Ignore parent directory notifications from bytecode writes.
          if (event === "change") {
            try { if (fs.statSync(path.join(packages, filename)).isDirectory()) return; }
            catch { /* A deleted file still counts as a change. */ }
          }
          sourceReady = false;
          clearTimeout(sourceTimer);
          sourceTimer = setTimeout(() => {
            sourceReady = true;
            refreshSourcesWhenIdle();
          }, SOURCE_DEBOUNCE_MS);
        });
      };
      watchSources();
      // The organization list reads every manifest.
      try {
        for (const org of fs.readdirSync(recordsDir(repoRoot, "orgs"))) {
          remember(path.join(recordsDir(repoRoot, "orgs"), org, "org.yaml"));
        }
      } catch { /* There are no named organizations yet. */ }
      watch("", (event, filename) => {
        if (filename === RECORDS_POINTER) {
          for (const dir of ["data", "orgs"]) {
            onChange(dir, "");
            watch(dir, (childEvent, child) => onChange(dir, child, childEvent));
          }
        }
        if (event === "rename" && filename === "packages") watchSources();
        if (event === "rename" && watchedDirs.includes(filename)) {
          onChange(filename, "");
          watch(filename, (childEvent, child) => onChange(filename, child, childEvent));
        }
      });

      const refreshPrices = () => { void runPython(["pipeline.pricing"], PRICING_TIMEOUT_MS).catch(() => {}); };
      refreshPrices();
      const priceTimer = setInterval(refreshPrices, 60 * 60 * 1000);
      prewarm("default", exportState("default"), true);
      const renewTimer = setInterval(() => {
        for (const [org, state] of exports) {
          if (state.reportRequestedAt && Date.now() - state.reportRequestedAt < KEEP_WARM_MS) prewarm(org, state);
        }
      }, 5000);

      const cleanupOnExit = () => {
        catalog.close();
        activity.close();
        for (const child of children) child.kill("SIGKILL");
        removeTemp(outDir);
      };
      process.once("exit", cleanupOnExit);
      stop = () => {
        if (stopped) return stopped;
        closed = true;
        liveOrganizationRegistries.delete(server);
        catalog.close();
        activity.close();
        process.removeListener("exit", cleanupOnExit);
        clearInterval(priceTimer);
        clearInterval(renewTimer);
        clearTimeout(prewarmTimer);
        clearTimeout(sourceTimer);
        prewarmQueue.clear();
        for (const state of exports.values()) {
          clearTimeout(state.timer);
          clearTimeout(state.usage?.timer);
        }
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
            const reports = exportState(org);
            const state = ECONOMICS_REPORTS.has(name)
              ? reports.usage ??= { usageOnly: true, generation: 0, dirty: false, retryAt: 0 }
              : reports;
            const generation = state.generation;
            if (name === "catalog.json" || name === "workflow.json") {
              const text = await readProjection(org, state, name === "catalog.json" ? "catalog" : "workflow");
              if (state.generation !== generation || (org !== "default" && validatedGeneration !== listGeneration)) continue;
              if (!text) return fail("organization_data_unavailable", "interactive_read_failed");
              res.setHeader("Content-Type", "application/json; charset=utf-8");
              res.end(text);
              if (name === "catalog.json") prewarm(org, state);
              return;
            }
            state.reportRequestedAt = Date.now();
            await refreshIfNeeded(org, state);
            if (state.generation !== generation || (org !== "default" && validatedGeneration !== listGeneration)) continue;
            const snapshot = currentSnapshot(state);
            if (!snapshot) {
              fail("organization_data_unavailable", state.failure ?? "export_unavailable");
              return;
            }
            const candidate = path.join(snapshot.dest, name);
            if (!fs.existsSync(candidate)) {
              res.statusCode = 404; res.end(); return;
            }
            res.setHeader("Content-Type", name.endsWith(".jsonl") ? "application/x-ndjson" : "application/json; charset=utf-8");
            res.end(fs.readFileSync(candidate));
            return;
          }
          reportFailure("export_invalidated_during_request", org);
          fail("organization_data_changed_during_export", "export_invalidated_during_request");
        } catch {
          reportFailure("organization_data_read_failed");
          fail("organization_data_unavailable", "organization_data_read_failed");
        }
      });
    },
  };
}
