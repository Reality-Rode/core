import type { CheckView, EvalRow } from "./api";

export const checkSources = {
  "review-replay": "Review replays",
  role_check: "Role and rule checks",
  live_run: "Recorded activity",
  verification: "Checks of the verification process",
  startup: "Startup checks",
  playtest: "Supervised playtests",
  studio: "Studio checks",
  recovery: "Workflow recovery",
  memory: "Saved preference checks",
  approval: "Approval checks",
  shadowing: "Shadowing checks",
  portability: "Cross-industry checks",
  trial: "Trial evidence checks",
  unknown: "Unclassified records",
  completion: "Technical history",
} as const;

export function groupSources(rows: EvalRow[]): Map<keyof typeof checkSources, EvalRow[]> {
  const groups = new Map<keyof typeof checkSources, EvalRow[]>();
  for (const row of rows) {
    const source = row.source && Object.hasOwn(checkSources, row.source)
      ? row.source as keyof typeof checkSources
      : "unknown";
    const group = groups.get(source);
    if (group) group.push(row);
    else groups.set(source, [row]);
  }
  return groups;
}

function normalize(value: string) {
  return value.normalize("NFKC").trim().toLowerCase();
}

export function searchChecks(views: CheckView[], query: string): CheckView[] {
  const term = normalize(query);
  if (!term) return views;

  const exact: CheckView[] = [];
  const partial: CheckView[] = [];
  for (const view of views) {
    const names = [view.ref ?? "", view.traceRef ?? "", view.title, ...view.technical.map(({ value }) => value)];
    const descriptions = [view.purpose, view.expectedText, view.observedText, view.reason];
    if (names.some((name) => normalize(name) === term)) exact.push(view);
    else if ([...names, ...descriptions].some((text) => normalize(text).includes(term))) partial.push(view);
  }
  return [...exact, ...partial];
}

export function checkTime(row: EvalRow): string | undefined {
  return [row.occurred_at, row.timestamp].find((value) =>
    typeof value === "string" && /^\d{4}-\d{2}-\d{2}(?:T|$)/.test(value) && Number.isFinite(Date.parse(value))
  );
}

function newestFirst(a: EvalRow, b: EvalRow) {
  const aTime = checkTime(a);
  const bTime = checkTime(b);
  if (!aTime) return bTime ? 1 : 0;
  if (!bTime) return -1;
  return Date.parse(bTime) - Date.parse(aTime);
}

export function groupAttempts(rows: EvalRow[]): { key: string; rows: EvalRow[] }[] {
  const groups = new Map<string, EvalRow[]>();
  for (const [source, items] of groupSources(rows)) {
    for (const row of items) {
      // Keep the faults on the attempt. A passing retry can have a different fault set.
      const key = JSON.stringify([source, source === "review-replay" ? row.case_group : null, row.agent_id, row.task_id || [...(row.faults ?? [])].sort()]);
      const group = groups.get(key);
      if (group) group.push(row);
      else groups.set(key, [row]);
    }
  }
  return Array.from(groups, ([key, items]) => ({ key, rows: items.sort(newestFirst) }));
}

export function latestFailures(rows: EvalRow[], source: string, limit = 5): EvalRow[] {
  return rows.filter((row) => row.source === source && row.passed === false)
    .sort(newestFirst)
    .slice(0, Math.max(0, limit));
}
