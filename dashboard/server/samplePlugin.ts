import type { Plugin } from "vite";
import crypto from "node:crypto";
import { readFile, type FileHandle } from "node:fs/promises";
import http, { type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { pipeline, Readable } from "node:stream";
import { isForwarded, isLoopbackRemoteAddress, isResolvedServerHostLoopback } from "./authoringPlugin.ts";
import { previewsDir, resolveRepoRoot } from "./liveDataPlugin.ts";
import { sampleRunners, type SampleReply } from "./projectBoardPlugin.ts";
import { byteRange, openMedia } from "./showcasePlugin.ts";

const MAGIC = "RRSAMPLE1\n";
const MAX_HEADER_BYTES = 256 * 1024;
const MAX_FILES = 500;
const CHUNK_BYTES = 64 * 1024;
const PORT_TRIES = 10;
const HASH = /^[0-9a-f]{64}$/;
const ODD_NAME = /[\p{Cc}\p{Cs}\p{Zl}\p{Zp}\\]|(?:^|\/)(?:\.|\/|$)/u;
const NO_IPV6 = new Set(["EADDRNOTAVAIL", "EAFNOSUPPORT"]);

const TYPES = new Map(Object.entries({
  html: "text/html", htm: "text/html", css: "text/css", js: "text/javascript", mjs: "text/javascript",
  json: "application/json", map: "application/json", gltf: "model/gltf+json", csv: "text/csv", xml: "application/xml",
  svg: "image/svg+xml", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif", webp: "image/webp",
  avif: "image/avif", ico: "image/x-icon", woff: "font/woff", woff2: "font/woff2", ttf: "font/ttf", otf: "font/otf",
  wasm: "application/wasm", glb: "model/gltf-binary", ktx2: "image/ktx2",
  mp3: "audio/mpeg", ogg: "audio/ogg", wav: "audio/wav", m4a: "audio/mp4", mp4: "video/mp4", webm: "video/webm",
  ...Object.fromEntries(["txt", "md", "obj", "mtl", "frag", "vert", "glsl", "wgsl"].map(ext => [ext, "text/plain"])),
}));

function contentType(name: string): string {
  const type = TYPES.get(name.slice(name.lastIndexOf(".") + 1).toLowerCase()) ?? "application/octet-stream";
  return type.startsWith("text/") ? `${type}; charset=utf-8` : type;
}

const TURNED_OFF = [
  "accelerometer", "bluetooth", "browsing-topics", "camera", "clipboard-read", "clipboard-write", "display-capture", "fullscreen",
  "geolocation", "gyroscope", "hid", "identity-credentials-get", "idle-detection", "local-fonts", "local-network-access",
  "magnetometer", "microphone", "midi", "otp-credentials", "payment", "picture-in-picture", "publickey-credentials-create", "publickey-credentials-get",
  "screen-wake-lock", "serial", "storage-access", "usb", "web-share", "window-management", "xr-spatial-tracking",
];
// Sent with every reply. Connection-Allowlist is what stops WebRTC, which a CSP does not cover.
const HEADERS = {
  "Connection-Allowlist": "(response-origin)",
  "Access-Control-Allow-Origin": "null",
  "X-Content-Type-Options": "nosniff",
  "X-DNS-Prefetch-Control": "off",
  "Referrer-Policy": "no-referrer",
  "Cache-Control": "no-store",
  "Permissions-Policy": TURNED_OFF.map(feature => `${feature}=()`).join(", "),
};
// For refusals. It must not give away the current address.
const CLOSED_CSP = "sandbox; default-src 'none'; form-action 'none'; base-uri 'none'";
const sampleCsp = (base: string) => `sandbox allow-scripts; default-src ${base} 'unsafe-inline' 'unsafe-eval' data: blob:; ` +
  `connect-src ${base} data: blob:; frame-src 'none'; object-src 'none'; form-action 'none'; base-uri ${base}`;
// A sample can always move its own frame. The page around it is what keeps that frame on this server.
const wrapperCsp = (base: string, dashboard: string) => "sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; " +
  `frame-src ${base}; frame-ancestors ${dashboard}`;
const wrapperPage = (entry: string) => `<!doctype html><html lang="en"><meta charset="utf-8"><title>Sample</title>
<style>html{color-scheme:light;background:#fff}body{margin:0}iframe{display:block;width:100%;height:100vh;border:0}</style>
<iframe title="Sample" sandbox="allow-scripts" allow="" referrerpolicy="no-referrer" src="${entry}"></iframe></html>
`;

type Part = { start: number; size: number };
type Contents = { entry: string; files: Map<string, Part> };
type Run = Contents & { id: string; org: string; previews: string; token: string; host: string; base: string; dashboard: string; handle: FileHandle };

// Reads where each file is. Returns null unless every part of the header agrees with the saved file.
export async function readContents(handle: FileHandle, size: number): Promise<Contents | null> {
  const head = Buffer.alloc(Math.min(size, MAGIC.length + MAX_HEADER_BYTES + 1));
  let filled = 0;
  while (filled < head.length) {
    const { bytesRead } = await handle.read(head, filled, head.length - filled, filled);
    if (!bytesRead) return null;
    filled += bytesRead;
  }
  const end = head.indexOf("\n", MAGIC.length);
  if (end < 0 || head.toString("latin1", 0, MAGIC.length) !== MAGIC) return null;
  let header: { entry?: unknown; files?: unknown } | null;
  try {
    header = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(head.subarray(MAGIC.length, end)));
  } catch {
    return null;
  }
  if (!header || Object.keys(header).sort().join() !== "entry,files" || typeof header.entry !== "string" ||
      !Array.isArray(header.files) || header.files.length > MAX_FILES) return null;
  const files = new Map<string, Part>();
  let start = end + 1;
  for (const file of header.files) {
    if (!Array.isArray(file) || file.length !== 2) return null;
    const [name, length] = file as [unknown, unknown];
    if (typeof name !== "string" || ODD_NAME.test(name) || files.has(name) || !Number.isSafeInteger(length) ||
        (length as number) < 0 || (length as number) > size - start) return null;
    files.set(name, { start, size: length as number });
    start += length as number;
  }
  return start === size && files.has(header.entry) ? { entry: header.entry, files } : null;
}

// Reads through the handle itself, so a run that ends can close it safely.
async function* slices(handle: FileHandle, start: number, end: number) {
  for (let at = start; at <= end;) {
    const { bytesRead, buffer } = await handle.read(Buffer.allocUnsafe(Math.min(CHUNK_BYTES, end - at + 1)), 0, undefined, at);
    if (!bytesRead) throw new Error("The saved sample is shorter than it was");
    yield buffer.subarray(0, bytesRead);
    at += bytesRead;
  }
}

const sameText = (a: string, b: string) => {
  const [left, right] = [Buffer.from(a), Buffer.from(b)];
  return left.length === right.length && crypto.timingSafeEqual(left, right);
};

function answer(run: Run | undefined, req: IncomingMessage, res: ServerResponse) {
  for (const [name, value] of Object.entries(HEADERS)) res.setHeader(name, value);
  res.setHeader("Content-Security-Policy", CLOSED_CSP);
  const refuse = (status: number) => {
    res.statusCode = status;
    res.end();
  };
  if (!isLoopbackRemoteAddress(req.socket.remoteAddress) || !run || req.headers.host !== run.host || isForwarded(req) ||
      req.headers["sec-fetch-dest"] === "document") return refuse(403);
  if (req.method !== "GET" && req.method !== "HEAD") return refuse(405);
  const pathname = req.url!.split("?")[0];
  const [before, token] = pathname.split("/", 2);
  if (before || !sameText(token ?? "", run.token)) return refuse(404);
  const rest = pathname.slice(token.length + 2);
  if (pathname === `/${token}/`) {
    const page = wrapperPage(run.base + run.entry.split("/").map(encodeURIComponent).join("/"));
    res.setHeader("Content-Security-Policy", wrapperCsp(run.base, run.dashboard));
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    res.setHeader("Content-Length", Buffer.byteLength(page));
    return res.end(page);
  }
  res.setHeader("Content-Security-Policy", sampleCsp(run.base));
  if (!rest.startsWith("files/")) return refuse(404);
  let name: string;
  try {
    name = decodeURIComponent(rest.slice("files/".length));
  } catch {
    return refuse(404);
  }
  const file = run.files.get(name);
  if (!file) return refuse(404);
  const range = file.size ? byteRange(req.headers.range, file.size) : null;
  res.setHeader("Accept-Ranges", "bytes");
  if (range === "unsatisfiable") {
    res.setHeader("Content-Range", `bytes */${file.size}`);
    return refuse(416);
  }
  const { start, end } = range ?? { start: 0, end: file.size - 1 };
  res.setHeader("Content-Type", contentType(name));
  res.setHeader("Content-Length", end - start + 1);
  if (range) {
    res.statusCode = 206;
    res.setHeader("Content-Range", `bytes ${start}-${end}/${file.size}`);
  }
  if (req.method === "HEAD") return res.end();
  pipeline(Readable.from(slices(run.handle, file.start + start, file.start + end)), res, () => {});
}

// Holds the same port on both loopback addresses. Browsers may try either one for "localhost",
// so another program must not be able to answer on the one left free.
async function listen(handler: http.RequestListener): Promise<http.Server[]> {
  const open = (host: string, port: number) => new Promise<http.Server>((resolve, reject) => {
    // Node would answer these two cases itself, without the headers.
    const server = http.createServer({ requireHostHeader: false }, handler);
    server.on("checkExpectation", handler);
    server.on("clientError", (_error, socket) => socket.destroy());
    server.on("error", reject);
    server.listen({ host, port, exclusive: true }, () => resolve(server));
  });
  for (let attempt = 0; attempt < PORT_TRIES; attempt += 1) {
    const first = await open("127.0.0.1", 0);
    try {
      return [first, await open("::1", (first.address() as AddressInfo).port)];
    } catch (error) {
      if (NO_IPV6.has((error as NodeJS.ErrnoException).code ?? "")) return [first];
      first.close();
    }
  }
  throw new Error("No free port");
}

async function openSample(previews: string, id: unknown, sha: unknown): Promise<(Contents & { handle: FileHandle }) | string> {
  const gone = "This sample is no longer saved.";
  if (typeof id !== "string" || typeof sha !== "string" || !HASH.test(sha)) return gone;
  let media: Awaited<ReturnType<typeof openMedia>>;
  try {
    const { items } = JSON.parse(await readFile(path.join(previews, "index.json"), "utf8"));
    const item = items.find((entry: { id?: unknown } | null) => entry?.id === id);
    const version = item?.versions.find((entry: { sha?: unknown } | null) => entry?.sha === sha);
    if (item?.kind !== "sample" || item.source !== "shared" || version?.stored !== true || version.ext !== "sample") return gone;
    media = await openMedia(previews, `${sha}.sample`);
  } catch {
    return gone;
  }
  if (!media) return gone;
  const contents = await readContents(media.handle, media.size).catch(() => null);
  if (contents) return { ...contents, handle: media.handle };
  await media.handle.close();
  return "The saved sample is damaged. Ask the agent to share it again.";
}

// Runs one shared sample at a time on a server of its own, never on the dashboard's address.
export default function samplePlugin(repoRoot = resolveRepoRoot()): Plugin {
  let hostIsLoopback = true;
  let stop: (() => void) | undefined;
  return {
    name: "rr-sample",
    apply: "serve",
    configResolved(config) {
      hostIsLoopback = isResolvedServerHostLoopback(config.server?.host);
    },
    closeBundle() {
      stop?.();
    },
    configureServer(server) {
      if (!hostIsLoopback) return;
      let servers: http.Server[] = [];
      let run: Run | undefined;
      let closed = false;
      const folder = (org: string) => {
        try {
          return previewsDir(repoRoot, org);
        } catch {
          return null;
        }
      };
      // The handle's drive may be gone by now, so closing it can fail.
      const release = async () => {
        const ended = run;
        run = undefined;
        await ended?.handle.close().catch(() => {});
      };
      const end = async () => {
        const released = release();
        for (const item of servers) item.closeAllConnections();
        await released;
      };
      const handler: http.RequestListener = (req, res) => {
        // Once the records are somewhere else, nothing more comes from the old place.
        if (run && folder(run.org) !== run.previews) void release();
        answer(run, req, res);
      };
      // One at a time, so two quick starts can't leave a file or a server behind.
      let turn: Promise<unknown> = Promise.resolve();
      const inTurn = <T>(work: () => Promise<T>) => {
        const result = turn.then(work);
        turn = result.catch(() => {});
        return result;
      };
      const start = async (org: string, id: unknown, sha: unknown, dashboard: URL): Promise<SampleReply> => {
        // The other name for this computer, because some browsers only separate pages by host name.
        const hostname = { "127.0.0.1": "localhost", localhost: "127.0.0.1" }[dashboard.hostname];
        if (!hostname) return { ok: false, error: "To run samples, open the dashboard with localhost or 127.0.0.1 in the address." };
        const previews = folder(org);
        if (!previews) {
          return { ok: false, error: "The folder with your records can't be opened. If it is on another drive, connect that drive. Then try again." };
        }
        const sample = await openSample(previews, id, sha);
        if (typeof sample === "string") return { ok: false, error: sample };
        try {
          if (!servers.length) servers = await listen(handler);
          await end();
        } catch (error) {
          await sample.handle.close();
          throw error;
        }
        if (folder(org) !== previews) {
          await sample.handle.close();
          return { ok: false, error: "Your records were just moved. Refresh the page and run the sample again." };
        }
        const token = crypto.randomBytes(32).toString("base64url");
        const host = `${hostname}:${(servers[0].address() as AddressInfo).port}`;
        run = { ...sample, id: crypto.randomUUID(), org, previews, token, host, base: `http://${host}/${token}/files/`, dashboard: dashboard.origin };
        return { ok: true, run: run.id, url: `http://${host}/${token}/` };
      };
      sampleRunners.set(server, (org, request, origin) => inTurn(async () => {
        const { action, id, sha, run: wanted } = request as Record<string, unknown>;
        if (closed) throw new Error("Closed");
        if (action === "run") return start(org, id, sha, new URL(origin));
        if (action !== "stop") return { ok: false, error: "Unknown request." };
        // A tab that was replaced must not stop the sample that replaced it.
        if (run && wanted === run.id) await end();
        return { ok: true };
      }));
      stop = () => {
        closed = true;
        sampleRunners.delete(server);
        void inTurn(async () => {
          for (const item of servers) item.close();
          await end();
          servers = [];
        });
      };
      server.httpServer?.once("close", stop);
    },
  };
}
