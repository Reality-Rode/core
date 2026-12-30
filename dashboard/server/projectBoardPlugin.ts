import type { Plugin } from "vite";
import type { ServerResponse } from "node:http";
import { jsonWorker } from "./panelWorker.ts";
import {
  buildPythonPath, extractHostname, isAllowedHost, liveOrganizationRegistries, resolvePythonExe, resolveRepoRoot,
} from "./liveDataPlugin.ts";

// The first read parses every record once, which can take a while.
const TIMEOUT_MS = 120_000;
const ROUTE = /^\/api\/orgs\/([^/]+)\/projects(\/items)?$/;
const ORG_ID = /^[a-z0-9][a-z0-9-]*$/;

type Reply = { notFound?: boolean; error?: string; unchanged?: boolean; version?: string };

export default function projectBoardPlugin(): Plugin {
  let stop: (() => void) | undefined;
  return {
    name: "rr-project-board",
    apply: "serve",
    closeBundle() {
      stop?.();
    },
    configureServer(server) {
      const repoRoot = resolveRepoRoot();
      const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot) };
      delete env.RR_WORKFLOW_OPERATOR_TOKEN;
      const worker = jsonWorker(resolvePythonExe(repoRoot), repoRoot, env, ["-m", "pipeline.project_board", "serve"]);
      const pending = new Map<string, Promise<unknown>>();
      const read = (payload: object) => {
        const key = JSON.stringify(payload);
        let reply = pending.get(key);
        if (!reply) {
          reply = worker.request(payload, TIMEOUT_MS).finally(() => pending.delete(key));
          pending.set(key, reply);
        }
        return reply as Promise<Reply>;
      };
      stop = () => worker.close();
      server.httpServer?.once("close", stop);

      const send = (res: ServerResponse, status: number, body?: unknown) => {
        res.statusCode = status;
        if (body === undefined) return res.end();
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.end(JSON.stringify(body));
      };

      server.middlewares.use(async (req, res, next) => {
        const url = new URL(req.url ?? "/", "http://127.0.0.1");
        const route = url.pathname.match(ROUTE);
        if (req.method !== "GET" || !route) return next();
        res.setHeader("Cache-Control", "no-store");
        const host = typeof req.headers.host === "string" ? req.headers.host : "";
        let allowed = Boolean(host) && isAllowedHost(extractHostname(host));
        try {
          if (req.headers.origin) allowed &&= isAllowedHost(new URL(req.headers.origin).hostname);
        } catch {
          allowed = false;
        }
        if (!allowed) return send(res, 403);

        const [, org, items] = route;
        const feature = url.searchParams.get("feature");
        const unsorted = url.searchParams.get("unsorted");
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
            : { kind: "index", org, ...(version ? { version } : {}) });
          if (data.notFound) return send(res, 404);
          if (data.error) {
            return unavailable(data.error,
              "The saved board file can't be read. Restore or remove project-board/board.json.");
          }
          if (!items) res.setHeader("ETag", `"${data.unchanged ? version : data.version}"`);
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
