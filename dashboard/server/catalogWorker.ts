import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createInterface } from "node:readline";

type Kind = "catalog" | "workflow" | "orgs";
type Request = {
  kind: Kind;
  org: string;
  timeout?: ReturnType<typeof setTimeout>;
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
};

// One request in flight per child. A protocol error retires the process so a
// late reply can never be mistaken for a different organization's response.
export function catalogWorker(python: string, cwd: string, env: NodeJS.ProcessEnv) {
  let child: ChildProcessWithoutNullStreams | undefined;
  let active: Request | undefined;
  const queue: Request[] = [];
  let closed = false;
  const unavailable = () => new Error("Catalog unavailable");

  function retire() {
    const previous = child;
    child = undefined;
    previous?.kill("SIGKILL");
    clearTimeout(active?.timeout);
    active?.reject(unavailable());
    active = undefined;
    for (const request of queue.splice(0)) {
      clearTimeout(request.timeout);
      request.reject(unavailable());
    }
  }

  function start() {
    const worker = spawn(python, ["-B", "-P", "-m", "pipeline.live_catalog"], {
      cwd, env, windowsHide: true, stdio: ["pipe", "pipe", "pipe"],
    });
    child = worker;
    const failed = () => { if (child === worker) retire(); };
    worker.once("error", failed);
    worker.once("close", failed);
    worker.stdin.on("error", failed);
    worker.stderr.resume();
    const output = createInterface({ input: worker.stdout, crlfDelay: Infinity });
    output.on("error", failed);
    output.on("line", line => {
      if (child !== worker) return;
      if (!active) return retire();
      try {
        const reply = JSON.parse(line);
        if (reply?.ok === true && reply.data && typeof reply.data === "object") {
          active.resolve(reply.data);
        } else if (reply?.ok === false) {
          active.reject(unavailable());
        } else {
          return retire();
        }
      } catch {
        return retire();
      }
      clearTimeout(active.timeout);
      active = undefined;
      pump();
    });
    return worker;
  }

  function pump() {
    if (closed || active || !queue.length) return;
    active = queue.shift()!;
    try {
      const worker = child ?? start();
      const { kind, org } = active;
      worker.stdin.write(JSON.stringify({ kind, org }) + "\n");
    } catch {
      retire();
    }
  }

  return {
    request(kind: Kind, org: string) {
      return new Promise<unknown>((resolve, reject) => {
        if (closed || queue.length >= 32) return reject(unavailable());
        const request: Request = { kind, org, resolve, reject };
        request.timeout = setTimeout(() => {
          if (active === request) return retire();
          const index = queue.indexOf(request);
          if (index >= 0) {
            queue.splice(index, 1);
            reject(unavailable());
          }
        }, kind === "orgs" ? 10_000 : 30_000);
        queue.push(request);
        pump();
      });
    },
    close() {
      closed = true;
      retire();
    },
  };
}
