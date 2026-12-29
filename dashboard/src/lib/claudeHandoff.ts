export type ClaudeRequest = {
  id: string;
  model: string;
  shell: "powershell" | "posix";
  folder: string | null;
  prompt: string;
};

const id = /^[a-f0-9]{32}$/;

export function claudeCommand(request: ClaudeRequest): string | null {
  // All command text is fixed apart from these two allowlisted values.
  if (!id.test(request.id) || !["sonnet", "opus", "haiku"].includes(request.model) ||
      !["powershell", "posix"].includes(request.shell) || typeof request.prompt !== "string") {
    throw new Error("REFUSE_HANDOFF_EXPIRED");
  }
  if (request.folder === null) return null;
  if (typeof request.folder !== "string" || !id.test(request.folder)) throw new Error("REFUSE_HANDOFF_EXPIRED");
  const folder = '"$HOME/.reality-rode/studio-claude/' + request.folder + '"';
  const run = 'claude --tools="" --permission-mode default --no-chrome --settings ./settings.json --strict-mcp-config --mcp-config ./connection.json --model ' + request.model +
    ' "Use studio_request to read my task, then return the result using studio_submit. Do not use other tools."';
  if (request.shell === "powershell") {
    return "& { Push-Location -LiteralPath " + folder + " -ErrorAction Stop; try { " + run + " } finally { Pop-Location } }";
  }
  return "(cd " + folder + " && " + run + ")";
}

export function pastedAnswer(text: string) {
  const answer = text.trim().replace(/^\x60{3}(?:json)?\s*\n([\s\S]*?)\n\x60{3}$/i, "$1").trim();
  if (!answer.startsWith("{") || !answer.endsWith("}") || new TextEncoder().encode(answer).length > 128 * 1024) {
    throw new Error("REFUSE_CLAUDE_RESULT");
  }
  return answer;
}
