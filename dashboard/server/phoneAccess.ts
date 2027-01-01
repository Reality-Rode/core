import crypto from "node:crypto";
import fs from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import https from "node:https";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import type { ReadableStream } from "node:stream/web";
import type { AuthoringProposal, AuthoringProposalDetail } from "../src/lib/api.ts";
import { inOrder } from "../src/lib/proposalOrder.ts";
import { holdReason, isOwnerReviewed, type Blockers } from "../src/lib/proposalReview.ts";
import { proposalDefinitionName } from "../src/lib/displayNames.ts";
import { selfSignedCertificate } from "./phoneCertificate.ts";

const DEFAULT_PORT = 5175;
const DAY_MS = 86_400_000;
const SESSION_DAYS = 30;
const CODE_MS = 5 * 60_000;
const CODE_TRIES = 5;
const MAX_PHONES = 10;
const MAX_BODY_BYTES = 2048;
const COOKIE = "__Host-rr-phone";
const ID = /^[a-z0-9][a-z0-9-]*$/;
const REVISION = /^[a-f0-9]{64}$/;
// The only files that need no sign-in.
const PAGES = new Map([
  ["/", ["index.html", "text/html; charset=utf-8"]],
  ["/phone.js", ["phone.js", "text/javascript; charset=utf-8"]],
  ["/phone.css", ["phone.css", "text/css; charset=utf-8"]],
]);
const DATA = /^\/data\/orgs\/([a-z0-9][a-z0-9-]*)\/[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)*\.jsonl?$/;
const FILE_TYPES: Record<string, string> = {
  ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".png": "image/png", ".svg": "image/svg+xml", ".woff": "font/woff", ".woff2": "font/woff2",
};
const HEADERS = {
  "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src data:; " +
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
  "Cache-Control": "no-store",
  "Cross-Origin-Opener-Policy": "same-origin",
  "Cross-Origin-Resource-Policy": "same-origin",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
};
// The dashboard's own pages also need their styles, fonts and logo.
const DASHBOARD_CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; " +
  "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
const CHECK_MS = 30_000;
const MAX_CONNECTIONS_EACH = 16;
const homeNetwork = new net.BlockList();
for (const [range, bits] of [["10.0.0.0", 8], ["172.16.0.0", 12], ["192.168.0.0", 16], ["169.254.0.0", 16], ["127.0.0.0", 8]] as const) {
  homeNetwork.addSubnet(range, bits);
}

type Phone = { id: string; name: string; hash: string; connected: number; expires: number };
type Saved = { enabled: boolean; address?: string; phones: Phone[]; certificate?: { key: string; cert: string; expires: number } };
type Reply = { status: number; payload: Record<string, unknown> | unknown[] };
export type PhoneBackend = {
  organizations: () => Promise<{ id: string; name: string }[]>;
  /** Calls the local authoring service. Rejects with the service's message when it refuses. */
  author: (org: string, target: string, body?: object) => Promise<unknown>;
  /** Reads one of the dashboard's exported data files. */
  data: (pathname: string) => Promise<Response>;
  /** Builds the dashboard's pages into this empty folder. */
  build: (folder: string) => Promise<void>;
};

class Refusal extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const sha256 = (value: string) => crypto.createHash("sha256").update(value).digest("hex");
const sameText = (a: string, b: string) => {
  const [left, right] = [Buffer.from(a), Buffer.from(b)];
  return left.length === right.length && crypto.timingSafeEqual(left, right);
};

export function isHomeNetwork(address: string | undefined): boolean {
  const plain = (address ?? "").replace(/^::ffff:/i, "");
  return net.isIPv4(plain) && homeNetwork.check(plain);
}

/** This computer's addresses on the home network. Real adapters come before virtual ones. */
export function homeAddresses(interfaces = os.networkInterfaces()): string[] {
  const virtual = (name: string) => Number(/vethernet|wsl|docker|virtual|vmware|vbox|^(?:br-|veth|virbr)/i.test(name));
  return Object.entries(interfaces).sort(([a], [b]) => virtual(a) - virtual(b))
    .flatMap(([, entries]) => entries ?? [])
    .filter(entry => entry.family === "IPv4" && !entry.internal && !entry.address.startsWith("169.254.") && isHomeNetwork(entry.address))
    .map(entry => entry.address);
}

function phoneName(agent = ""): string {
  return ["iPhone", "iPad", "Android"].find(name => agent.includes(name)) ?? "Browser";
}

/** Throws only when the file is there but can't be read right now. */
function readSaved(file: string): Saved {
  let text = "";
  try {
    text = fs.readFileSync(file, "utf8");
  } catch (reason) {
    if ((reason as NodeJS.ErrnoException).code !== "ENOENT") throw reason;
  }
  try {
    const { enabled, address, phones, certificate } = JSON.parse(text) as Saved;
    if (typeof enabled !== "boolean" || !Array.isArray(phones) || phones.some(phone => typeof phone?.id !== "string" ||
        !REVISION.test(phone.hash) || !Number.isFinite(phone.expires))) throw new Error("Unusable phone settings");
    return { enabled, address: net.isIPv4(address ?? "") ? address : undefined, phones, certificate };
  } catch {
    // Missing or damaged settings mean that phones are not allowed in.
    return { enabled: false, phones: [] };
  }
}

function writeSaved(file: string, saved: Saved) {
  fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const draft = `${file}.${crypto.randomBytes(6).toString("hex")}`;
  try {
    fs.writeFileSync(draft, JSON.stringify(saved), { mode: 0o600, flag: "wx" });
    fs.renameSync(draft, file);
  } finally {
    fs.rmSync(draft, { force: true });
  }
}

/** Every built file by its exact address, so that a request can never name another file. */
async function builtFiles(folder: string): Promise<Map<string, string>> {
  const files = new Map<string, string>();
  for (const entry of await fs.promises.readdir(folder, { recursive: true, withFileTypes: true })) {
    const file = path.join(entry.parentPath, entry.name);
    if (entry.isFile()) files.set("/" + path.relative(folder, file).split(path.sep).join("/"), file);
  }
  if (!files.has("/index.html")) throw new Error("The dashboard was not built");
  return files;
}

async function readJson(req: IncomingMessage): Promise<Record<string, unknown>> {
  if (req.headers["content-type"]?.split(";")[0].trim().toLowerCase() !== "application/json") {
    throw new Refusal(415, "Expected application/json");
  }
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY_BYTES) throw new Refusal(413, "The request is too large");
    chunks.push(chunk);
  }
  try {
    const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    if (body && typeof body === "object" && !Array.isArray(body)) return body;
  } catch { /* Refused below. */ }
  throw new Refusal(400, "Expected a JSON object");
}

function reviewRevision(detail: AuthoringProposalDetail): string | undefined {
  const { feedback_scope, manager_scope } = detail.proposal;
  return feedback_scope ? detail.feedback_review_revision : manager_scope ? detail.manager_review_revision
    : detail.policy_review_revision ?? detail.review_revision;
}

function phoneHold(detail: AuthoringProposalDetail, blockers: Blockers | null, org: string): string | null {
  const { proposal } = detail;
  if (proposal.status !== "staged") return `This proposal is already ${proposal.status}.`;
  if (detail.security_weakening_detected ?? proposal.security_weakening_detected) {
    return "It removes a safeguard. Review it in Studio on your PC.";
  }
  if (blockers && blockers.runs + blockers.sessions > 0) {
    return "A run or session in progress still uses it. Try again when that work is finished, or see Studio on your PC.";
  }
  return holdReason({ detail, blockers }, [proposal], org, item => item.target_id, proposalDefinitionName) ??
    (reviewRevision(detail) ? null : "Its review is incomplete. Open it in Studio on your PC.");
}

const summary = (proposal: AuthoringProposal) => ({
  id: proposal.id, kind: proposal.kind, target: proposal.target_id, updated: proposal.updated_at, created: proposal.created_at,
  name: proposalDefinitionName(proposal.kind, proposal.target_id), summary: proposal.summary, author: proposal.author,
  position: proposal.order?.position,
});

/**
 * A small HTTPS server for a phone on the home network. A connected phone can read the dashboard's pages and data
 * for every organization. The only changes it can make are approving and rejecting proposals.
 */
export function phoneAccess({ file, pages, backend, port = DEFAULT_PORT, addresses = homeAddresses, now = Date.now }: {
  file: string; pages: string; backend: PhoneBackend; port?: number; addresses?: () => string[]; now?: () => number;
}) {
  let saved: Saved = { enabled: false, phones: [] };
  let server: https.Server | undefined;
  let dashboard: { folder: string; files: Promise<Map<string, string>> } | undefined;
  const removeOnExit = () => { if (dashboard) fs.rmSync(dashboard.folder, { recursive: true, force: true }); };
  let error: string | undefined;
  let pairing: { code: string; expires: number; tries: number } | undefined;

  // Changes that take access away and are not saved yet. They apply here at once, and to every later read.
  let unsaved: ((saved: Saved) => Saved)[] = [];
  let openAddress: string | undefined;
  // Answers under way for each connected phone, so that disconnecting it also ends those.
  const answering = new Map<ServerResponse, string>();

  const use = (next: Saved) => {
    saved = next;
    if (server && (!saved.enabled || saved.address !== openAddress)) close();
    for (const [res, id] of answering) if (!saved.phones.some(phone => phone.id === id)) res.destroy();
  };
  /** Another dashboard of this checkout may have changed the settings, so they are read again before each use. */
  const refresh = () => use(unsaved.reduce((next, change) => change(next), readSaved(file)));
  const save = (change: (saved: Saved) => Saved) => {
    refresh();
    const next = change(saved);
    writeSaved(file, next);
    unsaved = [];
    use(next);
  };
  const saveAgain = () => { if (unsaved.length) save(next => next); };
  /** Takes access away. If that can't be saved, it still holds here, and each check tries to save it again. */
  const revoke = (change: (saved: Saved) => Saved) => {
    unsaved.push(change);
    use(change(saved));
    try { saveAgain(); } catch { /* The status says so. */ }
  };
  const activePhones = () => saved.phones.filter(phone => phone.expires > now());
  const signedIn = (req: IncomingMessage) => {
    const cookie = (req.headers.cookie ?? "").split(";").map(part => part.trim()).find(part => part.startsWith(COOKIE + "="));
    if (!cookie) return undefined;
    const hash = sha256(cookie.slice(COOKIE.length + 1));
    return activePhones().find(phone => sameText(phone.hash, hash));
  };
  const current = (req: IncomingMessage) => {
    try {
      refresh();
    } catch {
      throw new Refusal(503, "Your PC could not check the sign-in. Try again.");
    }
    return signedIn(req);
  };
  const admit = (req: IncomingMessage, res: ServerResponse) => {
    const phone = current(req);
    if (phone) {
      answering.set(res, phone.id);
      res.once("close", () => answering.delete(res));
    }
    return phone;
  };
  const setCookie = (res: ServerResponse, value: string, seconds: number) =>
    res.setHeader("Set-Cookie", `${COOKIE}=${value}; Path=/; Max-Age=${seconds}; Secure; HttpOnly; SameSite=Strict`);

  const review = async (org: string, id: string) => {
    const [detail, blockers] = await Promise.all([
      backend.author(org, `proposals?id=${id}&preview=1`) as Promise<AuthoringProposalDetail>,
      (backend.author(org, "manage-runs", { action: "list", proposal_id: id }) as Promise<{ runs: unknown[]; sessions: unknown[] }>)
        .then(({ runs, sessions }) => ({ runs: runs.length, sessions: sessions.length }), () => null),
    ]);
    return { detail, revision: reviewRevision(detail), hold: phoneHold(detail, blockers, org) };
  };

  const proposals = async () => ({
    organizations: await Promise.all((await backend.organizations()).map(async ({ id, name }) => {
      try {
        const reply = await backend.author(id, "proposals?status=staged") as { proposals: AuthoringProposal[] };
        return { id, name, proposals: inOrder(reply.proposals).map(summary) };
      } catch {
        return { id, name, proposals: [], error: "Could not load these proposals." };
      }
    })),
  });

  const read = async (org: string, id: string) => {
    const { detail, revision, hold } = await review(org, id);
    const { proposal } = detail;
    const checks = detail.dry_run_summary;
    return {
      ...summary(proposal), position: detail.order?.position, total: detail.order?.total, revision, hold, roles: proposal.attach_roles, warnings: detail.warnings ?? proposal.warnings ?? [],
      diffs: detail.diffs ?? {}, activates: detail.activates_role === true,
      team: proposal.manager_scope?.assign_workflow ? proposal.manager_scope.team_id : null, creates: proposal.create_workflow === true,
      checks: checks && {
        before: `${checks.before_passed} of ${checks.before_total}`, after: `${checks.after_passed} of ${checks.after_total}`,
        failing: checks.newly_failing,
      },
    };
  };

  const approve = async (org: string, id: string, revision: unknown, stillAllowed: () => void) => {
    if (typeof revision !== "string" || !REVISION.test(revision)) throw new Refusal(400, "Open the proposal again before approving.");
    const { detail, revision: current, hold } = await review(org, id);
    if (hold) throw new Refusal(409, hold);
    if (current !== revision) throw new Refusal(409, "The proposal changed after you opened it. Read it again before approving.");
    const { feedback_scope, manager_scope } = detail.proposal;
    stillAllowed();
    // The service checks the revision again under its own lock, so only what was read can go live.
    if (feedback_scope) await backend.author(org, "approve-feedback", { id, revision });
    else if (manager_scope) await backend.author(org, "approve-manager", { id, revision });
    else {
      await backend.author(org, "promote", {
        id, author: "studio-phone", ...(isOwnerReviewed(detail.proposal) ? { reviewed_policy_revision: revision } : { reviewed_revision: revision }),
      });
    }
  };

  const reject = async (org: string, id: string, updated: unknown, stillAllowed: () => void) => {
    const { proposal } = await backend.author(org, `proposals?id=${id}`) as AuthoringProposalDetail;
    if (proposal.updated_at !== updated) throw new Refusal(409, "The proposal changed after you opened it. Read it again first.");
    stillAllowed();
    await backend.author(org, "discard", { id, reason: "Rejected from a phone", author: "studio-phone", reviewed_updated_at: updated });
  };

  const pair = (req: IncomingMessage, res: ServerResponse, code: unknown) => {
    if (!pairing || pairing.expires <= now()) {
      pairing = undefined;
      throw new Refusal(403, "There is no code to enter. Choose Connect a phone in the dashboard on your PC.");
    }
    pairing.tries += 1;
    if (typeof code !== "string" || !sameText(code.replace(/\s/g, ""), pairing.code)) {
      if (pairing.tries < CODE_TRIES) throw new Refusal(403, "That code is not right. Check it and try again.");
      pairing = undefined;
      throw new Refusal(403, "Too many wrong codes. Get a new one from the dashboard on your PC.");
    }
    refresh();
    if (!server) throw new Refusal(403, "Not allowed");
    const token = crypto.randomBytes(32).toString("base64url");
    save(next => ({
      ...next,
      phones: [...next.phones.filter(phone => phone.expires > now()), {
        id: crypto.randomUUID(), name: phoneName(req.headers["user-agent"]), hash: sha256(token),
        connected: now(), expires: now() + SESSION_DAYS * DAY_MS,
      }],
    }));
    pairing = undefined;
    setCookie(res, token, SESSION_DAYS * DAY_MS / 1000);
  };

  const openDashboard = async () => {
    if (dashboard) return dashboard.files;
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), "rr-phone-"));
    process.once("exit", removeOnExit);
    const files = backend.build(folder).then(() => builtFiles(folder));
    dashboard = { folder, files };
    files.catch(() => { if (dashboard?.folder === folder) closeDashboard(); });
    return files;
  };
  const closeDashboard = () => {
    const previous = dashboard;
    dashboard = undefined;
    process.off("exit", removeOnExit);
    // A build that is still writing would put the folder back.
    if (!previous) return;
    const remove = () => fs.rmSync(previous.folder, { recursive: true, force: true, maxRetries: 3 });
    process.once("exit", remove);
    void previous.files.catch(() => {}).then(remove).then(() => process.off("exit", remove)).catch(() => {});
  };

  const sendDashboard = async (pathname: string, res: ServerResponse) => {
    const files = await openDashboard().catch(() => { throw new Refusal(503, "The dashboard pages could not be prepared. Try again."); });
    const opened = dashboard?.files;
    const page = pathname.startsWith("/o/");
    const file = files.get(page ? "/index.html" : pathname);
    if (!file || (!page && file.endsWith(".html"))) throw new Refusal(404, "Not found");
    const content = await fs.promises.readFile(file).catch(() => {
      // Something cleaned the temporary folder. The next request builds the pages again.
      if (dashboard?.files === opened) closeDashboard();
      throw new Refusal(503, "The dashboard pages could not be prepared. Try again.");
    });
    res.setHeader("Content-Security-Policy", DASHBOARD_CSP);
    res.setHeader("Content-Type", FILE_TYPES[path.extname(file)] ?? "application/octet-stream");
    // Names under assets change with their content.
    if (pathname.startsWith("/assets/")) res.setHeader("Cache-Control", "private, max-age=86400");
    res.end(page ? content.toString("utf8").replace("</head>", '<meta name="rr-phone-view" content="1"></head>') : content);
  };

  const sendData = async (pathname: string, res: ServerResponse) => {
    const reply = await backend.data(pathname);
    res.statusCode = reply.status;
    res.setHeader("Content-Type", pathname.endsWith(".jsonl") ? "application/x-ndjson" : "application/json; charset=utf-8");
    if (!reply.body) return void res.end();
    await pipeline(Readable.fromWeb(reply.body as ReadableStream), res);
  };

  const answer = async (req: IncomingMessage, res: ServerResponse): Promise<Reply> => {
    const host = req.headers.host ?? "";
    // A name could be pointed at this computer by another site, so only a plain address is accepted.
    if (!isHomeNetwork(req.socket.remoteAddress) || !net.isIPv4(host.replace(/:\d+$/, ""))) throw new Refusal(403, "Not allowed");
    const pathname = (req.url ?? "/").split("?")[0];
    const page = PAGES.get(pathname);
    if (page) {
      if (req.method !== "GET") throw new Refusal(405, "Not allowed");
      res.setHeader("Content-Type", page[1]);
      res.end(await fs.promises.readFile(path.join(pages, page[0])));
      return { status: 200, payload: {} };
    }
    if (req.method === "GET" && pathname.startsWith("/o/")) {
      if (admit(req, res)) await sendDashboard(pathname, res);
      else res.writeHead(303, { Location: "/" }).end();
      return { status: 200, payload: {} };
    }
    const site = req.headers["sec-fetch-site"];
    if ((site !== undefined && site !== "same-origin") ||
        (req.method === "POST" && req.headers.origin !== `https://${host}`)) throw new Refusal(403, "Not allowed");
    if (req.method === "POST" && pathname === "/api/pair") {
      const { code } = await readJson(req);
      pair(req, res, code);
      return { status: 200, payload: {} };
    }
    const phone = admit(req, res);
    if (!phone) throw new Refusal(401, "Sign in first.");
    const target = pathname.match(/^\/api\/proposals\/([^/]+)\/([^/]+)(?:\/(approve|reject))?$/);
    if (req.method === "GET" && pathname === "/api/orgs") {
      return { status: 200, payload: (await backend.organizations()).map(({ id, name }) => ({ id, name })) };
    }
    if (req.method === "GET" && !pathname.startsWith("/api/")) {
      const org = pathname.match(DATA)?.[1];
      if (!org) await sendDashboard(pathname, res);
      else if ((await backend.organizations()).some(item => item.id === org)) await sendData(pathname, res);
      else throw new Refusal(404, "Not found");
      return { status: 200, payload: {} };
    }
    if (req.method === "GET" && pathname === "/api/proposals") return { status: 200, payload: await proposals() };
    if (req.method === "POST" && pathname === "/api/sign-out") {
      answering.delete(res);
      disconnect(phone.id);
      setCookie(res, "", 0);
      return { status: 200, payload: {} };
    }
    if (!target || req.method !== (target[3] ? "POST" : "GET")) throw new Refusal(404, "Not found");
    const [, org, id, action] = target;
    if (!ID.test(id) || !(await backend.organizations()).some(item => item.id === org)) throw new Refusal(404, "Not found");
    if (!action) return { status: 200, payload: await read(org, id) };
    const body = await readJson(req);
    // The checks take seconds. The owner may disconnect the phone or turn the page off meanwhile.
    const opened = server;
    const stillAllowed = () => {
      if (!current(req) || !opened || server !== opened) throw new Refusal(401, "Sign in first.");
    };
    if (action === "approve") await approve(org, id, body.revision, stillAllowed);
    else await reject(org, id, body.updated, stillAllowed);
    return { status: 200, payload: {} };
  };

  const handler = async (req: IncomingMessage, res: ServerResponse) => {
    for (const [name, value] of Object.entries(HEADERS)) res.setHeader(name, value);
    let reply: Reply;
    try {
      reply = await answer(req, res);
    } catch (reason) {
      // Other errors can name local paths, so only a connected phone sees them.
      reply = reason instanceof Refusal ? { status: reason.status, payload: { error: reason.message } }
        : { status: 502, payload: { error: reason instanceof Error && signedIn(req) ? reason.message : "Something went wrong. Try again." } };
    }
    if (res.writableEnded || res.destroyed) return;
    // Part of a file was already sent, so the phone must see that the rest is missing.
    if (res.headersSent) return void res.destroy();
    res.setHeader("Cache-Control", "no-store");
    res.statusCode = reply.status;
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    // A refused body is never read to the end.
    if (!req.complete) res.setHeader("Connection", "close");
    res.end(JSON.stringify(reply.payload));
  };

  const close = () => {
    pairing = undefined;
    const previous = server;
    server = undefined;
    closeDashboard();
    previous?.close();
    previous?.closeAllConnections();
  };

  const open = async () => {
    if (server) return;
    error = undefined;
    // Only the network the owner chose. On any other, the page stays closed until the computer is back.
    const { address } = saved;
    if (!address || !addresses().includes(address)) return;
    try {
      let { certificate } = saved;
      if (!certificate || certificate.expires - now() < 7 * DAY_MS || !new crypto.X509Certificate(certificate.cert).checkIP(address)) {
        certificate = selfSignedCertificate([address], new Date(now()));
        const made = certificate;
        save(next => ({ ...next, certificate: made }));
        if (!saved.enabled || saved.address !== address) return;
      }
      const next = https.createServer({
        key: certificate.key, cert: certificate.cert, minVersion: "TLSv1.2", handshakeTimeout: 10_000,
        headersTimeout: 10_000, requestTimeout: 20_000, maxHeaderSize: 16_384,
      }, (req, res) => void handler(req, res));
      next.maxConnections = 64;
      // One device can't take every connection.
      const connections = new Map<string, number>();
      next.on("connection", (socket: net.Socket) => {
        const from = socket.remoteAddress ?? "";
        const count = (connections.get(from) ?? 0) + 1;
        connections.set(from, count);
        socket.once("close", () => {
          const left = connections.get(from)! - 1;
          if (left) connections.set(from, left); else connections.delete(from);
        });
        if (count > MAX_CONNECTIONS_EACH) socket.destroy();
      });
      server = next;
      openAddress = address;
      await new Promise<void>((resolve, reject) => {
        next.once("error", reject);
        // One IPv4 address: home routers often leave IPv6 addresses reachable from the internet.
        next.listen({ port, host: address, exclusive: true }, resolve);
      });
      next.on("error", () => { if (server === next) close(); });
      // Ready before the phone asks. A failed build is tried again then.
      openDashboard().catch(() => {});
    } catch (reason) {
      close();
      error = (reason as NodeJS.ErrnoException).code === "EADDRINUSE"
        ? `Port ${port} is used by another program. Close it, or set RR_PHONE_PORT to a free port and restart the dashboard.`
        : "Could not open the phone page. Restart the dashboard and try again.";
    }
  };

  function disconnect(id: unknown) {
    revoke(next => ({ ...next, phones: next.phones.filter(phone => phone.id !== id) }));
  }

  const status = () => {
    try { refresh(); } catch { /* What is known here still holds. */ }
    if (pairing && pairing.expires <= now()) pairing = undefined;
    const address = server?.address() as net.AddressInfo | null | undefined;
    return {
      ok: true, enabled: saved.enabled, error, unsaved: unsaved.length > 0,
      url: address ? `https://${address.address}:${address.port}` : undefined,
      address: saved.address, others: addresses().filter(item => item !== saved.address),
      phones: activePhones().map(({ id, name, connected, expires }) => ({ id, name, connected, expires })),
      pairing: pairing && { code: pairing.code, expires: pairing.expires },
    };
  };

  // One change at a time, so that quick clicks can't leave a second server behind.
  let turn: Promise<unknown> = Promise.resolve();
  const inTurn = <T>(work: () => Promise<T>) => {
    const result = turn.then(work);
    turn = result.catch(() => {});
    return result;
  };

  // The computer can join its network after the dashboard starts, leave it, and come back.
  const check = () => inTurn(async () => {
    try { saveAgain(); } catch { /* Tried again at the next check. */ }
    try {
      refresh();
      if (server && !addresses().includes(saved.address!)) close();
      if (saved.enabled) await open();
    } catch {
      // The settings or the addresses could not be read. The next check tries again.
      close();
    }
  });
  let timer: ReturnType<typeof setInterval> | undefined;

  return {
    status,
    check,
    start: () => {
      timer ??= setInterval(() => void check(), CHECK_MS).unref();
      return check();
    },
    stop: () => {
      clearInterval(timer);
      timer = undefined;
      return inTurn(async () => {
        close();
        try { saveAgain(); } catch { /* The owner was told. */ }
      });
    },
    change: (request: { action?: unknown; id?: unknown; address?: unknown }) => inTurn(async () => {
      if (request.action === "enable") {
        refresh();
        const found = addresses();
        if (request.address !== undefined && !found.some(item => item === request.address)) {
          return { ok: false, error: "This computer no longer has that address." };
        }
        // Only the owner replaces an address that was chosen before.
        const address = found.find(item => item === request.address) ?? saved.address ?? found[0];
        save(next => ({ ...next, enabled: true, address }));
        await open();
      } else if (request.action === "disable") {
        error = undefined;
        revoke(next => ({ ...next, enabled: false }));
      } else if (request.action === "pair") {
        refresh();
        if (!server) return { ok: false, error: "Turn on phone approvals first." };
        if (activePhones().length >= MAX_PHONES) return { ok: false, error: "Disconnect a phone you no longer use first." };
        pairing = { code: String(crypto.randomInt(100_000_000)).padStart(8, "0"), expires: now() + CODE_MS, tries: 0 };
      } else if (request.action === "disconnect") {
        disconnect(request.id);
      } else {
        return { ok: false, error: "Unknown action" };
      }
      return status();
    }),
  };
}

export type PhoneAccess = ReturnType<typeof phoneAccess>;
