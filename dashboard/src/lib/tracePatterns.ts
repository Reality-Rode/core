import type { TraceRow, TraceSource, TraceSpan } from "@/lib/api";

const RUN_TURN_RE = /^run-(.+)-(\d+)$/;

export const SOURCE_LABELS: Record<TraceSource, string> = {
  live_session: "Live session",
  injector_eval: "Injector eval",
  runtime_span: "Runtime span",
};

export function traceSource(row: TraceRow): TraceSource {
  if (
    row.source === "live_session" ||
    row.source === "injector_eval" ||
    row.source === "runtime_span"
  ) {
    return row.source;
  }
  if (row.session_id || RUN_TURN_RE.test(row.id) || row.id.startsWith("run-")) {
    return "live_session";
  }
  if (row.agent_id || row.task_id || row.passed != null) {
    return "injector_eval";
  }
  return "runtime_span";
}

export function traceSessionId(row: TraceRow): string | null {
  if (typeof row.session_id === "string" && row.session_id.trim()) {
    return row.session_id.trim();
  }
  const m = RUN_TURN_RE.exec(row.id.trim());
  return m ? m[1] : null;
}

export function traceTurn(row: TraceRow): number | null {
  if (typeof row.turn === "number" && Number.isFinite(row.turn)) {
    return row.turn;
  }
  const m = RUN_TURN_RE.exec(row.id.trim());
  return m ? Number(m[2]) : null;
}

function deriveSpanKind(span: TraceSpan): string {
  if (span.kind && span.kind.trim()) return span.kind.trim();
  if (span.name && span.name.trim()) return span.name.trim();
  if (span.event && span.event.trim()) return span.event.trim();
  return "span";
}

function normalizeTaskTemplate(text?: string | null): string {
  let s = (text ?? "").trim().toLowerCase().slice(0, 4096);
  if (!s) return "untitled";
  s = s.replace(/"[^"\n]*"|(?<!\w)'[^'\n]*'(?!\w)/g, "<str>");
  s = s.replace(/[a-z]:[\\/][^\s,;:"'()\[\]{}]+/g, "<path>");
  s = s.replace(
    /(?:(?:\.\.?|~)?[\\/][^\s,;:"'()\[\]{}]+|(?<![a-z0-9._-])[a-z0-9._-]+[\\/][a-z0-9._\\/-]+)/g,
    "<path>",
  );
  s = s.replace(/\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b/g, "<sha>");
  s = s.replace(
    /\b\d{4}-\d{2}-\d{2}(?:[t ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:z|[+-]\d{2}:?\d{2})?)?\b/g,
    "<ts>",
  );
  s = s.replace(/\b\d+\b/g, "<n>");
  s = s.replace(/\s+/g, " ").trim();
  if (s.length > 120) s = s.slice(0, 120).trimEnd();
  return s || "untitled";
}

function spanKindSignature(spans?: TraceSpan[]): string {
  if (!spans || spans.length === 0) return "none";
  const seen = new Set<string>();
  const counts = new Map<string, number>();
  for (const sp of spans) {
    const sid = (sp.span_id ?? "").trim();
    if (sid) {
      if (seen.has(sid)) continue;
      seen.add(sid);
    }
    const kind = deriveSpanKind(sp);
    counts.set(kind, (counts.get(kind) ?? 0) + 1);
  }
  if (counts.size === 0) return "none";
  return Array.from(counts.entries())
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([k, c]) => `${k}:${c}`)
    .join(",");
}

function escapePart(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/\|/g, "\\|");
}

export function patternKeyOf(row: TraceRow): string {
  if (typeof row.pattern_key === "string" && row.pattern_key.trim()) {
    return row.pattern_key.trim();
  }
  const src = traceSource(row);
  const agent = (row.agent_id ?? "").trim() || "unassigned";
  const template = normalizeTaskTemplate(row.task_id || row.name);
  const sig = spanKindSignature(row.spans);
  const status = row.passed === true ? "pass" : row.passed === false ? "fail" : "unknown";
  return [src, agent, template, sig, status].map(escapePart).join("|");
}

export type ParsedPatternKey = {
  source: string;
  agent: string;
  template: string;
  spanSig: string;
  status: string;
};

export function parsePatternKey(key: string): ParsedPatternKey {
  const parts: string[] = [];
  let cur = "";
  for (let i = 0; i < key.length; i++) {
    const ch = key[i];
    if (ch === "\\" && i + 1 < key.length) {
      cur += key[i + 1];
      i++;
    } else if (ch === "|") {
      parts.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  parts.push(cur);
  return {
    source: parts[0] || "unknown",
    agent: parts[1] || "unassigned",
    template: parts[2] || "untitled",
    spanSig: parts[3] || "none",
    status: parts[4] || "unknown",
  };
}

export function formatLocalTimestamp(ts?: string | null): string {
  if (!ts) return "—";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
