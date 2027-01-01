// Data rules and polling for the Projects page. Imported by node tests, so keep it
// free of "@/" paths and .tsx files.
import { useCallback, useEffect, useRef, useState } from "react";

export type CheckResult = { outcome: "passed" | "failed"; at: string };
export type BoardProject = {
  id: string; name: string; named: boolean; unsorted: number; unsorted_last_activity: string | null;
  // Added here when two projects share a name.
  label?: string;
  unsorted_previews?: number;
};
export type BoardFeature = {
  id: string; project_id: string; name: string; named: boolean; sessions: number; managed_runs: number;
  last_activity: string | null; last_result: CheckResult | null; attention: "failed" | "sent_back" | null;
  sent_back_at: string | null; role_id: string | null; done_at: string | null;
  merged: { id: string; name: string }[];
  // Earlier IDs of this feature, from before its chats had a branch. Missing from an older server.
  former?: string[];
  // Added here: how many listed items in this feature wait for the owner.
  waiting?: number;
  previews?: number;
  cover?: { id: string; sha: string; kind: "image" | "video" } | null;
};
export type Board = { version: string; revision: number; projects: BoardProject[]; features: BoardFeature[] };
export type WorkItem = {
  key: string; kind: "session" | "managed_run"; session_id: string | null; file_stem?: string; shared_stem?: boolean; run_id: string | null;
  title: string; role_id: string | null; workflow_id: string | null; provider: string | null;
  updated_at: string | null; last_result: CheckResult | null; sent_back_at: string | null; moved: boolean;
};
export const ACTIVE_MS = 15 * 60_000;
export const POLL_MS = 5000;
// A first read answers with its progress and is asked again at once.
export const READING_MS = 250;
export type Reading = { done: number; total: number };
export const readingWords = ({ done, total }: Reading) =>
  `Reading your records: ${done.toLocaleString("en-US")} of ${total.toLocaleString("en-US")}. This is only slow the first time.`;
export const CLOCK_MS = 30_000;
export const FEATURE_LIMIT = 12;
export const MAX_MOVE = 500;
export const MAX_NAME = 120;

const time = (value: string | null | undefined): number => {
  const parsed = value ? Date.parse(value) : NaN;
  return Number.isFinite(parsed) ? parsed : 0;
};

export function durationWords(ms: number): string {
  const minutes = Math.floor(Math.max(0, ms) / 60_000);
  if (minutes < 1) return "less than a minute";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return hours === 1 ? "1 hour" : `${hours} hours`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "1 day" : `${days} days`;
}

export function agoWords(value: string | null, now: number): string {
  if (!time(value)) return "time not recorded";
  const elapsed = now - time(value);
  return elapsed < 60_000 ? "just now" : `${durationWords(elapsed)} ago`;
}

export const countWords = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

// An open page or a saved link can still name an earlier ID.
export const findFeature = (features: BoardFeature[], id: string) =>
  features.find(feature => feature.id === id) ?? features.find(feature => feature.former?.includes(id));

export type StatusKey = "needs" | "attention" | "active" | "quiet" | "done";
export type FeatureStatus = { key: StatusKey; label: string; time: string; note: string | null };

export function featureStatus(feature: BoardFeature, now: number): FeatureStatus {
  const last = time(feature.last_activity);
  const waiting = feature.waiting ? `${countWords(feature.waiting, "item")} waiting for you` : null;
  if (feature.done_at) {
    return {
      key: "done", label: "Done", time: `Marked done ${agoWords(feature.done_at, now)}`,
      note: [waiting, last > time(feature.done_at) ? "New activity since you marked it done" : null]
        .filter(Boolean).join(". ") || null,
    };
  }
  if (waiting) {
    return {
      key: "needs", label: "Needs you", time: `Last activity ${agoWords(feature.last_activity, now)}`, note: waiting,
    };
  }
  if (feature.attention) {
    return {
      key: "attention", label: "Needs attention", time: `Last activity ${agoWords(feature.last_activity, now)}`,
      note: feature.attention === "failed" ? "The last check failed" : "A reviewer sent work back",
    };
  }
  if (last && now - last <= ACTIVE_MS) {
    return { key: "active", label: "Active", time: `Active ${agoWords(feature.last_activity, now)}`, note: null };
  }
  return {
    key: "quiet", label: "Quiet", note: null,
    time: last ? `Quiet for ${durationWords(now - last)}` : "No activity time recorded",
  };
}

export const resultWords = (result: CheckResult | null) =>
  result ? (result.outcome === "passed" ? "Last check passed" : "Last check failed") : "No check recorded";

const RANK: Record<StatusKey, number> = { needs: 0, attention: 1, active: 2, quiet: 3, done: 4 };

export function sortFeatures(features: BoardFeature[], now: number): BoardFeature[] {
  return [...features].sort((a, b) => RANK[featureStatus(a, now).key] - RANK[featureStatus(b, now).key]
    || time(b.last_activity) - time(a.last_activity) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
}

export const projectName = (project: BoardProject) => project.label ?? project.name;

// Clones can share a folder name. Numbering by ID keeps each heading the same from poll to poll.
export function labelProjects(projects: BoardProject[]): BoardProject[] {
  const seen = new Map<string, number>();
  const labels = new Map<string, string>();
  for (const project of [...projects].sort((a, b) => a.id.localeCompare(b.id))) {
    const key = project.name.toLowerCase();
    const count = (seen.get(key) ?? 0) + 1;
    seen.set(key, count);
    labels.set(project.id, count > 1 ? `${project.name} (${count})` : project.name);
  }
  return projects.map(project => ({ ...project, label: labels.get(project.id) }));
}

export type ProjectGroup = {
  project: BoardProject; features: BoardFeature[]; showUnsorted: boolean; rank: number; lastActivity: number;
};
export type BoardFilter = { query: string; status: StatusKey | "all" };

export function groupBoard(board: Board, now: number, { query, status }: BoardFilter): ProjectGroup[] {
  const needle = query.trim().toLowerCase();
  const byProject = new Map<string, BoardFeature[]>();
  for (const feature of board.features) {
    const list = byProject.get(feature.project_id);
    if (list) list.push(feature);
    else byProject.set(feature.project_id, [feature]);
  }
  const groups: ProjectGroup[] = [];
  for (const project of board.projects) {
    const all = byProject.get(project.id) ?? [];
    const projectMatches = !needle || projectName(project).toLowerCase().includes(needle);
    const features = sortFeatures(all.filter(feature =>
      (projectMatches || feature.name.toLowerCase().includes(needle))
      && (status === "all" || featureStatus(feature, now).key === status)), now);
    // Unsorted work has no status and no name, so only the project's name finds it.
    const showUnsorted = project.unsorted > 0 && status === "all" && projectMatches;
    if (!features.length && !showUnsorted) continue;
    groups.push({
      project, features, showUnsorted,
      // Projects that need you lead, then those needing attention. The rest go by activity.
      rank: Math.min(RANK.active, ...all.map(feature => RANK[featureStatus(feature, now).key])),
      lastActivity: all.reduce((latest, feature) => Math.max(latest, time(feature.last_activity)),
        time(project.unsorted_last_activity)),
    });
  }
  return groups.sort((a, b) => a.rank - b.rank
    || b.lastActivity - a.lastActivity || projectName(a.project).localeCompare(projectName(b.project)));
}

export type UsageData = {
  rows: {
    id: string; cost?: number | null; roles?: string[]; sessions?: string[]; workflow_run_ids?: string[]; status?: string; usage_status?: string;
    usage: { total: number } | null;
  }[];
  missing: string[];
};
export type TokenUse =
  | { recorded: 0; pieces: number }
  | { recorded: number; pieces: number; total: number; partial: boolean };

// Usage records name sessions by their saved file name.
export const fileStem = (session: string) => session.trim().replace(/[^A-Za-z0-9._-]/gu, "_");

export function tokenUse(items: WorkItem[], usage: UsageData): TokenUse {
  const bySession = new Map<string, UsageData["rows"]>();
  const byRun = new Map<string, UsageData["rows"]>();
  const add = (map: Map<string, UsageData["rows"]>, key: string, row: UsageData["rows"][number]) => {
    const list = map.get(key);
    if (list) list.push(row);
    else map.set(key, [row]);
  };
  for (const row of usage.rows) {
    for (const session of row.sessions ?? []) add(bySession, fileStem(session), row);
    for (const run of row.workflow_run_ids ?? []) add(byRun, run, row);
  }
  const missing = new Set(usage.missing.map(fileStem));
  // A turn shared by several sessions has one record and is added once.
  const counted = new Map<string, number>();
  let recorded = 0;
  let gaps = false;
  for (const item of items) {
    const stem = item.session_id ? fileStem(item.session_id) : null;
    const rows = item.kind === "managed_run"
      ? byRun.get(item.run_id ?? "") ?? []
      : bySession.get(stem ?? "") ?? [];
    let measured = false;
    for (const row of rows) {
      if (!row.usage || row.status === "unavailable" || row.usage_status === "unavailable") { gaps = true; continue; }
      if (row.status === "incomplete") gaps = true;
      counted.set(row.id, row.usage.total);
      measured = true;
    }
    if (measured) recorded += 1;
    if (stem && missing.has(stem)) gaps = true;
  }
  if (!recorded) return { recorded: 0, pieces: items.length };
  return {
    recorded, pieces: items.length, partial: gaps || recorded < items.length,
    total: [...counted.values()].reduce((sum, value) => sum + value, 0),
  };
}

export type BoardState = {
  board: Board | null;
  error: string | null;
  // True when this dashboard has no board service, as in a static export.
  missing: boolean;
  // Features the latest successful poll lacks but the one before it had.
  held: BoardFeature[];
  // Set while the service is still reading records for the first time.
  reading: Reading | null;
};
const NOTHING_HELD: BoardFeature[] = [];
export const emptyBoardState: BoardState = { board: null, error: null, missing: false, held: NOTHING_HELD, reading: null };

type PollState = { error: string | null; missing: boolean; reading: Reading | null };
type Request = (input: string, init: RequestInit) => Promise<Response>;

// Reads one address again and again while the page is visible. "accept" turns a reply into
// the next state, throws when the reply is not valid and gets null when nothing changed.
export function createPoller<State extends PollState>({
  url, isVisible, onChange, empty, accept, interval = POLL_MS, request = (input, init) => fetch(input, init),
}: {
  url: string;
  isVisible: () => boolean;
  onChange: (state: State) => void;
  empty: State;
  accept: (reply: unknown, state: State) => State;
  interval?: number;
  request?: Request;
}) {
  let state = empty;
  let received = false;
  let etag: string | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let startedAt = -Infinity;
  let running: Promise<void> | null = null;
  let again = false;
  let stopped = false;
  const controller = new AbortController();

  const emit = (next: State) => {
    if (stopped || (Object.keys(next) as (keyof State)[]).every(key => next[key] === state[key])) return;
    state = next;
    onChange(state);
  };
  const succeeded = (reply: unknown) => emit({ ...accept(reply, state), error: null, missing: false, reading: null });
  const pause = () => state.reading ? READING_MS : interval;

  async function load(conditional: boolean) {
    try {
      const response = await request(url, {
        cache: "no-store",
        signal: controller.signal,
        headers: conditional && etag ? { "If-None-Match": etag } : {},
      });
      if (response.status === 304) return succeeded(null);
      const json = response.headers.get("Content-Type")?.includes("json") ?? false;
      if (response.ok && json) {
        const reply = await response.json();
        // Progress is not a result, so whatever is on screen stays.
        if (reply?.reading) emit({ ...state, error: null, missing: false, reading: reply.reading });
        else succeeded(reply);
        received = true;
        if (reply.reading) return;
        etag = response.headers.get("ETag") ?? `"${reply.version}"`;
        return;
      }
      // A static copy answers with a page or a plain 404 instead of the service.
      if (!received && (response.ok || response.status === 404)) return emit({ ...state, error: null, missing: true });
      // The service explains some failures itself, such as a saved board it cannot read.
      const reason = json ? (await response.json().catch(() => null))?.error : null;
      emit({ ...state, error: typeof reason === "string" ? reason : `The records could not be read (HTTP ${response.status}).`, missing: false, reading: null });
    } catch {
      if (!controller.signal.aborted) emit({ ...state, error: "The records could not be read.", missing: false, reading: null });
    }
  }

  // "fresh" skips the version check and runs after any request already in flight.
  function refresh(fresh = false): Promise<void> {
    if (stopped) return Promise.resolve();
    clearTimeout(timer);
    if (running) {
      if (fresh) again = true;
      return running;
    }
    startedAt = Date.now();
    running = (async () => {
      let conditional = !fresh;
      do {
        again = false;
        await load(conditional);
        conditional = false;
      } while (again && !stopped);
    })().finally(() => {
      running = null;
      if (!stopped && !state.missing && isVisible()) timer = setTimeout(() => void refresh(), pause());
    });
    return running;
  }

  // Asks now, or once the pause since the last request has passed.
  function resume() {
    if (stopped || running || state.missing || !isVisible()) return;
    clearTimeout(timer);
    const wait = Math.min(pause(), pause() - (Date.now() - startedAt));
    if (wait > 0) timer = setTimeout(() => void refresh(), wait);
    else void refresh();
  }

  return {
    refresh,
    start: resume,
    visibilityChanged: () => {
      if (isVisible()) resume();
      else clearTimeout(timer);
    },
    setInterval: (value: number) => {
      if (value === interval) return;
      interval = value;
      resume();
    },
    stop: () => {
      stopped = true;
      clearTimeout(timer);
      controller.abort();
    },
  };
}

export function createBoardPoller(options: {
  url: string;
  isVisible: () => boolean;
  onChange: (state: BoardState) => void;
  request?: Request;
}) {
  let seen: Board | null = null;
  return createPoller<BoardState>({
    ...options,
    empty: emptyBoardState,
    accept: (reply, state) => {
      let board = state.board;
      if (reply !== null) {
        const next = reply as Board;
        if (!Array.isArray(next?.projects) || !Array.isArray(next.features)) throw new Error("Invalid board");
        if (board?.version !== next.version || board.revision !== next.revision) {
          board = { ...next, projects: labelProjects(next.projects) };
        }
      }
      const present = new Set(board?.features.map(feature => feature.id));
      const lost = seen && seen !== board ? seen.features.filter(feature => !present.has(feature.id)) : [];
      seen = board;
      return { ...state, board, held: lost.length ? lost : NOTHING_HELD };
    },
  });
}

export function useProjectBoard(organization: string) {
  const [state, setState] = useState<{ organization: string } & BoardState>({ organization, ...emptyBoardState });
  const poller = useRef<ReturnType<typeof createBoardPoller> | null>(null);
  useEffect(() => {
    const current = createBoardPoller({
      url: `/api/orgs/${encodeURIComponent(organization)}/projects`,
      isVisible: () => document.visibilityState === "visible",
      onChange: next => setState({ organization, ...next }),
    });
    poller.current = current;
    setState({ organization, ...emptyBoardState });
    document.addEventListener("visibilitychange", current.visibilityChanged);
    // Skip the setup that React Strict Mode cleans up at once.
    queueMicrotask(current.start);
    return () => {
      document.removeEventListener("visibilitychange", current.visibilityChanged);
      current.stop();
      poller.current = null;
    };
  }, [organization]);
  const reload = useCallback(() => poller.current?.refresh(true) ?? Promise.resolve(), []);
  return { ...(state.organization === organization ? state : emptyBoardState), reload };
}

export type BoardChange =
  | { action: "rename_project"; project_id: string; name: string }
  | { action: "rename"; feature_id: string; name: string }
  | { action: "create"; name: string; items: string[] }
  | { action: "move"; items: string[]; feature_id: string | null }
  | { action: "merge"; feature_id: string; into: string }
  | { action: "unmerge"; feature_id: string }
  | { action: "done"; feature_id: string; done: boolean };
export type SaveResult = { error: string | null; featureId?: string };
export type SaveChange = (change: BoardChange) => Promise<SaveResult>;

// One save at a time for the whole tab, so it outlives the view that started it.
let saving = false;
const savingListeners = new Set<() => void>();
export const savingStore = {
  get: () => saving,
  subscribe: (listener: () => void) => {
    savingListeners.add(listener);
    return () => { savingListeners.delete(listener); };
  },
};
function setSaving(value: boolean) {
  saving = value;
  for (const listener of savingListeners) listener();
}

export function createBoardSaver({ revision, send, reload }: {
  revision: () => number;
  send: (body: BoardChange & { revision: number }) => Promise<{ revision: number; feature_id?: string }>;
  reload: () => Promise<void>;
}): SaveChange {
  // The reply's revision covers a board that has not been read again yet.
  let saved = 0;
  return async change => {
    if (saving) return { error: "Another change is still saving. Try again in a moment." };
    setSaving(true);
    try {
      const reply = await send({ ...change, revision: Math.max(revision(), saved) });
      saved = reply.revision;
      await reload();
      return { error: null, featureId: reply.feature_id };
    } catch (failure) {
      // Reload so a refused stale change can be tried again against the current board.
      saved = 0;
      await reload();
      return { error: failure instanceof Error ? failure.message : "The change was not saved." };
    } finally {
      setSaving(false);
    }
  };
}

// Statuses age on their own, so the clock ticks without asking the server.
export function useClock(interval = CLOCK_MS): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const timer = setInterval(tick, interval);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [interval]);
  return now;
}
