import { createHash } from "node:crypto";

export type StudioReply = { status: number; payload: Record<string, unknown> };
export const GENERATION = new Set(["draft", "refine", "shadow/scenarios", "project/plan"]);

// A malformed or stale managed selection must reach the worker's validator,
// even if its provider field claims to be a legacy CLI or webhook.
export function usesStudioWorker(command: string, payload: Record<string, unknown>): boolean {
  return command === "shadow/scenarios" || command === "project/plan" ||
    payload.provider === "codex-local" || payload.provider === "gemini" || payload.provider === "claude-code" ||
    payload.provider === "claude-local" ||
    Object.hasOwn(payload, "handoff") || Object.hasOwn(payload, "answer") ||
    Object.hasOwn(payload, "choice") || Object.hasOwn(payload, "revision");
}

const ID = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
const pending: StudioReply = { status: 202, payload: { ok: true, pending: true } };
const refuse = (status: number, error: string): StudioReply => ({ status, payload: { ok: false, error } });

// One registry per authenticated dashboard boot. No prompts on disk or in URLs.
// Keep terminal replies briefly so a dropped status response is safe to repeat.
export function studioJobs(retentionMs = 10 * 60_000) {
  const jobs = new Map<string, { digest: string; reply: StudioReply }>();
  const key = (org: string, command: string, id: string) => JSON.stringify([org, command, id]);

  return {
    status(org: string, command: unknown, id: unknown) {
      if (typeof command !== "string" || !GENERATION.has(command) || typeof id !== "string" || !ID.test(id)) {
        return refuse(400, "REFUSE_REQUEST");
      }
      return jobs.get(key(org, command, id))?.reply ?? refuse(404, "REFUSE_JOB_EXPIRED");
    },
    submit(org: string, command: string, id: string, body: string, run: () => Promise<StudioReply>) {
      if (!GENERATION.has(command) || !ID.test(id)) return refuse(400, "REFUSE_REQUEST");
      const name = key(org, command, id);
      const digest = createHash("sha256").update(body).digest("hex");
      const existing = jobs.get(name);
      if (existing) return existing.digest === digest ? existing.reply : refuse(409, "REFUSE_JOB_CONFLICT");
      if (jobs.size >= 64 || Array.from(jobs.values()).some(job => job.reply === pending)) {
        return refuse(503, "REFUSE_BACKEND_BUSY");
      }
      const job = { digest, reply: pending };
      jobs.set(name, job);
      void Promise.resolve().then(run)
        .catch(() => refuse(503, "REFUSE_BACKEND"))
        .then(reply => {
          job.reply = reply;
          setTimeout(() => jobs.delete(name), retentionMs).unref();
        });
      return pending;
    },
  };
}
