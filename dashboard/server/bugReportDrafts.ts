import crypto from "node:crypto";
import { AREAS, IMPACTS, LIMITS, type Finding, type ReportDraft, type ReportFields } from "../src/lib/bugReports.ts";

// Drafts exist only in this object. Nothing here writes a file, starts a process
// or opens a connection, and there is no operation that sends a report.
const DRAFT_LIFETIME_MS = 24 * 60 * 60 * 1000;
const MAX_OPEN = 5;
const MAX_CLOSED = 500;
const OBSERVED = ["area", "impact", "issue", "steps", "environment"] as const;
const COMMON = new Set("the and but for with that this then than from into are was were has have had not its you your after before when while".split(" "));

const SENSITIVE: [RegExp, string][] = [
  [/-----BEGIN [A-Z0-9 ]{0,40}-----/, "a private key or certificate"],
  [/\bBearer[ \t]+[\w.~+/=-]{8,}/i, "an access token"],
  [/\b(?:sk-[\w-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|xox[a-z]-[\w-]{10,}|AIza[\w-]{30,})/, "an access key"],
  [/\beyJ[\w-]{8,}\.[\w-]{8,}/, "an access token"],
  [/(?:secret|token|api[_ -]?key|passw(?:or)?d|private[_ -]?key|access[_ -]?key)[\w.-]{0,32}["']?[ \t]*[:=][ \t]*["']?[^\s"',;]{4,}/i, "a password or key"],
  [/\b(?=[A-Za-z0-9+/_-]*[0-9])(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{32,}/, "a long code that may be a key"],
  [/[^\s@]+@[^\s@]+\.[^\s@]+/, "an email address"],
  [/\b[a-z][a-z0-9+.-]*:\/\/\S/i, "a link"],
  [/\b[a-z]:[\\/]|\\\\[\w.-]+\\|(?:^|[\s"'`(=])(?:~|\.{1,2})?\/[\w.-]+\/[\w./-]*/i, "a file or folder path"],
  [/\b[\w-]+(?:[\\/][\w.-]+)+\.[a-z]\w{0,4}\b/i, "a file or folder path"],
  [/Traceback \(most recent call last\)|^\s*at .+:\d+:\d+\)?\s*$|^\s*File ".+", line \d+/m, "raw error output"],
];

export class DraftError extends Error {
  status: number;
  findings: Finding[];
  constructor(status: number, message: string, findings: Finding[] = []) {
    super(message);
    this.status = status;
    this.findings = findings;
  }
}

type Topic = { scope: string; build: string; words: Set<string> };
type Open = Topic & { organization: string; created: number; draft: ReportDraft };

function plainRecord(value: unknown, allowed: readonly string[]): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).some(key => !allowed.includes(key))) {
    throw new DraftError(400, "The report has unexpected fields.");
  }
  return value as Record<string, unknown>;
}

function checkFields(value: Record<string, unknown>): ReportFields {
  const fields = {} as ReportFields;
  for (const key of Object.keys(LIMITS) as (keyof ReportFields)[]) {
    const text = value[key] ?? "";
    if (typeof text !== "string" || text.length > LIMITS[key] || /[\x00-\x08\x0b\x0c\x0e-\x1f]|\p{Surrogate}/u.test(text)) {
      throw new DraftError(400, `Check the ${key} field. It allows plain text up to ${LIMITS[key]} characters.`);
    }
    fields[key] = text.trim();
  }
  if (!AREAS.includes(fields.area) || !IMPACTS.includes(fields.impact)) throw new DraftError(400, "Choose a listed area and impact.");
  if (!fields.issue) throw new DraftError(400, "Describe what happened.");
  if (fields.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(fields.email)) throw new DraftError(400, "Check the email address.");
  const findings = (["issue", "steps", "environment"] as const).flatMap(field =>
    [...new Set(SENSITIVE.filter(([pattern]) => pattern.test(fields[field])).map(([, reason]) => reason))].map(reason => ({ field, reason })));
  if (findings.length) throw new DraftError(422, "Remove private details before this can be kept.", findings);
  return fields;
}

export function bugReportDrafts(now: () => number = Date.now) {
  const salt = crypto.randomBytes(32);
  const open = new Map<string, Open>();
  // Closed topics hold keyed hashes, so a dismissed report's text is gone.
  const closed: Topic[] = [];
  const hash = (...parts: string[]) => crypto.createHmac("sha256", salt).update(JSON.stringify(parts)).digest("base64");
  function words(text: string) {
    const found = (text.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) ?? []).filter(word => !COMMON.has(word));
    return new Set((found.length ? found : [text.toLowerCase()]).map(word => hash("word", word)));
  }

  function sameTopic(a: Topic, b: Topic) {
    if (a.scope !== b.scope || (a.build && b.build && a.build !== b.build)) return false;
    const shared = [...a.words].filter(word => b.words.has(word)).length;
    const smaller = Math.min(a.words.size, b.words.size);
    return shared === Math.max(a.words.size, b.words.size) || (shared >= 3 && shared / smaller >= 0.6);
  }

  function close(id: string) {
    const { scope, build, words } = open.get(id)!;
    open.delete(id);
    closed.push({ scope, build, words });
    if (closed.length > MAX_CLOSED) closed.shift();
  }

  function expire() {
    for (const [id, item] of open) if (now() - item.created >= DRAFT_LIFETIME_MS) close(id);
  }

  function find(organization: string, id: unknown) {
    expire();
    const item = typeof id === "string" ? open.get(id) : undefined;
    if (!item || item.organization !== organization) throw new DraftError(404, "This draft is no longer available.");
    return item;
  }

  return {
    /** An agent's only operation. The reply is the same for new, repeated and dismissed topics. */
    observe(organization: string, value: unknown): void {
      expire();
      const { task, ...rest } = plainRecord(value, ["task", ...OBSERVED]);
      if (typeof task !== "string" || !/^[\w.:-]{1,128}$/.test(task)) throw new DraftError(400, "Supply the current task ID.");
      const fields = checkFields(rest);
      const topic = {
        scope: hash("scope", organization, task, fields.area),
        build: fields.environment && hash("build", fields.environment.toLowerCase().replace(/\s+/g, " ")),
        words: words(fields.issue),
      };
      if (closed.some(item => sameTopic(item, topic))) return;
      const repeated = [...open.values()].find(item => sameTopic(item, topic));
      if (repeated) {
        repeated.draft.observations += 1;
        return;
      }
      if ([...open.values()].filter(item => item.organization === organization).length >= MAX_OPEN) {
        throw new DraftError(429, "Several drafts already wait for review.");
      }
      const id = crypto.randomUUID();
      open.set(id, { ...topic, organization, created: now(), draft: { id, revision: 1, observations: 1, source: "agent", fields } });
    },
    list(organization: string): ReportDraft[] {
      expire();
      return [...open.values()].filter(item => item.organization === organization).map(item => item.draft);
    },
    edit(organization: string, value: unknown): ReportDraft {
      const { id, revision, fields } = plainRecord(value, ["id", "revision", "fields"]);
      const item = find(organization, id);
      if (item.draft.revision !== revision) throw new DraftError(409, "This draft changed in another window. Close it and review it again.");
      const checked = checkFields(plainRecord(fields, Object.keys(LIMITS)));
      item.draft = { ...item.draft, revision: item.draft.revision + 1, fields: checked };
      return item.draft;
    },
    dismiss(organization: string, value: unknown): void {
      const { id } = plainRecord(value, ["id"]);
      close(find(organization, id).draft.id);
    },
  };
}
