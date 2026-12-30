/** Fields and limits match the support portal's report form. */
export const AREAS = ["Installation", "Project wizard", "Roles or policies", "Workflow or handoff", "Dashboard", "Website", "Unsure"];
export const IMPACTS = ["Blocked", "Workaround available", "Minor issue", "Unsure"];
export const LIMITS = { area: 40, impact: 30, issue: 2000, steps: 1500, environment: 160, email: 254 };

export type ReportFields = Record<keyof typeof LIMITS, string>;
export type ReportDraft = { id: string; revision: number; observations: number; source: "agent"; fields: ReportFields };
export type Finding = { field: keyof ReportFields; reason: string };

export class BugReportError extends Error {
  findings: Finding[];
  constructor(message: string, findings: Finding[] = []) {
    super(message);
    this.findings = findings;
  }
}

const token = () => document.querySelector('meta[name="rr-bug-report-token"]')?.getAttribute("content");

/** The local server adds the token only when bug report drafts are turned on. */
export const bugReportsAvailable = () => Boolean(token());

async function request<T>(organization: string, action = "", body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`/api/orgs/${encodeURIComponent(organization)}/bug-reports${action}`, {
    method: body ? "POST" : "GET", signal,
    headers: { Authorization: `Bearer ${token()}`, ...(body && { "Content-Type": "application/json" }) },
    ...(body && { body: JSON.stringify(body) }),
  });
  const reply = await response.json().catch(() => null);
  if (!response.ok || reply?.ok !== true) {
    throw new BugReportError(reply?.error ?? "The dashboard did not answer. Check that it is still running.", reply?.findings);
  }
  return reply as T;
}

export const listDrafts = (organization: string, signal?: AbortSignal) =>
  request<{ drafts: ReportDraft[] }>(organization, "", undefined, signal).then(reply => reply.drafts);
export const editDraft = (organization: string, draft: ReportDraft, fields: ReportFields) =>
  request<{ draft: ReportDraft }>(organization, "/edit", { id: draft.id, revision: draft.revision, fields }).then(reply => reply.draft);
export const dismissDraft = (organization: string, id: string) =>
  request<{ ok: true }>(organization, "/dismiss", { id });
