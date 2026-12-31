// A browser opens about six connections to one address. A first report can take 20 seconds or
// more, so reports share three of them. The rest stay free for pages, organizations and teams.
const LIMIT = 3;

let running = 0;
const waiting: { page: string; start: () => void }[] = [];
const currentPage = () => window.location.pathname;

function release() {
  // The page on screen goes before requests left over from an earlier page.
  const index = Math.max(0, waiting.findIndex(({ page }) => page === currentPage()));
  const [next] = waiting.splice(index, 1);
  if (next) next.start();
  else running -= 1;
}

function acquire(signal?: AbortSignal): Promise<void> {
  signal?.throwIfAborted();
  if (running < LIMIT) {
    running += 1;
    return Promise.resolve();
  }
  return new Promise((resolve, reject) => {
    const request = {
      page: currentPage(),
      start: () => {
        signal?.removeEventListener("abort", leave);
        resolve();
      },
    };
    const leave = () => {
      waiting.splice(waiting.indexOf(request), 1);
      reject(signal!.reason);
    };
    signal?.addEventListener("abort", leave, { once: true });
    waiting.push(request);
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
