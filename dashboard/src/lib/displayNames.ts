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

// Titles from the selected organization's own definitions. The shell sets them when
// its catalog loads. Changing organization reloads the page.
let savedNames: ReadonlyMap<string, string> = new Map();

export function setSavedNames(definitions: Iterable<{ id: string; name?: string }>) {
  const next = new Map<string, string>();
  for (const { id, name } of definitions) {
    if (name && !opaqueTitle(name, id)) next.set(id.trim().toLowerCase(), name.trim());
  }
  savedNames = next;
}

export const savedName = (id: string): string | undefined => savedNames.get(id.trim().toLowerCase());

const knownName = (id?: string | null): string | undefined => {
  const key = id?.trim().toLowerCase();
  if (!key) return undefined;
  return savedName(key) ?? (Object.hasOwn(approved, key) ? approved[key] : undefined);
};

const opaqueTitle = (value: string, id?: string | null): boolean => {
  const v = value.trim();
  if (!v || (id && v.toLowerCase() === id.trim().toLowerCase())) return true;
  return /^(?:[a-f\d]{24,}|[0-9a-f]{8}-[0-9a-f-]{27,}|(?:run|trace|eval|ref|job)[-_][a-z\d]{8,})$/i.test(v)
    || /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)
    || /^[a-z]:[\\/]/i.test(v)
    || /^\/(?:[^\s]+\/)+[^\s]*$/.test(v);
};

// Titles from records can be slugs. A definition's own title was chosen by a person, so "Co-Producer" is fine there.
const unsafeTitle = (value: string, id?: string | null): boolean =>
  opaqueTitle(value, id) || /^[a-z][a-z0-9]*(?:-[a-z0-9]+){1,}$/i.test(value.trim());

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
  const known = knownName(role) || (role && nameFromId(definitionKind(role), role)) || knownName(id);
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

export type DefinitionKind = "workflow" | "role" | "policy";

export function definitionKind(id?: string | null): DefinitionKind {
  return id?.startsWith("policy-") ? "policy" : "role";
}

// Roles, policies and workflows have public IDs, so an untitled one can use its ID as
// a name. Keep this separate from run, task and reference IDs, which stay hidden.
export function nameFromId(kind: DefinitionKind, id: string): string | undefined {
  const key = id.trim().toLowerCase();
  const name = kind === "workflow" ? key : key.replace(kind === "role" ? /^role[-_]/ : /^policy[-_]/, "");
  // Rules suggested in chat have a random ID that says nothing about them.
  if (!safeDefinitionId(key, name) || /^feedback-[a-f0-9]{32}$/.test(name)) return undefined;
  return name.split(/[-_.]+/).map(word => {
    if (["api", "qa", "ui", "ux", "pr"].includes(word)) return word.toUpperCase();
    return titleCase(word);
  }).join(" ").trim();
}

export function definitionName(kind: DefinitionKind, id?: string | null): string {
  return knownName(id) || nameFromId(kind, id ?? "") || displayName({ kind });
}

/** Name any library document. Notes, facts and procedures drop the prefix and date that saving adds to the ID. */
export function documentName({ id, type, title }: { id: string; type?: string | null; title?: string | null }): string {
  const chosen = title && !opaqueTitle(title, id) ? title.trim() : undefined;
  // The team map leaves out inactive and expired definitions, so their title comes from the document.
  if (type === "role" || type === "policy" || type === "workflow") return savedName(id) ?? chosen ?? definitionName(type, id);
  if (chosen) return chosen;
  const slug = id.trim().toLowerCase().replace(/^(?:note|fact|proposal)-/, "").replace(/-\d{8}$/, "");
  const name = /[a-z]/.test(slug) ? nameFromId("workflow", slug) : undefined;
  return name ? name[0] + name.slice(1).split(" ").map(word => word === word.toUpperCase() ? word : word.toLowerCase()).join(" ")
    : displayName({ kind: type || "document" });
}

// A proposal can reference new definitions without a catalog title yet.
export function proposalDefinitionName(kind: "workflow" | "role" | "policy", id: string, title?: string): string {
  if (title && !unsafeTitle(title, id)) return title.trim();
  const known = knownName(id);
  if (known) return known;
  const key = id.trim().toLowerCase();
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
