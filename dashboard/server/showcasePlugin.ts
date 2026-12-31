import type { Plugin } from "vite";
import { constants, type BigIntStats } from "node:fs";
import { lstat, open, readFile, realpath, stat } from "node:fs/promises";
import path from "node:path";
import { pipeline } from "node:stream";
import {
  extractHostname, isAllowedHost, isAuthoringEnabled, isLocalOrigin, isLoopbackRemoteAddress, isResolvedServerHostLoopback,
} from "./authoringPlugin.ts";
import { buildPythonPath, liveOrganizationRegistries, recordsDir, resolvePythonExe, resolveRepoRoot } from "./liveDataPlugin.ts";
import { jsonWorker } from "./panelWorker.ts";
import { showcasePickups, showcaseSavers, type SaveReply } from "./projectBoardPlugin.ts";

const PREVIEWS = /^\/api\/orgs\/([^/]+)\/previews(?:\/|$)/;
const PREVIEW = /^\/api\/orgs\/([a-z0-9][a-z0-9-]*)\/previews\/([0-9a-f]{64})(\/thumb)?$/;
const HASH = /^[0-9a-f]{64}$/;
const TYPES = new Map([
  ["png", "image/png"], ["jpg", "image/jpeg"], ["webp", "image/webp"], ["gif", "image/gif"],
  ["mp4", "video/mp4"], ["mov", "video/quicktime"], ["webm", "video/webm"],
]);
const PICKUP_MS = 5000;
const CONTINUE_MS = 100;
const RETRY_MS = 30_000;
// Without a board poll for this long, nobody has the page open.
const WATCHED_MS = 20_000;
const TIMEOUT_MS = 60_000;

type Saved = { ext: string; thumb: boolean };

function savedVersions(text: string): Map<string, Saved> {
  const files = new Map<string, Saved>();
  for (const item of JSON.parse(text).items) {
    for (const version of item?.versions ?? []) {
      if (version?.stored !== true || !HASH.test(version.sha) || !TYPES.has(version.ext)) continue;
      files.set(version.sha, { ext: version.ext, thumb: version.thumb === true });
    }
  }
  return files;
}

// A request may ask for one part. Anything else gets the whole file.
export function byteRange(header: string | undefined, size: number): { start: number; end: number } | "unsatisfiable" | null {
  const match = header?.match(/^bytes=(\d*)-(\d*)$/);
  if (!match || (!match[1] && !match[2])) return null;
  const last = match[2] ? Number(match[2]) : size - 1;
  if (!match[1]) return last ? { start: Math.max(0, size - last), end: size - 1 } : "unsatisfiable";
  const start = Number(match[1]);
  if (match[2] && last < start) return null;
  return start < size ? { start, end: Math.min(last, size - 1) } : "unsatisfiable";
}

// Opens a regular file that really is inside the media folder. The checks and the
// reply use the same open file, so swapping it in between changes nothing.
async function openMedia(previews: string, name: string) {
  const file = path.join(previews, "media", name);
  const plain = (info: BigIntStats) => info.isFile() && info.nlink === 1n;
  const before = await lstat(file, { bigint: true });
  const parent = await realpath(path.dirname(previews));
  if (!plain(before) || await realpath(file) !== path.join(parent, "previews", "media", name)) return null;
  const handle = await open(file, constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0));
  try {
    const opened = await handle.stat({ bigint: true });
    if (plain(opened) && opened.ino === before.ino && opened.dev === before.dev && opened.size > 0n) {
      return { handle, size: Number(opened.size) };
    }
  } catch { /* Refused below. */ }
  await handle.close();
  return null;
}

export default function showcasePlugin(repoRoot = resolveRepoRoot()): Plugin {
  let hostIsLoopback = true;
  let stop: (() => void) | undefined;
  return {
    name: "rr-showcase",
    apply: "serve",
    configResolved(config) {
      hostIsLoopback = isResolvedServerHostLoopback(config.server?.host);
    },
    closeBundle() {
      stop?.();
    },
    configureServer(server) {
      const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: buildPythonPath(repoRoot) };
      delete env.RR_WORKFLOW_OPERATOR_TOKEN;
      const worker = () => jsonWorker(resolvePythonExe(repoRoot), repoRoot, env, ["-m", "pipeline.showcase", "serve"]);
      const picker = worker();
      // The owner's choices never wait for a pickup.
      const choices = worker();

      const pickups = new Map<string, { polledAt: number; readyAt: number; wanted: boolean; failed?: boolean }>();
      let running = false;
      let choosing = 0;
      let closed = false;
      let timer: ReturnType<typeof setTimeout> | undefined;
      const pump = () => {
        clearTimeout(timer);
        if (closed || running || choosing) return;
        const now = Date.now();
        for (const pickup of pickups.values()) if (now - pickup.polledAt > WATCHED_MS) pickup.wanted = false;
        const next = [...pickups].filter(([, pickup]) => pickup.wanted).sort((a, b) => a[1].readyAt - b[1].readyAt)[0];
        if (!next) return;
        const [org, pickup] = next;
        if (pickup.readyAt > now) {
          timer = setTimeout(pump, pickup.readyAt - now);
          return;
        }
        running = true;
        pickup.wanted = false;
        pickup.readyAt = now + PICKUP_MS;
        picker.request({ kind: "pickup", org }, TIMEOUT_MS).then(reply => {
          pickup.failed = false;
          if ((reply as { more?: unknown }).more !== true) return;
          pickup.wanted = true;
          pickup.readyAt = Date.now() + CONTINUE_MS;
        }, () => {
          if (closed) return;
          pickup.readyAt = Date.now() + RETRY_MS;
          // Worker errors can name local paths, so only a fixed code is reported.
          if (!pickup.failed) console.warn(`[rr-showcase] pickup_failed org=${org}`);
          pickup.failed = true;
        }).finally(() => {
          running = false;
          pump();
        });
      };
      showcasePickups.set(server, org => {
        const pickup = pickups.get(org) ?? { polledAt: 0, readyAt: 0, wanted: false };
        pickups.set(org, pickup);
        pickup.polledAt = Date.now();
        pickup.wanted = true;
        pump();
      });
      // Both need the index lock, and a busy pickup would keep taking it first. The step
      // already running goes on. The next one waits until no choice is left.
      showcaseSavers.set(server, (org, request) => {
        choosing += 1;
        return (choices.request({ kind: "save", org, request }, TIMEOUT_MS) as Promise<SaveReply>).finally(() => {
          choosing -= 1;
          pump();
        });
      });
      stop = () => {
        closed = true;
        clearTimeout(timer);
        showcasePickups.delete(server);
        showcaseSavers.delete(server);
        picker.close();
        choices.close();
      };
      server.httpServer?.once("close", stop);

      const indexes = new Map<string, { signature: string; files: Promise<Map<string, Saved>> }>();
      const savedFile = async (previews: string, sha: string) => {
        const file = path.join(previews, "index.json");
        const info = await stat(file, { bigint: true });
        const signature = [info.ino, info.size, info.mtimeNs].join(":");
        let index = indexes.get(previews);
        if (index?.signature !== signature) {
          index = { signature, files: readFile(file, "utf8").then(savedVersions) };
          indexes.set(previews, index);
        }
        try {
          return (await index.files).get(sha);
        } catch (error) {
          if (indexes.get(previews) === index) indexes.delete(previews);
          throw error;
        }
      };

      server.middlewares.use(async (req, res, next) => {
        const pathname = (req.url ?? "/").split("?")[0];
        if (!PREVIEWS.test(pathname)) return next();
        const refuse = (status: number) => {
          res.statusCode = status;
          res.setHeader("Cache-Control", "no-store");
          res.end();
        };
        // Previews never leave this computer.
        if (!hostIsLoopback || !isAuthoringEnabled() || !isLoopbackRemoteAddress(req.socket?.remoteAddress)) return refuse(404);
        const host = typeof req.headers.host === "string" ? req.headers.host : "";
        const site = req.headers["sec-fetch-site"];
        if (!host || !isAllowedHost(extractHostname(host)) || !isLocalOrigin(req, host) ||
            (site !== undefined && site !== "same-origin" && site !== "none")) return refuse(403);
        const route = pathname.match(PREVIEW);
        if (!route || (req.method !== "GET" && req.method !== "HEAD")) return refuse(404);
        const [, org, sha, thumb] = route;
        try {
          if (org !== "default") {
            const orgs = await liveOrganizationRegistries.get(server)?.();
            if (!orgs?.some(item => item.id === org)) return refuse(404);
          }
          const data = org === "default" ? recordsDir(repoRoot, "data") : path.join(recordsDir(repoRoot, "orgs"), org, "data");
          const previews = path.join(data, "previews");
          const saved = await savedFile(previews, sha);
          if (!saved || (thumb && !saved.thumb)) return refuse(404);
          const media = await openMedia(previews, thumb ? `${sha}.thumb.webp` : `${sha}.${saved.ext}`);
          if (!media) return refuse(404);
          const { handle, size } = media;
          const etag = `"${sha}${thumb ? "-thumb" : ""}"`;
          const current = !req.headers["if-range"] || req.headers["if-range"] === etag;
          const range = current ? byteRange(req.headers.range, size) : null;
          res.setHeader("X-Content-Type-Options", "nosniff");
          res.setHeader("Content-Security-Policy", "sandbox; default-src 'none'");
          res.setHeader("Cross-Origin-Resource-Policy", "same-origin");
          res.setHeader("Accept-Ranges", "bytes");
          // Asked for on every use, so a removed file is gone from the browser too.
          res.setHeader("Cache-Control", "private, no-cache");
          res.setHeader("ETag", etag);
          if (req.headers["if-none-match"]?.split(",").some(tag => tag.trim().replace(/^W\//, "") === etag)) {
            await handle.close();
            res.statusCode = 304;
            return res.end();
          }
          if (range === "unsatisfiable") {
            await handle.close();
            res.setHeader("Content-Range", `bytes */${size}`);
            return refuse(416);
          }
          res.setHeader("Content-Type", thumb ? "image/webp" : TYPES.get(saved.ext)!);
          res.setHeader("Content-Disposition", "inline");
          const { start, end } = range ?? { start: 0, end: size - 1 };
          res.setHeader("Content-Length", end - start + 1);
          if (range) {
            res.statusCode = 206;
            res.setHeader("Content-Range", `bytes ${start}-${end}/${size}`);
          }
          if (req.method === "HEAD" || res.destroyed) {
            await handle.close();
            res.end();
            return;
          }
          // Closes the file when it ends, fails or the browser leaves.
          pipeline(handle.createReadStream({ start, end }), res, () => {});
        } catch {
          // Missing files and unreadable indexes look the same from outside.
          if (!res.headersSent) return refuse(404);
          res.destroy();
        }
      });
    },
  };
}
