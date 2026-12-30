import { matchesTeamRun } from "./teamMap.ts";

export type WatchdogLimits = {
  token_warn: number;
  token_limit: number;
  cadence_turns: number;
};

type WatchdogProfileKey = { workflow_id: string; role_id: string };
export type WatchdogProfile = WatchdogProfileKey & WatchdogLimits & { overridden: boolean; invalid?: boolean };
export type WatchdogUpdate = WatchdogProfileKey & (WatchdogLimits | { reset: true });
export type WatchdogSession = WatchdogProfileKey & Pick<WatchdogLimits, "token_warn" | "token_limit"> & {
  session_id: string;
  team_id?: string | null;
  verdict: "warn" | "reset_or_compact" | "ok";
  reason: string;
  action: string;
  context_tokens: number | null;
  updated_at: string;
  completed: boolean;
  cancelled?: boolean;
  acknowledged: boolean;
};
export type WatchdogSnapshot = { ok: true; profiles: WatchdogProfile[]; sessions: WatchdogSession[] };
export type WatchdogAlertVerdict = Exclude<WatchdogSession["verdict"], "ok">;

type Definition = { id: string };
export type WatchdogTeam = { workflows: Definition[]; roles: Definition[] };
export type WatchdogDraft = Record<keyof WatchdogLimits, string>;

export function parseWatchdogLimits(draft: WatchdogDraft): WatchdogLimits | string {
  const token_warn = Number(draft.token_warn);
  const token_limit = Number(draft.token_limit);
  const cadence_turns = Number(draft.cadence_turns);
  if (!/^\d+$/.test(draft.token_warn) || !/^\d+$/.test(draft.token_limit) ||
      token_warn < 1 || token_warn >= token_limit || token_limit > 1_000_000) {
    return "Enter whole token counts. The warning must be below the reset limit, which can be at most 1,000,000.";
  }
  if (!/^\d+$/.test(draft.cadence_turns) || cadence_turns < 5 || cadence_turns > 10) {
    return "Enter a monitor cadence of 5 to 10 turns.";
  }
  return { token_warn, token_limit, cadence_turns };
}

export function scopeWatchdog(snapshot: WatchdogSnapshot, teamId?: string, team?: WatchdogTeam): WatchdogSnapshot {
  if (!teamId) return snapshot;
  const workflows = new Set(team?.workflows.map(({ id }) => id));
  const roles = new Set(team?.roles.map(({ id }) => id));
  const belongs = (row: WatchdogProfileKey) => workflows.has(row.workflow_id) && roles.has(row.role_id);
  return {
    ok: true,
    profiles: snapshot.profiles.filter(belongs),
    sessions: snapshot.sessions.filter(row => matchesTeamRun(row, teamId, false)),
  };
}

const severity = { reset_or_compact: 0, warn: 1, ok: 2 };
const closedSession = (row: WatchdogSession) => row.completed || row.cancelled === true;

export function watchdogSessions(rows: WatchdogSession[], profiles: WatchdogProfile[] = []) {
  const newestFirst = (a: WatchdogSession, b: WatchdogSession) => b.updated_at.localeCompare(a.updated_at);
  const byProfile = new Map(profiles
    .filter(profile => profile.invalid !== true && Number.isSafeInteger(profile.token_warn) &&
      profile.token_warn > 0 && Number.isSafeInteger(profile.token_limit) &&
      profile.token_limit > profile.token_warn)
    .map(profile => [`${profile.workflow_id}\0${profile.role_id}`, profile]));
  const previous: WatchdogSession[] = [];
  const current = rows.filter(row => {
    if (closedSession(row)) return false;
    if (row.verdict !== "warn" || !Number.isSafeInteger(row.context_tokens) ||
        !Number.isSafeInteger(row.token_warn) || row.token_warn <= 0 ||
        row.reason !== `context tokens reached warning threshold (${row.token_warn})`) return true;
    const profile = byProfile.get(`${row.workflow_id}\0${row.role_id}`);
    if (!profile || profile.token_warn <= row.token_warn ||
        row.context_tokens! < row.token_warn || row.context_tokens! >= profile.token_warn) return true;
    previous.push(row);
    return false;
  });
  return {
    current: current.sort((a, b) => severity[a.verdict] - severity[b.verdict] || newestFirst(a, b)),
    history: rows.filter(closedSession).sort(newestFirst),
    previous: previous.sort(newestFirst),
  };
}

export const watchdogDismissalStorageKey = (organization: string) => `rr.watchdog.dismissed.v1.${organization}`;
// Storage events reach other tabs only, so the shield also tells its own tab.
export const WATCHDOG_DISMISSALS_CHANGED = "rr:watchdog-dismissals";

export function watchdogAlertKey(row: WatchdogSession): string {
  return JSON.stringify([
    row.session_id, row.team_id ?? null, row.workflow_id, row.role_id, row.verdict, row.updated_at,
  ]);
}

export function parseWatchdogDismissals(value: string | null): Set<string> {
  if (value === null) return new Set();
  try {
    const parsed: unknown = JSON.parse(value);
    if (Array.isArray(parsed)) return new Set(parsed.filter(key => typeof key === "string"));
  } catch { /* Invalid browser storage starts with no dismissals. */ }
  return new Set();
}

export function dismissWatchdogAlerts(current: readonly WatchdogSession[], dismissed: ReadonlySet<string>) {
  const next = new Set(dismissed);
  const added: string[] = [];
  for (const row of current) {
    if (closedSession(row) || row.verdict === "ok") continue;
    const key = watchdogAlertKey(row);
    if (next.has(key)) continue;
    next.add(key);
    added.push(key);
  }
  return { dismissed: next, added };
}

export function undoWatchdogDismissals(dismissed: ReadonlySet<string>, added: readonly string[]) {
  const next = new Set(dismissed);
  for (const key of added) next.delete(key);
  return next;
}

export function triageWatchdogAlerts(
  current: WatchdogSession[],
  visible: ReadonlySet<WatchdogAlertVerdict>,
  dismissed: ReadonlySet<string>,
) {
  const alerts: WatchdogSession[] = [];
  const dismissedAlerts: WatchdogSession[] = [];
  const otherSessions: WatchdogSession[] = [];
  let warnings = 0;
  let stops = 0;

  for (const row of current) {
    if (row.verdict === "ok") {
      if (row.acknowledged) alerts.push(row);
      else otherSessions.push(row);
    } else if (dismissed.has(watchdogAlertKey(row))) {
      dismissedAlerts.push(row);
    } else {
      if (row.verdict === "warn") warnings++;
      else stops++;
      if (visible.has(row.verdict)) alerts.push(row);
    }
  }

  return { alerts, dismissedAlerts, otherSessions, warnings, stops };
}
