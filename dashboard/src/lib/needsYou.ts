// Data rules and polling for the "Needs you" list. Imported by node tests, so keep it
// free of "@/" paths and .tsx files.
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { definitionName } from "./displayNames.ts";
import { createPoller, durationWords, POLL_MS, type BoardFeature, type Reading } from "./projectBoard.ts";
import {
  parseWatchdogDismissals, triageWatchdogAlerts, WATCHDOG_DISMISSALS_CHANGED, watchdogDismissalStorageKey,
  watchdogSessions, type WatchdogSession,
} from "./watchdog.ts";

type ItemBase = {
  id: string; title: string; reason: string; action: string; since: string | null;
  feature: { id: string; name: string } | null;
};
export type NeedsItem = ItemBase & (
  | { kind: "stop" } & WatchdogSession
  | { kind: "run"; run_id: string | null; workflow_id: string | null; status: string }
  | { kind: "proposal"; proposal_id: string | null }
  | { kind: "chat"; wait: "permission" | "form" | "question" | "idle" | "turn_ended"; app: string; session_id: string }
);
type ChatItem = Extract<NeedsItem, { kind: "chat" }>;
export type NeedsSource = "stops" | "runs" | "proposals" | "chats";
type MaybeWaiting = { items: ChatItem[]; total: number };
type NeedsReply = {
  version: string; items: NeedsItem[]; unavailable: (NeedsSource | "board")[];
  // Missing from an older server.
  maybe?: MaybeWaiting;
};
export type NeedsState = { reply: NeedsReply | null; error: string | null; missing: boolean; reading: Reading | null };
export type NeedsYou = {
  // What still waits after the shield's dismissals, longest wait first.
  items: NeedsItem[];
  // Chats that may be waiting, newest first. Never part of a count or a feature's status.
  maybe: MaybeWaiting;
  // False until a first reply arrives.
  checked: boolean;
  // Sources that may hold items this list lacks.
  unavailable: NeedsSource[];
  // True when the saved project choices can't be read. The list is complete, but names no features.
  featuresUnknown: boolean;
  error: string | null;
  // True when this dashboard has no such service, as in a static export.
  missing: boolean;
  // Set while the service is still reading records for the first time.
  reading: Reading | null;
  reload: () => Promise<void>;
};

// Off the Projects page only the menu's count needs the list.
export const MENU_POLL_MS = 30_000;
const NO_ITEMS: NeedsItem[] = [];
export const NO_MAYBE: MaybeWaiting = { items: [], total: 0 };
const emptyState: NeedsState = { reply: null, error: null, missing: false, reading: null };

const startOf = (item: NeedsItem) => {
  const parsed = item.since ? Date.parse(item.since) : NaN;
  return Number.isFinite(parsed) ? parsed : Infinity;
};

export function waitingItems(items: NeedsItem[], dismissed: ReadonlySet<string>): NeedsItem[] {
  const stops = watchdogSessions(items.filter(item => item.kind === "stop")).current;
  const shown = new Set<unknown>(triageWatchdogAlerts(stops, new Set(["reset_or_compact"]), dismissed).alerts
    .filter(row => row.verdict === "reset_or_compact"));
  return items.filter(item => item.kind !== "stop" || shown.has(item)).sort((a, b) => {
    const [first, second] = [startOf(a), startOf(b)];
    return first === second ? a.id.localeCompare(b.id) : first < second ? -1 : 1;
  });
}

// Adds each feature's count, so its status always comes from the listed items.
export function withWaiting(features: BoardFeature[], items: NeedsItem[]): BoardFeature[] {
  const counts = new Map<string, number>();
  for (const { feature } of items) if (feature) counts.set(feature.id, (counts.get(feature.id) ?? 0) + 1);
  return counts.size ? features.map(feature => ({ ...feature, waiting: counts.get(feature.id) })) : features;
}

export function waitWords(item: NeedsItem, now: number): string {
  const start = startOf(item);
  return start === Infinity ? "Wait time not recorded" : `Waiting for ${durationWords(now - start)}`;
}

export function quietWords(item: ChatItem, now: number): string {
  const start = startOf(item);
  return start === Infinity ? "Time not recorded" : `No activity seen for ${durationWords(now - start)}`;
}

export const moreWords = ({ items, total }: MaybeWaiting) =>
  total > items.length ? `Showing the newest ${items.length} of ${total} chats.` : "";

export function kindWords(item: NeedsItem): string {
  if (item.kind === "chat") {
    if (item.wait === "permission") return "Permission prompt";
    if (item.wait === "form") return "Open form";
    return item.wait === "question" ? "Question for you" : "May be waiting";
  }
  if (item.kind === "stop") return "Session told to stop";
  if (item.kind === "proposal") return "Change to review";
  return item.status === "paused" ? "Run paused" : "Run needs attention";
}

export const itemTitle = (item: NeedsItem) =>
  item.kind === "run" && item.workflow_id ? definitionName("workflow", item.workflow_id) : item.title;

// The usual stop reason in plain words. Any other reason is shown as recorded.
export function reasonWords(item: NeedsItem): string {
  const limit = item.kind === "stop" && item.reason.match(/^context tokens reached reset limit \((\d+)\)$/)?.[1];
  return limit ? `The conversation got too long. It passed the limit of ${Number(limit).toLocaleString("en-US")} tokens.` : item.reason;
}

// These pages open for all teams, because the list covers all teams. A browser can't open a chat.
export function actionLink(item: NeedsItem): { to: string; label: string } | null {
  if (item.kind === "chat") return null;
  if (item.kind === "stop") return { to: "/studio?watchdog=open", label: "Open Watchdog in Studio" };
  if (item.kind === "run") {
    const params = new URLSearchParams({ view: "runs", ...(item.run_id ? { run: item.run_id } : {}) });
    return { to: `/workflow?${params}`, label: "Open run" };
  }
  const params = new URLSearchParams({ tab: "proposals", ...(item.proposal_id ? { proposal: item.proposal_id } : {}) });
  return { to: `/studio?${params}`, label: "Open proposal in Studio" };
}

const sourceWords: Record<NeedsSource, string> = {
  stops: "sessions told to stop", runs: "managed runs", proposals: "proposed changes", chats: "waiting chats",
};
export const FEATURES_UNKNOWN = "Could not read your saved project choices, so features are not shown here.";

export function splitUnavailable(names: NeedsReply["unavailable"]) {
  return { unavailable: names.filter(name => name !== "board"), featuresUnknown: names.includes("board") };
}

export const uncheckedWords = (sources: NeedsSource[]) =>
  `Could not check ${sources.map(source => sourceWords[source] ?? "some records").join(" or ")}. More may be waiting for you.`;

export const nothingWaiting = (needs: Omit<NeedsYou, "reload">) =>
  needs.checked && !needs.reading && !needs.error && !needs.unavailable.length && !needs.items.length;

export function tabLabel(needs: Omit<NeedsYou, "reload">): string {
  if (!needs.checked) return "Needs you";
  const partial = needs.reading || needs.error || needs.unavailable.length;
  const count = needs.items.length;
  if (!partial) return `Needs you (${count})`;
  return count ? `Needs you (${count}, not fully checked)` : "Needs you (not fully checked)";
}

export function createNeedsPoller(options: {
  url: string;
  isVisible: () => boolean;
  onChange: (state: NeedsState) => void;
  interval?: number;
  request?: (input: string, init: RequestInit) => Promise<Response>;
}) {
  return createPoller<NeedsState>({
    ...options,
    empty: emptyState,
    accept: (reply, state) => {
      if (reply === null) return state;
      const next = reply as NeedsReply;
      if (!Array.isArray(next?.items) || !Array.isArray(next.unavailable)) throw new Error("Invalid list");
      if (next.maybe && !Array.isArray(next.maybe.items)) throw new Error("Invalid list");
      return next.version && next.version === state.reply?.version ? state : { ...state, reply: next };
    },
  });
}

function subscribeDismissals(listener: () => void) {
  window.addEventListener("storage", listener);
  window.addEventListener(WATCHDOG_DISMISSALS_CHANGED, listener);
  return () => {
    window.removeEventListener("storage", listener);
    window.removeEventListener(WATCHDOG_DISMISSALS_CHANGED, listener);
  };
}

export function useNeedsYou(organization: string, onProjects: boolean): NeedsYou {
  const interval = onProjects ? POLL_MS : MENU_POLL_MS;
  const [state, setState] = useState<NeedsState>(emptyState);
  const poller = useRef<ReturnType<typeof createNeedsPoller> | null>(null);
  const latest = useRef(interval);
  latest.current = interval;
  // Changing the organization loads a new page, so the state never outlives it.
  useEffect(() => {
    const current = createNeedsPoller({
      url: `/api/orgs/${encodeURIComponent(organization)}/projects/needs`,
      isVisible: () => document.visibilityState === "visible",
      onChange: setState,
      interval: latest.current,
    });
    poller.current = current;
    document.addEventListener("visibilitychange", current.visibilityChanged);
    // Skip the setup that React Strict Mode cleans up at once.
    queueMicrotask(current.start);
    return () => {
      document.removeEventListener("visibilitychange", current.visibilityChanged);
      current.stop();
      poller.current = null;
    };
  }, [organization]);
  useEffect(() => { poller.current?.setInterval(interval); }, [interval]);

  const saved = useSyncExternalStore(subscribeDismissals, () => {
    try { return window.localStorage.getItem(watchdogDismissalStorageKey(organization)); }
    catch { return null; }
  });
  const { reply, error, missing, reading } = state;
  const items = useMemo(() => reply ? waitingItems(reply.items, parseWatchdogDismissals(saved)) : NO_ITEMS, [reply, saved]);
  const reload = useCallback(() => poller.current?.refresh(true) ?? Promise.resolve(), []);
  return { items, maybe: reply?.maybe ?? NO_MAYBE, checked: Boolean(reply), ...splitUnavailable(reply?.unavailable ?? []), error, missing, reading, reload };
}
