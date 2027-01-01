import { useEffect, useState } from "react";
import { countWords, createPoller, fileStem, type Reading, type UsageData, type WorkItem } from "./projectBoard.ts";

export type Membership = {
  id: string; name: string; project: string; project_id: string; last_activity: string | null;
  sessions: string[]; shared_sessions?: string[]; managed_runs: string[];
};
type SessionBoard = { version: string; features: Membership[] };
type State = { board: SessionBoard | null; reading: Reading | null; error: string | null; missing: boolean };
const empty: State = { board: null, reading: null, error: null, missing: false };

export function sessionPoller(org: string, onChange: (state: State) => void,
  request: typeof fetch = fetch, isVisible = () => document.visibilityState === "visible") {
  return createPoller<State>({
    url: `/api/orgs/${encodeURIComponent(org)}/projects/sessions`, empty, request, onChange,
    isVisible,
    accept(reply, state) {
      if (reply === null) return state;
      const board = reply as SessionBoard;
      if (!Array.isArray(board.features) || !board.features.every(f =>
        Array.isArray(f.sessions) && Array.isArray(f.managed_runs))) throw new Error("Invalid board");
      return { ...state, board };
    },
  });
}

export function useSessionBoard(org: string | null) {
  const [current, set] = useState<{ org: string; state: State }>();
  useEffect(() => {
    if (!org) return;
    const poll = sessionPoller(org, state => set({ org, state }));
    document.addEventListener("visibilitychange", poll.visibilityChanged);
    queueMicrotask(poll.start);
    return () => {
      document.removeEventListener("visibilitychange", poll.visibilityChanged);
      poll.stop();
    };
  }, [org]);
  return current && current.org === org ? current.state : empty;
}

export function activityView(board: boolean, requested: string | null) {
  if (board && (!requested || requested === "features")) return "features";
  return requested === "groups" || requested === "all" ? requested : "sessions";
}

// Keep the filter on the way into a trace and on the return link.
export function activityLink(scope: string, params: URLSearchParams, local: boolean) {
  const query = new URLSearchParams(scope);
  for (const key of local ? ["flow", "feature", "view"] : ["flow"]) {
    const value = params.get(key);
    if (value) query.set(key, value);
  }
  return query.size ? "?" + query : "";
}

export const shared = "Shared with other work";
export const outside = "Not in a feature";
type NamedFeature = Pick<Membership, "id" | "name" | "last_activity">;

export function featureTitles(features: NamedFeature[]) {
  const titles = new Map<string, string>();
  for (const [name, matches] of groupWork(features, f => f.name)) {
    if (matches.length === 1) {
      titles.set(matches[0].id, name);
      continue;
    }
    const date = (f: NamedFeature) => {
      const time = Date.parse(f.last_activity ?? "");
      return Number.isFinite(time) ? new Date(time).toLocaleDateString(undefined, { dateStyle: "medium" }) : "Date unavailable";
    };
    for (const [day, sameDay] of groupWork(matches, date)) {
      sameDay.forEach((f, i) => titles.set(f.id, name + " · " + day + (sameDay.length > 1 ? " (" + (i + 1) + ")" : "")));
    }
  }
  return titles;
}

export function workCount(sessions: number, runs: number) {
  return [sessions || !runs ? countWords(sessions, "session") : "", runs ? countWords(runs, "managed run") : ""]
    .filter(Boolean).join(" · ");
}

export function activityCount(visible: number, total: number | undefined, filtered: boolean) {
  if (total == null || visible >= total) return countWords(visible, "session");
  const count = `${visible} of ${countWords(total, "session")}`;
  if (filtered) return count + (visible === 1 ? " matches these filters" : " match these filters");
  return count + (visible === 1 ? " has recorded activity" : " have recorded activity");
}

type Roster = Pick<Membership, "sessions" | "id" | "shared_sessions" | "managed_runs">;

function sessionOwners(features: Roster[]) {
  const sessions = new Map<string, Set<string>>();
  for (const f of features) for (const name of f.sessions) {
    if (!sessions.has(name)) sessions.set(name, new Set());
    sessions.get(name)!.add(f.id);
  }
  for (const f of features) for (const name of f.shared_sessions ?? []) sessions.get(name)?.add(outside);
  return (names: string[]) => {
    const ids = new Set<string>();
    for (const name of names) {
      const matches = sessions.get(name);
      if (matches) for (const id of matches) ids.add(id);
      else ids.add(outside);
    }
    return ids;
  };
}

export function membership(features: Membership[]) {
  const owners = sessionOwners(features);
  const runs = new Map<string, string>();
  const titles = featureTitles(features);
  const byId = new Map(features.map(f => [f.id, f]));
  const multiple = new Set(features.map(f => f.project_id)).size > 1;
  for (const f of features) {
    for (const run of f.managed_runs) runs.set(run, f.id);
  }
  function group(names: string[]) {
    const ids = owners(names.map(fileStem));
    return ids.size > 1 ? shared : [...ids][0] ?? outside;
  }
  // Reviewed runs use their routing session name. Managed runs have a separate ID.
  const reviewed = (id: string) => runs.get(id) ?? group([id]);
  const title = (id: string) => titles.get(id) ?? id;
  const project = (id: string) => multiple ? byId.get(id)?.project : undefined;
  const sessionCount = (id: string) => byId.get(id)?.sessions.length;
  return { group, runs, reviewed, title, project, sessionCount };
}

export function groupWork<T>(items: T[], key: (item: T) => string) {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const id = key(item);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id)!.push(item);
  }
  return [...groups];
}

type Row = UsageData["rows"][number];
export function hasCounts(row: Row) {
  return row.status !== "unavailable" && row.usage_status !== "unavailable" && Number.isFinite(row.usage?.total);
}

export function uniqueUsage<T extends Row>(rows: T[]) {
  const unique = new Map<string, T>();
  for (const row of rows) {
    const old = unique.get(row.id);
    if (!old) unique.set(row.id, row);
    else unique.set(row.id, {
      ...old, ...row,
      sessions: [...new Set([...(old.sessions ?? []), ...(row.sessions ?? [])])],
      roles: [...new Set([...(old.roles ?? []), ...(row.roles ?? [])])],
      workflow_run_ids: [...new Set([...(old.workflow_run_ids ?? []), ...(row.workflow_run_ids ?? [])])],
    });
  }
  return [...unique.values()];
}

export function itemRoster(id: string, items: WorkItem[]) {
  const sessions = items.flatMap(item => item.file_stem ? [item.file_stem] : item.session_id ? [fileStem(item.session_id)] : []);
  const shared_sessions = items.flatMap(item => item.shared_stem && item.file_stem ? [item.file_stem] : []);
  const managed_runs = items.flatMap(item => item.kind === "managed_run" && item.run_id ? [item.run_id] : []);
  return { id, sessions, shared_sessions, managed_runs };
}

export function totals(rows: Row[], names: string[] = []) {
  const sessions = new Set(names);
  const recorded = new Set<string>();
  let tokens = 0, cost = 0, measured = 0, priced = 0;
  for (const row of rows) {
    for (const name of row.sessions ?? []) sessions.add(name);
    if (!hasCounts(row) || !row.usage) continue;
    measured++;
    for (const name of row.sessions ?? []) recorded.add(name);
    tokens += row.usage.total;
    if (row.cost != null && Number.isFinite(row.cost)) {
      priced++;
      cost += row.cost;
    }
  }
  return { sessions: sessions.size, recorded: recorded.size, tokens, cost, measured, priced, unpriced: priced < measured };
}

export const dollars = (amount: number) => {
  const digits = amount >= 1 ? 2 : 4;
  return "$" + amount.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
};

export function costLabel(value: ReturnType<typeof totals>) {
  if (!value.measured) return "Not recorded";
  if (!value.priced || (value.unpriced && !value.cost)) return "Price unavailable";
  return (value.unpriced ? "At least " : "") + dollars(value.cost);
}

export function coverage(value: ReturnType<typeof totals> & { managedRuns?: number }) {
  if (!value.sessions && value.managedRuns) return "Not recorded for " + workCount(0, value.managedRuns);
  if (!value.measured) return "Not recorded";
  if (!value.sessions) return "No linked sessions";
  return `Recorded for ${value.recorded} of ${value.sessions} ${value.sessions === 1 ? "session" : "sessions"}`;
}

function breakdown(rows: Row[], names?: string[], managedRuns = 0) {
  const roles = groupWork(rows, row => {
    const ids = [...new Set(row.roles)];
    return ids.length > 1 ? "Several roles" : ids[0] || "Role not recorded";
  }).map(([role, entries]) => ({ role, ...totals(entries) }))
    .sort((a, b) => b.cost - a.cost || b.tokens - a.tokens);
  return { ...totals(rows, names), roles, managedRuns };
}
export type Breakdown = ReturnType<typeof breakdown>;

export function featureUse<T extends Roster>(features: T[], data: UsageData) {
  const owners = sessionOwners(features);
  const unique = uniqueUsage(data.rows);
  const assigned = new Map<string, Row[]>();
  const overlaps = new Map<string, Row[]>();
  function append(map: Map<string, Row[]>, id: string, row: Row) {
    if (!map.has(id)) map.set(id, []);
    map.get(id)!.push(row);
  }
  for (const row of unique) {
    const ids = owners(row.sessions ?? []);
    if (ids.size > 1) {
      for (const id of ids) append(overlaps, id, row);
      append(assigned, shared, row);
    } else append(assigned, [...ids][0] ?? outside, row);
  }
  return {
    total: totals(unique),
    features: features.map(feature => ({
      feature, ...breakdown(assigned.get(feature.id) ?? [], feature.sessions, feature.managed_runs.length),
      shared: breakdown(overlaps.get(feature.id) ?? []),
    })),
    shared: breakdown(assigned.get(shared) ?? []),
    outside: breakdown(assigned.get(outside) ?? [], data.missing.filter(s => owners([s]).has(outside))),
  };
}

export function sortFeatureUse<T extends Breakdown & { feature: Membership }>(rows: T[], sort: string) {
  const time = (row: T) => Date.parse(row.feature.last_activity ?? "") || 0;
  return [...rows].sort((a, b) => {
    if (sort === "activity") return time(b) - time(a);
    if (sort === "sessions") return (b.sessions + b.managedRuns) - (a.sessions + a.managedRuns);
    if (sort === "tokens") return b.tokens - a.tokens || b.measured - a.measured;
    return b.cost - a.cost || b.priced - a.priced;
  });
}
