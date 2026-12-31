// A browser opens about six connections to one address. A first report can take 20 seconds or
// more, so reports share two of them. The rest stay free for pages, organizations and teams.
const LIMIT = 2;

let running = 0;
const waiting: (() => void)[] = [];

function release() {
  const next = waiting.shift();
  if (next) next();
  else running -= 1;
}

function acquire(signal?: AbortSignal): Promise<void> {
  signal?.throwIfAborted();
  if (running < LIMIT) {
    running += 1;
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const start = () => {
      signal?.removeEventListener("abort", leave);
      resolve();
    };
    const leave = () => {
      waiting.splice(waiting.indexOf(start), 1);
      reject(signal!.reason);
    };
    signal?.addEventListener("abort", leave, { once: true });
    waiting.push(start);
  });
}

/** Runs one report request, including reading its body, when a connection is free. */
export async function queueReport<T>(request: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  await acquire(signal);
  try {
    signal?.throwIfAborted();
    return await request();
  } finally {
    release();
  }
}
