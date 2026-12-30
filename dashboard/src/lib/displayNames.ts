export type DisplayNameInput = {
  title?: string | null;
  id?: string | null;
  kind: string;
  role?: string | null;
  timestamp?: string | null;
  attempt?: number | null;
  ordinal?: number | null;
};

const approved: Record<string, string> = {
  "role-reviewer": "Code reviewer", "role-security-reviewer": "Security reviewer",
  "role-implementer": "Implementer", "role-planner": "Planner", "role-tester": "Tester",
  "role-monitor": "Work monitor", injector: "Instruction selection",
  "session-enforcement": "Session checks", "workflow-complete": "Workflow completion",
  "role-coordinator": "Coordinator", "role-researcher": "Researcher", "feature-delivery": "Feature delivery",
  "feature-delivery-v2": "Feature delivery v2",
  "assigned-paths": "Work outside assigned files", verification: "Reported verification failure",
  "policy-auth": "External API authorization", "policy-assigned-paths": "Assigned file boundaries",
  "policy-dependency-verification": "Dependency verification", "policy-destructive-ops": "Destructive operation safeguards",
  "policy-native-delegation": "Native agent delegation", "policy-pr-changelist": "Pull request changelist",
  "policy-secrets": "Secret handling", "policy-test-integrity": "Test integrity",
  "policy-token-runaway-guard": "Token runaway guard",
};

const unsafeTitle = (value: string, id?: string | null): boolean => {
  const v = value.trim();
  if (!v || (id && v.toLowerCase() === id.trim().toLowerCase())) return true;
  return /^(?:[a-f\d]{24,}|[0-9a-f]{8}-[0-9a-f-]{27,}|(?:run|trace|eval|ref|job)[-_][a-z\d]{8,})$/i.test(v)
    || /^[a-z][a-z0-9]*(?:-[a-z0-9]+){1,}$/i.test(v)
    || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)
    || /^[a-z]:[\\/]/i.test(v)
    || /^\/(?:[^\s]+\/)+[^\s]*$/.test(v);
};

export function timeLabel(timestamp?: string | null): string {
  if (!timestamp) return "Time unavailable";
  const date = new Date(timestamp);
  if (!Number.isFinite(date.getTime())) return "Time unavailable";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function titleCase(value: string): string {
  return value.replace(/[_-]+/g, " ").replace(/\b\p{L}/gu, (letter) => letter.toUpperCase());
}

export function displayName({ title, id, kind, role, timestamp, attempt, ordinal }: DisplayNameInput): string {
  if (title && !unsafeTitle(title, id)) return title.trim();
  const roleKey = role?.trim().toLowerCase();
  const idKey = id?.trim().toLowerCase();
  const known = (roleKey && Object.hasOwn(approved, roleKey) ? approved[roleKey] : undefined)
    || (idKey && Object.hasOwn(approved, idKey) ? approved[idKey] : undefined);
  if (known) {
    const details = [timestamp ? timeLabel(timestamp) : "", Number.isInteger(attempt) && attempt! > 0 ? `Attempt ${attempt}` : ""].filter(Boolean);
    return details.length ? `${known} · ${details.join(" · ")}` : known;
  }
  const categoryKey = kind.toLowerCase();
  const category = Object.hasOwn(approved, categoryKey) ? approved[categoryKey] : titleCase(kind.trim() || "Record");
  const number = Number.isInteger(ordinal) && ordinal! > 0 ? ` ${ordinal}` : "";
  return `${category}${number} · Name unavailable`;
}

function safeDefinitionId(key: string, name: string): boolean {
  return key.length <= 128 && /^[a-z0-9][a-z0-9_.-]*$/.test(name) &&
    !/^(?:(?:id|run|trace|eval|ref|job)[-_.][a-f0-9]{8,}|[a-f0-9]{24,}|[a-f0-9]{8}-[a-f0-9-]{27,})$|(?:^|[-_.])(?:sk|gh[pousr]|github[-_]pat|akia)[-_.]?[a-z0-9_-]{16,}$/i.test(name);
}

// Definitions in workflow snapshots use public IDs. Keep their fallback separate
// from generic titles and IDs coming from traces, tasks and references.
export function definitionName(kind: "workflow" | "role", id?: string | null): string {
  const key = id?.trim().toLowerCase() ?? "";
  if (Object.hasOwn(approved, key)) return approved[key];
  const name = kind === "role" ? key.replace(/^role[-_]/, "") : key;
  if (!safeDefinitionId(key, name)) return displayName({ kind });
  return name.split(/[-_.]+/).map(word => {
    if (["api", "qa", "ui", "pr"].includes(word)) return word.toUpperCase();
    return titleCase(word);
  }).join(" ");
}

// A proposal can reference new definitions without a catalog title yet.
export function proposalDefinitionName(kind: "workflow" | "role" | "policy", id: string, title?: string): string {
  if (title && !unsafeTitle(title, id)) return title.trim();
  const key = id.trim().toLowerCase();
  if (Object.hasOwn(approved, key)) return approved[key];
  const name = key.replace(/^(?:role|policy|workflow)[-_]/, "");
  return safeDefinitionId(key, name) ? id.trim() : displayName({ kind });
}

export function faultLabel(code?: string | null): string {
  if (!code?.trim()) return "Reason unavailable";
  const normalized = code.trim().toLowerCase();
  if (normalized === "assigned-paths") return approved[normalized];
  if (normalized === "verification") return approved[normalized];
  if (normalized === "role-injection") return "Role check failed. Reason unavailable.";
  return "Reason unavailable";
}
