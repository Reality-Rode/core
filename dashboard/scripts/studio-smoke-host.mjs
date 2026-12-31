// Serves the built Studio from a disposable checkout with organizations alpha and beta, and drives it in a headless browser.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { cp, mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { build, createServer } from "vite";
import authoringPlugin from "../server/authoringPlugin.ts";
import { catalogWorker } from "../server/catalogWorker.ts";

const dashboard = fileURLToPath(new URL("../", import.meta.url));
const repo = path.resolve(dashboard, "..");
const host = "127.0.0.1";
const fixtureParent = path.dirname(repo);
async function copySources(root) {
  const packageNames = await readdir(path.join(repo, "packages"));
  for (const name of packageNames) {
    const sourceDir = path.join("packages", name, "src");
    try {
      await cp(path.join(repo, sourceDir), path.join(root, sourceDir), { recursive: true });
    } catch (error) {
      if (error.code !== "ENOENT" && error.code !== "ENOTDIR") throw error;
    }
  }
  await cp(path.join(repo, "pyproject.toml"), path.join(root, "pyproject.toml"));
  await cp(path.join(repo, "shared", "policies"), path.join(root, "shared", "policies"), { recursive: true });
  return packageNames.map(name => path.join(root, "packages", name, "src")).join(path.delimiter);
}

function catalogPlugin(worker) {
  return {
    name: "rr-studio-smoke-catalog",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const pathname = new URL(req.url, "http://" + host).pathname;
        const match = pathname.match(/^\/data\/orgs\/(alpha|beta)\/(catalog|workflow)\.json$/);
        // Studio requests provider status on mount. Keep model access outside this fixture.
        const provider = pathname.match(/^\/api\/(?:orgs\/(?:alpha|beta)\/)?author\/(provider\/.*|providers|draft|refine|shadow\/scenarios)$/);
        if (provider) {
          res.setHeader("Content-Type", "application/json");
          if (provider[1] === "provider/catalog") {
            res.end(JSON.stringify({ ok: true, providers: [], default: null }));
          } else if (provider[1] === "providers") {
            res.end(JSON.stringify({ ok: true, providers: [] }));
          } else {
            res.statusCode = 403;
            res.end(JSON.stringify({ ok: false, error: "Providers are disabled in the Studio smoke fixture" }));
          }
          return;
        }
        if (!match && pathname !== "/api/orgs") return next();
        try {
          const data = match ? await worker.request(match[2], match[1]) : await worker.request("orgs", "default");
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify(data));
        } catch (error) {
          next(error);
        }
      });
    },
  };
}

export async function until(label, read) {
  const deadline = Date.now() + 20_000;
  do {
    const result = await read();
    if (result) return result;
    await sleep(100);
  } while (Date.now() < deadline);
  assert.fail("Timed out waiting for " + label);
}

async function withBrowser(root, test) {
  const executable = process.env.RR_SMOKE_BROWSER || (process.platform === "win32"
    ? "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
    : process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "chromium");
  const profile = path.join(root, "browser");
  const browser = spawn(executable, [
    "--headless", "--no-first-run", "--disable-background-networking", "--disable-gpu", "--no-proxy-server",
    "--user-data-dir=" + profile, "--remote-debugging-port=0",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE " + host, "about:blank",
  ], { stdio: "ignore", windowsHide: true });
  let launchError;
  const closed = once(browser, "close").catch(error => { launchError = error; });
  let socket;
  try {
    const port = await until("Chromium DevTools (set RR_SMOKE_BROWSER to override)", async () => {
      if (launchError) throw launchError;
      if (browser.exitCode !== null) throw new Error("Headless browser exited (" + browser.exitCode + ")");
      try {
        return (await readFile(path.join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0];
      } catch (error) {
        if (error.code !== "ENOENT" && error.code !== "EBUSY") throw error;
      }
    });
    const tabs = await fetch("http://" + host + ":" + port + "/json/list", { signal: AbortSignal.timeout(5000) });
    const tab = (await tabs.json()).find(item => item.type === "page" && item.url === "about:blank");
    assert.ok(tab, "Headless browser started with a blank tab");
    socket = new WebSocket(tab.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, { once: true });
      socket.addEventListener("error", reject, { once: true });
    });

    let nextId = 0;
    function cdp(method, params = {}) {
      const id = ++nextId;
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => finish(reject, new Error("DevTools timed out: " + method)), 15_000);
        const disconnected = () => finish(reject, new Error("DevTools disconnected: " + method));
        const finish = (callback, value) => {
          clearTimeout(timeout);
          socket.removeEventListener("message", receive);
          socket.removeEventListener("close", disconnected);
          callback(value);
        };
        const receive = ({ data }) => {
          const reply = JSON.parse(data);
          if (reply.id !== id) return;
          if (reply.error) finish(reject, new Error(reply.error.message));
          else finish(resolve, reply.result);
        };
        socket.addEventListener("message", receive);
        socket.addEventListener("close", disconnected);
        socket.send(JSON.stringify({ id, method, params }));
      });
    }
    async function evaluate(fn, ...args) {
      const response = await cdp("Runtime.evaluate", {
        expression: "(" + fn + ")(..." + JSON.stringify(args) + ")", returnByValue: true,
      });
      assert.ok(!response.exceptionDetails, response.exceptionDetails?.exception?.description ?? "Studio DOM exception");
      return response.result.value;
    }
    const pageErrors = [];
    socket.addEventListener("message", ({ data }) => {
      const { method, params } = JSON.parse(data);
      if (method === "Runtime.exceptionThrown") pageErrors.push(params.exceptionDetails.text);
    });
    await cdp("Runtime.enable");
    await cdp("Page.enable");
    try {
      await test(cdp, evaluate);
    } catch (error) {
      const body = await evaluate(() => document.body?.innerText).catch(() => "");
      throw new Error(error.message + "\n" + body, { cause: error });
    }
    assert.deepEqual(pageErrors, []);
  } finally {
    socket?.close();
    if (browser.exitCode === null) browser.kill();
    await Promise.race([closed, sleep(3000, undefined, { ref: false })]);
  }
}

export async function runStudioSmoke({ prefix, fixture, check }) {
  const root = await mkdtemp(path.join(fixtureParent, prefix));
  const previousHost = process.env.RR_DASHBOARD_HOST;
  const previousPath = process.env.PYTHONPATH;
  let server;
  let worker;
  try {
    process.env.RR_DASHBOARD_HOST = host;
    process.env.PYTHONPATH = "";
    const pythonPath = await copySources(root);
    await fixture(root);
    const client = path.join(root, "client");
    await build({
      configFile: false, root: dashboard, publicDir: false, logLevel: "error",
      resolve: { alias: { "@": path.join(dashboard, "src") } },
      plugins: [react(), tailwindcss()], build: { outDir: client },
    });
    worker = catalogWorker(process.env.RR_PYTHON || "python", root,
      { ...process.env, PYTHONPATH: pythonPath, PYTHONIOENCODING: "utf-8" });
    server = await createServer({
      configFile: false, root: client, publicDir: false, cacheDir: path.join(root, "vite-cache"), logLevel: "error",
      plugins: [catalogPlugin(worker), authoringPlugin(root)],
      server: { host, port: 0, strictPort: true, ws: false, fs: { allow: [client] } },
    });
    await server.listen(0);
    const { port } = server.httpServer.address();
    assert.notEqual(port, 5173);
    const origin = "http://" + host + ":" + port;
    await withBrowser(root, (cdp, evaluate) => check(root, origin, cdp, evaluate));
  } finally {
    await server?.close();
    worker?.close();
    if (previousHost === undefined) delete process.env.RR_DASHBOARD_HOST;
    else process.env.RR_DASHBOARD_HOST = previousHost;
    if (previousPath === undefined) delete process.env.PYTHONPATH;
    else process.env.PYTHONPATH = previousPath;
    assert.equal(path.dirname(path.resolve(root)), fixtureParent);
    assert.ok(path.basename(root).startsWith(prefix));
    await rm(root, { recursive: true, force: true, maxRetries: 8, retryDelay: 200 });
  }
}
