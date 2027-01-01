import type { Plugin, ViteDevServer } from "vite";
import type { ServerResponse } from "node:http";
import { isAuthoringEnabled, isLoopbackRemoteAddress, isResolvedServerHostLoopback } from "./authoringPlugin.ts";
import { jsonWorker } from "./panelWorker.ts";
import {
  buildPythonPath, extractHostname, isAllowedHost, liveOrganizationRegistries, resolvePythonExe, resolveRepoRoot,
} from "./liveDataPlugin.ts";

// The first read parses every record once, which can take a while.
const TIMEOUT_MS = 120_000;
const ROUTE = /^\/api\/orgs\/([^/]+)\/projects(?:\/(items|needs|sessions))?$/;
const QUEUE_LIMIT = 32;
const ORG_ID = /^[a-z0-9][a-z0-9-]*$/;

type Reply = { notFound?: boolean; error?: string; unchanged?: boolean; version?: string; reading?: object };

export type SaveReply = { ok: boolean; error?: string; revision?: number; feature_id?: string };
// The authoring plugin saves through the reader that already holds each organization's records.
export const projectBoardSavers = new WeakMap<ViteDevServer, (org: string, request: object) => Promise<SaveReply>>();
// Filled by the showcase plugin. Asking for a pickup returns at once.
export const showcaseSavers = new WeakMap<ViteDevServer, (org: string, request: object) => Promise<SaveReply>>();
export const showcasePickups = new WeakMap<ViteDevServer, (org: string) => void>();
// Filled by the sample plugin. Starts or stops the one running sample for the page at this origin.
export type SampleReply = { ok: boolean; error?: string; run?: string; url?: string };
export const sampleRunners = new WeakMap<ViteDevServer, (org: string, request: object, origin: string) => Promise<SampleReply>>();

type Job = { payload: object; resolve: (value: unknown) => void; reject: (reason: unknown) => void };

export default function projectBoardPlugin(): Plugin {
  let hostIsLoopback = true;
  let stop: (() => void) | undefined;
  return {
    name: "rr-project-board",
    apply: "serve",
    configResolved(config) {
      hostIsLoopback = isResolvedServerHostLoopback(config.server?.host);
    },
    closeBundle() {
      stop?.();
    },
    configureServer(server) {
      const repoRoot = resolveRepoRoot();
      const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot) };
      delete env.RR_WORKFLOW_OPERATOR_TOKEN;
      const worker = jsonWorker(resolvePythonExe(repoRoot), repoRoot, env, ["-m", "pipeline.project_board", "serve"]);
      // The worker gets one request at a time, so a save only waits for the read already running.
      const saves: Job[] = [];
      const reads: Job[] = [];
      let busy = false;
      const pump = () => {
        const job = busy ? undefined : saves.shift() ?? reads.shift();
        if (!job) return;
        busy = true;
        worker.request(job.payload, TIMEOUT_MS).then(job.resolve, job.reject).finally(() => {
          busy = false;
          pump();
        });
      };
      const enqueue = (queue: Job[], payload: object) => new Promise<unknown>((resolve, reject) => {
        if (queue.length >= QUEUE_LIMIT) return reject(new Error("Project board is busy"));
        queue.push({ payload, resolve, reject });
        pump();
      });
      projectBoardSavers.set(server, (org, request) =>
        enqueue(saves, { kind: "save", org, request }) as Promise<SaveReply>);
      const pending = new Map<string, Promise<unknown>>();
      const read = (payload: object) => {
        const key = JSON.stringify(payload);
        let reply = pending.get(key);
        if (!reply) {
          reply = enqueue(reads, payload).finally(() => pending.delete(key));
          pending.set(key, reply);
        }
        return reply as Promise<Reply>;
      };
      stop = () => {
        projectBoardSavers.delete(server);
        worker.close();
      };
      server.httpServer?.once("close", stop);

      const send = (res: ServerResponse, status: number, body?: unknown) => {
        res.statusCode = status;
        if (body === undefined) return res.end();
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.end(JSON.stringify(body));
      };

      server.middlewares.use(async (req, res, next) => {
        // Parsing the whole address can throw, for example on "//".
        const [rawPath, ...query] = (req.url ?? "/").split("?");
        const route = rawPath.match(ROUTE);
        if (req.method !== "GET" || !route) return next();
        res.setHeader("Cache-Control", "no-store");
        // A Host header can claim anything. The page reads this 404 as a copy without the service.
        if (!hostIsLoopback || !isAuthoringEnabled() || !isLoopbackRemoteAddress(req.socket?.remoteAddress)) return send(res, 404);
        const host = typeof req.headers.host === "string" ? req.headers.host : "";
        let allowed = Boolean(host) && isAllowedHost(extractHostname(host));
        try {
          if (req.headers.origin) allowed &&= isAllowedHost(new URL(req.headers.origin).hostname);
        } catch {
          allowed = false;
        }
        if (!allowed) return send(res, 403);

        const [, org, part] = route;
        const items = part === "items";
        const params = new URLSearchParams(query.join("?"));
        const feature = params.get("feature");
        const unsorted = params.get("unsorted");
        if (!ORG_ID.test(org) || (items && !feature === !unsorted)) return send(res, 404);
        const unavailable = (code: string, error = "Projects are unavailable. Try again.") =>
          send(res, 503, { error, code });
        try {
          if (org !== "default") {
            const orgs = await liveOrganizationRegistries.get(server)?.();
            if (!orgs) return unavailable("organization_list_failed");
            if (!orgs.some(item => item.id === org)) return send(res, 404);
          }
          const version = req.headers["if-none-match"]?.replace(/^W\//, "").replace(/^"(.*)"$/, "$1");
          const data = await read(items
            ? { kind: "items", org, ...(feature ? { feature } : { unsorted }) }
            : { kind: part ?? "index", org, ...(version ? { version } : {}) });
          if (data.notFound) return send(res, 404);
          if (data.error) {
            return unavailable(data.error,
              "The saved board file can't be read. Restore or remove project-board/board.json.");
          }
          // An open board is what keeps new images and videos coming in.
          if (!part && !data.reading) showcasePickups.get(server)?.(org);
          // A first read still under way has no version to remember yet.
          if (!items && !data.reading) res.setHeader("ETag", `"${data.unchanged ? version : data.version}"`);
          if (data.unchanged) return send(res, 304);
          return send(res, 200, data);
        } catch {
          // Worker errors can name local paths, so only a fixed code is reported.
          console.warn(`[rr-project-board] read_failed org=${org}`);
          return unavailable("projects_unavailable");
        }
      });
    },
  };
}
