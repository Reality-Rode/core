import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createInterface } from "node:readline";

type Request = {
  payload: object;
  timeoutMs: number;
  resolve: (value: unknown) => void;
  reject: (reason: Error) => void;
};

// One request in flight per child. A protocol error retires the process so a
// late reply can never be mistaken for a different organization's response.
export function jsonWorker(python: string, cwd: string, env: NodeJS.ProcessEnv, args: string[]) {
  let child: ChildProcessWithoutNullStreams | undefined;
  let active: Request | undefined;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  const queue: Request[] = [];
  let closed = false;
  const unavailable = () => new Error("Authoring worker unavailable");

  function retire() {
    clearTimeout(timeout);
    const previous = child;
    child = undefined;
    previous?.kill("SIGKILL");
    active?.reject(unavailable());
    active = undefined;
    for (const request of queue.splice(0)) request.reject(unavailable());
  }

  function start() {
    const worker = spawn(python, ["-B", "-P", ...args], {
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
      clearTimeout(timeout);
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
      const { payload, timeoutMs } = active;
      timeout = setTimeout(retire, timeoutMs);
      worker.stdin.write(JSON.stringify(payload) + "\n");
    } catch {
      retire();
    }
  }

  return {
    get pending() { return queue.length + Number(!!active); },
    warm() {
      if (!closed && !child) start();
    },
    request(payload: object, timeoutMs: number, signal?: AbortSignal) {
      return new Promise<unknown>((resolve, reject) => {
        if (closed || signal?.aborted || queue.length >= 32) return reject(unavailable());
        const request = { payload, timeoutMs, resolve, reject };
        // Let active reads finish cleaning up their private temporary trees.
        // An abandoned queued read should never start.
        signal?.addEventListener("abort", () => {
          const index = queue.indexOf(request);
          if (index >= 0) queue.splice(index, 1);
          reject(unavailable());
        }, { once: true });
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
