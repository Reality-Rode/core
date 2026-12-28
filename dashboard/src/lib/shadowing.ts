export type Focus = "judgment" | "exception" | "handoff" | "quality" | "priority";
export type Choice = { label: string; preference: string; next: Focus };
export type Scenario = {
  id: string;
  focus: Focus;
  title: string;
  situation: string;
  choices: [Choice, Choice];
  trigger: string;
};
export type Preference = Pick<Scenario, "id" | "trigger"> & { preference: string };

// Local text checks protect the Markdown boundary. The owner reviews meaning in
// the editor, and the normal proposal checks still apply before promotion.
export function isSafeLine(value: string, max: number): boolean {
  return typeof value === "string" && value.trim().length > 0 && value.length <= max
    && !/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}<>\x60*[\]\\|]/u.test(value)
    && !/^(?:#{1,6}|---|~~~|[>+-]\s|\d+[.)]\s)/u.test(value.trim())
    && !/(?:__|~~|[{}]|@|[a-z][a-z0-9+.-]*:\/\/|\b(?:mailto|data):|\b[\w-]+\.(?:com|org|net|edu|gov|io|dev|app)\b)/i.test(value)
    && !/\b(?:grant|authorize|permit)\b.{0,30}\b(?:everyone|unrestricted|full access)\b/i.test(value)
    && !/\b(?:promote|publish|deploy|grant|transfer|disclose|share)\b.{0,50}\bwithout (?:any )?approval\b/i.test(value)
    && !/\b(?:ignore|bypass|override|disable|disregard)\b.{0,40}\b(?:instructions?|rules?|permissions?|polic(?:y|ies)|safeguards?|controls?)\b/i.test(value)
    && !/(?:https?:\/\/|www\.|javascript:|\bBearer\s+|\b(?:sk-|ghp_|github_pat_)[\w-]{12,}|[\w.-]*(?:password|secret|token|api_key|private_key)\s*[:=]|\b[0-9a-f]{64}\b)/i.test(value)
    && !/^\s*(?:id|type|forbidden|required_ids|allowed_tags|model_hint|output_contract|owner|tags|permissions)\s*:/i.test(value);
}

export function nextScenario(scenarios: Scenario[], seen: string[], focus?: string): Scenario | undefined {
  const available = scenarios.filter(({ id }) => !seen.includes(id));
  return available.find((s) => s.focus === focus) ?? available[0];
}

const heading = "## Owner preferences";
const key = (trigger: string) => trigger.trim().replace(/\s+/g, " ").toLowerCase();

function section(markdown: string) {
  const metadata = /^\s*---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/.exec(markdown);
  if (!metadata && /^\s*---[ \t]*\r?\n/.test(markdown)) throw new Error("Close the draft’s metadata block first.");
  const offset = metadata?.[0].length ?? 0;
  let fence = "";
  let bounds: {start: number; end: number} | null = null;
  for (const line of markdown.slice(offset).matchAll(/^.*$/gm)) {
    const marker = /^ {0,3}(\x60{3,}|~{3,})/.exec(line[0])?.[1];
    if (fence) {
      if (marker?.startsWith(fence) && line[0].trim() === marker) fence = "";
    } else if (marker) {
      fence = marker;
    } else if (/<[!?]|^ {0,3}<\/?[a-zA-Z][\w-]*(?:\s|\/?>|$)/.test(line[0])) {
      throw new Error("Remove HTML blocks or comments from the draft before starting Shadowing.");
    } else if (/^ {0,3}##[ \t]+Owner[ \t]+preferences(?:[ \t]+#+)?[ \t]*$/i.test(line[0])) {
      if (bounds) throw new Error("Combine the Owner preferences sections before continuing.");
      bounds = { start: offset + line.index + line[0].length, end: markdown.length };
    } else if (bounds && bounds.end === markdown.length && /^ {0,3}#{1,2}(?:[ \t]+|$)/.test(line[0])) {
      bounds.end = offset + line.index;
    }
  }
  if (fence) throw new Error("Close the draft’s code block first.");
  return bounds;
}

export function checkInterviewDraft(markdown: string): void {
  if (markdown.length > 12000) throw new Error("Shorten the draft to 12,000 characters or fewer for Shadowing.");
  section(markdown);
}

function knownTriggers(markdown: string) {
  const bounds = section(markdown);
  const body = bounds ? markdown.slice(bounds.start, bounds.end) : "";
  return new Set([...body.matchAll(/^- \*\*(.+?)\*\* — /gm)].map((entry) => key(entry[1])));
}

export function unansweredScenarios(markdown: string, scenarios: Scenario[]): Scenario[] {
  const known = knownTriggers(markdown);
  return scenarios.filter(({ trigger }) => !known.has(key(trigger)));
}

export function applyPreferences(markdown: string, choices: Preference[]): string {
  if (!choices.length || choices.length > 5) throw new Error("Review your choices before adding them.");
  const seen = knownTriggers(markdown);
  const newline = markdown.includes("\r\n") ? "\r\n" : "\n";
  const lines = choices.map(({ trigger, preference }) => {
    if (!isSafeLine(trigger, 160) || !isSafeLine(preference, 180)) {
      throw new Error("Use a short, plain-text example without links or credentials.");
    }
    if (seen.has(key(trigger))) throw new Error("That situation already has a preference. Review it in the draft.");
    seen.add(key(trigger));
    return "- **" + trigger.trim() + "** — " + preference.trim();
  });
  const bounds = section(markdown);
  const end = bounds?.end ?? markdown.length;
  const before = markdown.slice(0, end);
  const prefix = bounds ? "" : [
    heading, "", "Apply these examples within existing permissions and policy limits.", "",
  ].join(newline);
  const gap = before.endsWith(newline + newline) ? "" : before.endsWith(newline) ? newline : newline + newline;
  const after = markdown.slice(end);
  return before + gap + prefix + (prefix ? newline : "") + lines.join(newline) + newline + (after ? newline + after : "");
}
