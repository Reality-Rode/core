import type { ReactNode } from "react";
import { ArrowDown, ArrowUp } from "lucide-react";
import { cn } from "@/lib/cn";
import type { DiffLine, Status } from "@/lib/data";
import { duration } from "@/lib/format";
import { useUi } from "@/lib/store";

export function useRows() {
  const density = useUi((s) => s.density);
  return density === "compact"
    ? { row: "h-9", cell: "px-3" }
    : { row: "h-12", cell: "px-4" };
}

export function StatusPill({ status }: { status: Status }) {
  const map = {
    healthy: { dot: "bg-pass", text: "text-pass", label: "Healthy" },
    degraded: { dot: "bg-warn", text: "text-warn", label: "Degraded" },
    failing: { dot: "bg-fail", text: "text-fail", label: "Failing CI" },
  }[status];
  return (
    <span className={cn("inline-flex items-center gap-2 text-sm", map.text)}>
      <span className={cn("size-2 rounded-full", map.dot)} aria-hidden />
      {map.label}
    </span>
  );
}

export function Delta({
  delta,
  goodWhenUp,
  text,
}: {
  delta: number;
  goodWhenUp: boolean;
  text: string;
}) {
  const good = delta === 0 ? undefined : (delta > 0) === goodWhenUp;
  const Icon = delta > 0 ? ArrowUp : ArrowDown;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 text-sm",
        good === undefined && "text-muted",
        good === true && "text-pass",
        good === false && "text-fail",
      )}
    >
      {delta !== 0 && <Icon className="size-3" aria-hidden />}
      <span className="num">{text}</span>
    </span>
  );
}

export function Panel({
  title,
  source,
  action,
  children,
  className,
  flush,
}: {
  title: string;
  source?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
}) {
  return (
    <section className={cn("rounded-control border border-border bg-surface", className)}>
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 border-b border-border px-4 py-3">
        <h2 className="text-sm font-medium">{title}</h2>
        <div className="flex items-center gap-3">
          {source ? <p className="text-kicker text-muted">{source}</p> : null}
          {action}
        </div>
      </header>
      <div className={flush ? undefined : "p-4"}>{children}</div>
    </section>
  );
}

export function PageHeader({
  title,
  lede,
  actions,
}: {
  title: string;
  lede?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-medium tracking-tight">{title}</h1>
        {lede ? <p className="mt-1 max-w-2xl text-sm text-secondary">{lede}</p> : null}
      </div>
      {actions}
    </header>
  );
}

export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
}: {
  value: T;
  onChange: (value: T) => void;
  options: { value: T; label: string }[];
  label: string;
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex h-9 overflow-hidden rounded-control border border-border">
      {options.map((opt) => {
        const on = value === opt.value;
        return (
          <button
            key={opt.value}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(opt.value)}
            className={cn(
              "px-3 text-sm font-medium",
              on ? "bg-accent-tint text-accent" : "bg-surface text-secondary hover:bg-page",
            )}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

export const fieldClass =
  "h-9 w-full rounded-control border border-border bg-surface px-2 text-sm text-fg";

export function Avatar({ name, className }: { name: string; className?: string }) {
  const initials = name
    .split(" ")
    .map((part) => part[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  return (
    <span
      className={cn(
        "inline-flex size-6 shrink-0 items-center justify-center bg-accent-tint text-kicker font-medium text-accent",
        className,
      )}
      aria-hidden
    >
      {initials}
    </span>
  );
}

export function Prose({ text }: { text: string }) {
  return (
    <div className="space-y-3 text-sm leading-relaxed text-fg">
      {text
        .trim()
        .split(/\n\n+/)
        .map((para) => (
          <p key={para}>{para}</p>
        ))}
    </div>
  );
}

export function DiffView({ lines }: { lines: DiffLine[] }) {
  return (
    <pre className="num overflow-x-auto border border-border text-xs leading-5">
      {lines.map((line, index) => (
        <div
          key={`${line.kind}-${index}`}
          className={cn(
            "px-2",
            line.kind === "add" && "bg-pass-tint text-pass",
            line.kind === "del" && "bg-fail-tint text-fail",
          )}
        >
          <span className="mr-2 inline-block w-3 text-muted">
            {line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}
          </span>
          {line.text}
        </div>
      ))}
    </pre>
  );
}

export function LatencyBar({ parts }: { parts: { label: string; ms: number }[] }) {
  const total = parts.reduce((sum, part) => sum + part.ms, 0) || 1;
  return (
    <div>
      <div className="flex h-2 overflow-hidden bg-page" aria-hidden>
        {parts.map((part, index) => (
          <div
            key={part.label}
            className={index % 2 === 0 ? "bg-accent" : "bg-fg"}
            style={{ width: `${(part.ms / total) * 100}%` }}
          />
        ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
        {parts.map((part) => (
          <li key={part.label} className="num text-kicker text-secondary">
            {part.label} {duration(part.ms)}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function EmptyLine({ children }: { children: ReactNode }) {
  return <p className="px-4 py-6 text-sm text-secondary">{children}</p>;
}
