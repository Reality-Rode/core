import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { isIPv4 } from "node:net";
import { networkInterfaces } from "node:os";
import { pathToFileURL } from "node:url";
import { build } from "vite";

const desktop = "http://127.0.0.1:5173";
const port = 5174;
const reports = new Set([
  "agents.json", "economics.json", "evals.json", "experiments.json", "history.jsonl",
  "injection_benchmark.json", "knowledge.json", "metrics.json", "proposals.json",
  "traces.json", "usage.json", "workflow.json",
].map((file) => "/data/orgs/default/" + file));
const mime = {
  html: "text/html; charset=utf-8", css: "text/css", js: "text/javascript",
  woff: "font/woff", woff2: "font/woff2", png: "image/png", svg: "image/svg+xml",
};

export function selectNetwork(ip, interfaces = networkInterfaces()) {
  const matches = Object.values(interfaces).flat().filter((nic) =>
    nic.family === "IPv4" && !nic.internal && nic.address === ip);
  if (!isIPv4(ip) || !/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(ip) || matches.length !== 1) {
    throw new Error("Specify one trusted, attached private IPv4 address for the phone viewer.");
  }
  const { address, netmask } = matches[0];
  // Limit the trust decision to a small home subnet, even on a larger routed network.
  if (!/^255\.255\.255\.(0|128|192|224|240|248|252)$/.test(netmask)) {
    throw new Error("Use a trusted IPv4 subnet with a /24 through /30 mask.");
  }
  return { address, netmask };
}

export function allowedClient({ address, netmask }, peer, headers) {
  const host = address + ":" + port;
  if (!isIPv4(peer) || headers.host !== host ||
      (headers.origin !== undefined && headers.origin !== "http://" + host)) return false;
  const local = address.split(".");
  const mask = netmask.split(".");
  return peer.split(".").every((byte, i) => (byte & mask[i]) === (local[i] & mask[i]));
}

export function createViewer(network, assets, fetchData = fetch) {
  return createServer(async (req, res) => {
    res.setHeader("Cache-Control", "no-store");
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("Cross-Origin-Resource-Policy", "same-origin");
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'");
    const reject = (code) => res.writeHead(code).end();
    if (!allowedClient(network, req.socket.remoteAddress, req.headers)) return reject(403);
    if (req.method !== "GET") return reject(405);

    // Match the raw path. Only server-defined paths can reach the desktop server.
    const path = req.url.split("?")[0];
    if (path === "/api/orgs") {
      return res.writeHead(200, { "Content-Type": "application/json" })
        .end(JSON.stringify([{ id: "default", name: "Default · Read only" }]));
    }
    if (reports.has(path)) {
      try {
        const upstream = await fetchData(desktop + path, {
          redirect: "error", signal: AbortSignal.timeout(45_000),
        });
        const type = path.endsWith(".jsonl") ? "application/x-ndjson" : "application/json";
        if (upstream.status !== 200 || upstream.headers.get("content-type")?.split(";")[0] !== type) {
          await upstream.body?.cancel();
          return reject(503);
        }
        const data = Buffer.from(await upstream.arrayBuffer());
        return res.writeHead(200, { "Content-Type": type }).end(data);
      } catch {
        return reject(503);
      }
    }
    const page = path === "/" || /^\/o\/default(?:\/(?:[\w.-]|%[\da-fA-F]{2})+)*\/?$/.test(path);
    const key = page ? "/index.html" : path;
    const type = mime[key.split(".").at(-1)];
    if (!assets.has(key) || !type) return reject(404);
    res.writeHead(200, { "Content-Type": type }).end(assets.get(key));
  });
}

async function main() {
  const network = selectNetwork(process.argv[2]);
  // Build without public/data or Vite's development-only notes and authoring plugins.
  const bundle = await build({ publicDir: false, envFile: false, logLevel: "error",
    build: { write: false, sourcemap: false } });
  const assets = new Map();
  for (const file of bundle.output) {
    if (file.fileName === "index.html" || file.fileName.startsWith("assets/")) {
      assets.set("/" + file.fileName, file.type === "chunk" ? file.code : file.source);
    }
  }
  for (const image of ["reality-rode-logo.png", "reality-rode-mark.png"]) {
    assets.set("/" + image, await readFile("public/" + image));
  }
  const html = assets.get("/index.html");
  if (!html || /rr-(?:author|notes)-token|@vite\/client/i.test(String(html))) {
    throw new Error("Refusing to serve a development page on the LAN.");
  }
  const server = createViewer(network, assets);
  server.listen(port, network.address, () => {
    console.log("Trusted LAN, read only: http://" + network.address + ":" + port + "/o/default");
    console.log("Live data requires the desktop dashboard on " + desktop + ". Stop this viewer with Ctrl+C.");
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
