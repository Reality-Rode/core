import crypto from "node:crypto";
import type { Plugin } from "vite";
import {
  extractHostname, isAllowedHost, isAuthoringEnabled, isLocalOrigin, isLoopbackRemoteAddress,
  isResolvedServerHostLoopback, readBody, sendJson, verifyBearerToken,
} from "./authoringPlugin.ts";
import { bugReportDrafts, DraftError } from "./bugReportDrafts.ts";

const MAX_BODY_BYTES = 16 * 1024;

/** Local drafts for the customer to review. Off unless RR_BUG_REPORT_DRAFTS is 1. There is no send route. */
export default function bugReportPlugin(enabled = process.env.RR_BUG_REPORT_DRAFTS === "1"): Plugin {
  const reviewToken = crypto.randomBytes(32).toString("hex");
  const drafts = bugReportDrafts();
  let localHost = true;
  const active = () => enabled && localHost && isAuthoringEnabled();

  return {
    name: "rr-bug-reports",
    apply: "serve",
    configResolved(config) {
      localHost = isResolvedServerHostLoopback(config.server?.host);
    },
    transformIndexHtml(html) {
      if (!active()) return html;
      return { html, tags: [{ tag: "meta", attrs: { name: "rr-bug-report-token", content: reviewToken }, injectTo: "head" }] };
    },
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const route = (req.url ?? "").match(/^\/api\/orgs\/([a-z0-9][a-z0-9-]{0,63})\/bug-reports(?:\/(observations|edit|dismiss))?$/);
        if (!route || !active()) return next();
        const [, organization, action] = route;
        const host = req.headers.host ?? "";
        if (!isLoopbackRemoteAddress(req.socket?.remoteAddress) || !isAllowedHost(extractHostname(host)) || !isLocalOrigin(req, host)) {
          return sendJson(res, 403, { ok: false, error: "Forbidden" });
        }
        if (req.method !== (action ? "POST" : "GET")) return sendJson(res, 405, { ok: false, error: "Method not allowed" });
        if (action === "observations") {
          // Agents hold no token because an observation grants nothing. Browsers may not use this route.
          if (req.headers.origin !== undefined || req.headers["sec-fetch-site"] !== undefined) {
            return sendJson(res, 403, { ok: false, error: "Forbidden" });
          }
        } else if (!verifyBearerToken(req.headers.authorization, reviewToken)) {
          return sendJson(res, 401, { ok: false, error: "Unauthorized. Reload the page." });
        }
        try {
          if (!action) return sendJson(res, 200, { ok: true, drafts: drafts.list(organization) });
          if (req.headers["content-type"] !== "application/json") throw new DraftError(415, "Send JSON.");
          const body = await readBody(req, MAX_BODY_BYTES);
          if (!body.ok) throw new DraftError(body.status, body.error);
          let value: unknown;
          try {
            value = JSON.parse(body.body);
          } catch {
            throw new DraftError(400, "Send valid JSON.");
          }
          if (action === "edit") return sendJson(res, 200, { ok: true, draft: drafts.edit(organization, value) });
          if (action === "dismiss") drafts.dismiss(organization, value);
          else drafts.observe(organization, value);
          return sendJson(res, 200, { ok: true });
        } catch (error) {
          if (!(error instanceof DraftError)) return sendJson(res, 500, { ok: false, error: "The draft could not be handled." });
          return sendJson(res, error.status, { ok: false, error: error.message, findings: error.findings });
        }
      });
    },
  };
}
