export type ClaudeRequest = {
  id: string;
  model: string;
  prompt: string;
};

const maxReplyBytes = 128 * 1024;
export function preparedPrompt(task: ClaudeRequest | undefined, model: unknown): ClaudeRequest {
  if (!task || typeof task.id !== "string" || !/^[a-f0-9]{32}$/.test(task.id) ||
      !["sonnet", "opus", "haiku"].includes(task.model) || task.model !== model ||
      typeof task.prompt !== "string" || !task.prompt.trim() ||
      Object.keys(task).some(key => !["id", "model", "prompt"].includes(key))) {
    throw new Error("REFUSE_HANDOFF_EXPIRED");
  }
  return task;
}

// Accept Claude's Copy button (plain text), or a whole chat reply with a single
// fenced block. Leave the original object intact so the worker can detect
// duplicate keys, reject the wrong shape and enforce the domain rules.
export function pastedAnswer(text: string) {
  if (new TextEncoder().encode(text).length > maxReplyBytes + 8192) throw new Error("REFUSE_CLAUDE_SIZE");
  const trimmed = text.trim();
  let answer = trimmed;
  if (!trimmed.startsWith("{")) {
    const blocks = [...trimmed.matchAll(/^ *\x60{3}(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n *\x60{3}[ \t]*\r?$/gim)];
    if (blocks.length !== 1 || /[{}\x60]/.test(trimmed.replace(blocks[0][0], ""))) {
      throw new Error("REFUSE_CLAUDE_RESULT");
    }
    answer = blocks[0][1].trim();
  }
  if (new TextEncoder().encode(answer).length > maxReplyBytes) throw new Error("REFUSE_CLAUDE_SIZE");
  if (!answer.startsWith("{") || !answer.endsWith("}")) throw new Error("REFUSE_CLAUDE_RESULT");
  try { JSON.parse(answer); } catch { throw new Error("REFUSE_CLAUDE_RESULT"); }
  return answer;
}

export const correctionPrompt = "Please check your last reply against the full instructions in my original prompt. Fix any missing or invalid details. Return the complete corrected JSON object in one code block, with no explanation. Do not use tools or edit files.";

// Cancelling a fetch can lose the ID of a request the worker already created.
// Let each preparation finish, including renewals, so we can release every ID.
export function claudeTickets(prepare: () => Promise<ClaudeRequest>, release: (id: string) => Promise<boolean>) {
  const issued = new Set<string>();
  let pending: Promise<ClaudeRequest> | undefined;
  let closed = false;
  return {
    async issue() {
      if (closed) throw new Error("REFUSE_CLAUDE_CANCELLED");
      pending = prepare().then(task => {
        issued.add(task.id);
        return task;
      });
      try {
        const task = await pending;
        if (closed) throw new Error("REFUSE_CLAUDE_CANCELLED");
        return task;
      } finally {
        pending = undefined;
      }
    },
    async cancel() {
      closed = true;
      let confirmed = true;
      try { await pending; } catch { confirmed = false; }
      const results = await Promise.all([...issued].map(release));
      return confirmed && results.every(Boolean);
    },
  };
}

// The worker discards old requests. If the user took a while in Claude,
// renew only the identical request, without sending their prompt anywhere.
export async function submitReply<T>(
  task: ClaudeRequest, answer: string, send: (id: string, answer: string) => Promise<T>,
  renew: () => Promise<ClaudeRequest>,
) {
  const content = pastedAnswer(answer);
  try {
    return await send(task.id, content);
  } catch (error) {
    if (!(error instanceof Error) || error.message !== "REFUSE_HANDOFF_EXPIRED") throw error;
  }
  const next = await renew();
  if (next.model !== task.model || next.prompt !== task.prompt) throw new Error("REFUSE_HANDOFF_EXPIRED");
  task.id = next.id;
  return send(task.id, content);
}
