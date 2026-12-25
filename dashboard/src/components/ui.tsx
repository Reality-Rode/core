import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Circle,
  CircleDot,
  Cpu,
  Library,
  MinusCircle,
  Wrench,
  X,
  XCircle,
  type IconComponent,
} from "@/components/icons";
import type { TraceSpan } from "@/lib/api";
import { cn } from "@/lib/cn";

export function StatusBadge({
  status,
  label,
  className,
}: {
  status?: string | null;
  label?: string;
  className?: string;
}) {
  const norm = (status ?? "").trim().toLowerCase();
  let Icon: IconComponent = AlertTriangle;
  let tone = "border-warn/30 bg-warn-tint text-warn";
  let text = label ?? (status && status.trim() ? status : "unknown");

  if (
    norm === "passed" ||
    norm === "pass" ||
    norm === "done" ||
    norm === "promoted" ||
    norm === "accepted"
  ) {
    Icon = CheckCircle2;
    tone = "border-pass/30 bg-pass-tint text-pass";
  } else if (
    norm === "failed" ||
    norm === "fail" ||
    norm === "rejected" ||
    norm === "reverted"
  ) {
    Icon = XCircle;
    tone = "border-fail/30 bg-fail-tint text-fail";
  } else if (
    norm === "current" ||
    norm === "in progress" ||
    norm === "in-progress" ||
    norm === "active"
  ) {
    Icon = CircleDot;
    tone = "border-accent/35 bg-accent-tint text-accent-mid";
  } else if (
    !norm ||
    norm === "pending" ||
    norm === "no-live-run" ||
    norm === "unknown"
  ) {
    Icon = MinusCircle;
    tone = "border-border bg-page text-secondary";
    if (!label && !norm) text = "no-live-run";
  }

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        tone,
        className,
      )}
    >
      <Icon size={13} className="shrink-0" />
      <span>{text}</span>
    </span>
  );
}

export function spanKindOf(span: TraceSpan): string {
  const candidate = span.kind || span.name || span.event || "span";
  return String(candidate).trim() || "span";
}

export type SpanKindMeta = {
  colorVar: string;
  Icon: IconComponent;
  category: string;
};

export function spanKindMeta(kind: string): SpanKindMeta {
  const k = kind.trim().toLowerCase();
  if (k === "role_pack" || k === "knowledge" || k === "knowledge_consult") {
    return { colorVar: "var(--color-span-knowledge)", Icon: Library, category: "knowledge" };
  }
  if (k === "scope_check" || k === "handoff") {
    return { colorVar: "var(--color-span-handoff)", Icon: ArrowRightLeft, category: "handoff" };
  }
  if (k === "agent" || k === "agent_run") {
    return { colorVar: "var(--color-span-agent)", Icon: Bot, category: "agent" };
  }
  if (k === "model") {
    return { colorVar: "var(--color-span-model)", Icon: Cpu, category: "model" };
  }
  if (k === "tool") {
    return { colorVar: "var(--color-span-tool)", Icon: Wrench, category: "tool" };
  }
  return { colorVar: "var(--color-secondary)", Icon: Circle, category: "other" };
}

export function SpanKindBadge({ kind, className }: { kind: string; className?: string }) {
  const { colorVar, Icon } = spanKindMeta(kind);
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded border border-border bg-surface px-2 py-0.5 font-mono text-xs whitespace-nowrap",
        className,
      )}
      style={{ color: colorVar, borderColor: colorVar }}
    >
      <Icon size={13} className="shrink-0" />
      <span>{kind}</span>
    </span>
  );
}

export type LegendItem = {
  key?: string;
  label: string;
  colorVar?: string;
  swatchClassName?: string;
  icon?: IconComponent;
  count?: number;
};

export function LegendBar({
  items,
  className,
}: {
  items: LegendItem[];
  className?: string;
}) {
  if (items.length === 0) return null;
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-secondary",
        className,
      )}
    >
      {items.map((item, idx) => {
        const Icon = item.icon;
        return (
          <span
            key={item.key ?? item.label + "-" + idx}
            className="inline-flex items-center gap-1.5"
          >
            {Icon ? (
              <Icon
                size={13}
                className="shrink-0"
                style={item.colorVar ? { color: item.colorVar } : undefined}
              />
            ) : (
              <span
                className={cn("inline-block size-2.5 shrink-0 rounded-full", item.swatchClassName)}
                style={item.colorVar ? { backgroundColor: item.colorVar } : undefined}
                aria-hidden="true"
              />
            )}
            <span>{item.label}</span>
            {item.count != null ? (
              <span className="num text-muted">({item.count})</span>
            ) : null}
          </span>
        );
      })}
    </div>
  );
}

export function PaginationBar({
  total,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  pageSizes = [25, 50, 100],
  className,
}: {
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (nextPage: number) => void;
  onPageSizeChange?: (nextSize: number) => void;
  pageSizes?: number[];
  className?: string;
}) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = total === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const end = Math.min(total, safePage * pageSize);

  return (
    <div
      className={cn(
        "mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3 text-xs text-secondary",
        className,
      )}
    >
      <div className="num">
        Showing {start}–{end} of {total}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {onPageSizeChange ? (
          <label className="inline-flex items-center gap-1.5">
            <span className="text-muted">Per page</span>
            <select
              aria-label="Rows per page"
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="rounded-control border border-border bg-surface px-2 py-1 text-xs text-fg"
            >
              {pageSizes.map((sz) => (
                <option key={sz} value={sz}>
                  {sz}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <button
          type="button"
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
          className="inline-flex items-center gap-1 rounded-control border border-border bg-surface px-2 py-1 text-xs text-fg hover:bg-page disabled:cursor-not-allowed disabled:opacity-45"
        >
          <ChevronLeft size={14} />
          Prev
        </button>
        <span className="num px-1 text-muted">
          {safePage} / {totalPages}
        </span>
        <button
          type="button"
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(safePage + 1)}
          className="inline-flex items-center gap-1 rounded-control border border-border bg-surface px-2 py-1 text-xs text-fg hover:bg-page disabled:cursor-not-allowed disabled:opacity-45"
        >
          Next
          <ChevronRight size={14} />
        </button>
      </div>
    </div>
  );
}

export type SubTabItem = {
  id: string;
  label: string;
  count?: number;
};

export function SubTabs({
  tabs,
  active,
  onChange,
  ariaLabel = "Section tabs",
  className,
}: {
  tabs: SubTabItem[];
  active: string;
  onChange: (id: string) => void;
  ariaLabel?: string;
  className?: string;
}) {
  const handleKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    if (tabs.length === 0) return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      onChange(tabs[(index + 1) % tabs.length].id);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      onChange(tabs[(index - 1 + tabs.length) % tabs.length].id);
    } else if (e.key === "Home") {
      e.preventDefault();
      onChange(tabs[0].id);
    } else if (e.key === "End") {
      e.preventDefault();
      onChange(tabs[tabs.length - 1].id);
    }
  };

  return (
    <div
      role="tablist"
      aria-label={ariaLabel}
      className={cn(
        "flex flex-wrap items-center gap-1 border-b border-border",
        className,
      )}
    >
      {tabs.map((tab, index) => {
        const selected = tab.id === active;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(tab.id)}
            onKeyDown={(e) => handleKeyDown(e, index)}
            className={cn(
              "-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium transition",
              selected
                ? "border-accent text-accent-mid"
                : "border-transparent text-secondary hover:border-border-strong hover:text-fg",
            )}
          >
            <span>{tab.label}</span>
            {tab.count != null ? (
              <span
                className={cn(
                  "num rounded-full px-1.5 py-0.5 text-[11px]",
                  selected ? "bg-accent-tint text-accent-mid" : "bg-page text-muted",
                )}
              >
                {tab.count}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

export function CollapsibleSection({
  title,
  icon: Icon,
  summary,
  defaultOpen = true,
  actions,
  children,
  className,
}: {
  title: string;
  icon?: IconComponent;
  summary?: ReactNode;
  defaultOpen?: boolean;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section
      className={cn(
        "rounded-control border border-border bg-surface",
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="flex min-w-0 flex-1 items-center gap-2 text-left text-sm font-semibold text-fg hover:text-accent-mid"
        >
          {open ? (
            <ChevronDown size={16} className="shrink-0 text-muted" />
          ) : (
            <ChevronRight size={16} className="shrink-0 text-muted" />
          )}
          {Icon ? <Icon size={16} className="shrink-0 text-accent-mid" /> : null}
          <span className="truncate">{title}</span>
          {summary ? <span className="ml-2 flex flex-wrap items-center gap-1.5">{summary}</span> : null}
        </button>
        {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
      </div>
      {open ? <div className="border-t border-border p-4">{children}</div> : null}
    </section>
  );
}

export function ChipList({
  items,
  limit = 3,
  emptyLabel = "—",
  chipClassName,
}: {
  items: string[];
  limit?: number;
  emptyLabel?: string;
  chipClassName?: string;
}) {
  const [expanded, setExpanded] = useState(false);

  if (!items || items.length === 0) {
    return <span className="text-xs text-muted">{emptyLabel}</span>;
  }

  const hasOverflow = items.length > limit;
  const visible = expanded || !hasOverflow ? items : items.slice(0, limit);
  const hiddenCount = items.length - limit;

  return (
    <div className="flex flex-wrap items-center gap-1">
      {visible.map((item, idx) => (
        <span
          key={item + "-" + idx}
          className={cn(
            "inline-block rounded border border-border bg-page px-1.5 py-0.5 font-mono text-[11px] text-secondary",
            chipClassName,
          )}
        >
          {item}
        </span>
      ))}
      {hasOverflow ? (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            setExpanded((v) => !v);
          }}
          className="rounded border border-border bg-surface px-1.5 py-0.5 text-[11px] font-medium text-accent-mid hover:bg-accent-tint"
        >
          {expanded ? "Show less" : "+" + hiddenCount}
        </button>
      ) : null}
    </div>
  );
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  headerActions,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  headerActions?: ReactNode;
  children: ReactNode;
}) {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeBtnRef.current?.focus();

    const onKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      previousFocusRef.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div
        className="scrim fixed inset-0"
        aria-hidden="true"
        onClick={onClose}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="relative z-10 flex h-full w-full max-w-2xl flex-col border-l border-border bg-surface shadow-float"
      >
        <div className="flex items-start justify-between gap-3 border-b border-border bg-surface px-5 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-base font-semibold text-fg">{title}</h2>
            {subtitle ? <p className="mt-0.5 truncate text-xs text-muted">{subtitle}</p> : null}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {headerActions}
            <button
              ref={closeBtnRef}
              type="button"
              onClick={onClose}
              aria-label="Close drawer"
              className="inline-flex items-center justify-center rounded-control border border-border bg-page p-1.5 text-secondary hover:bg-surface hover:text-fg"
            >
              <X size={16} />
            </button>
          </div>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
      </div>
    </div>
  );
}

export function traceSessionGroup(traceId: string): string {
  const runMatch = /^run-(.+)-\d+$/.exec(traceId);
  if (runMatch) return runMatch[1];
  if (traceId.startsWith("injector-")) return "injector-evals";
  if (traceId.startsWith("trace_")) return "runtime-traces";
  return "other";
}
