import { useMemo, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Copy, ExternalLink } from "@/components/icons";
import { Drawer, StatusBadge } from "@/components/ui";
import { RecordType } from "@/components/RecordType";
import type { CheckView } from "@/lib/api";
import { useTechnicalDetails } from "@/lib/detailPreference";
import { timeLabel } from "@/lib/displayNames";

const fallback = "No details were reported.";
const clean = (value?: string | null) => value?.trim() || fallback;

export function ResultDetails({ item, onClose }: { item: CheckView | null; onClose: () => void }) {
  const location = useLocation();
  const orgId = decodeURIComponent(window.location.pathname.split("/")[2] || "default");
  const [technicalOpen] = useTechnicalDetails(orgId);
  const [copied, setCopied] = useState(false);
  const traceHref = useMemo(() => {
    if (!item?.traceRef) return null;
    const params = new URLSearchParams({ view: "all", trace: item.traceRef });
    return `/traces?${params.toString()}`;
  }, [item?.traceRef]);
  if (!item) return null;
  const title = clean(item.title);
  const type = item.source === "live_run" ? "run" : "check";
  const copyRef = async () => {
    if (!item.ref) return;
    try { await navigator.clipboard.writeText(item.ref); setCopied(true); window.setTimeout(() => setCopied(false), 1800); }
    catch { setCopied(false); }
  };
  const fields = [
    [item.source === "live_run" ? "What was recorded" : "What was tested", item.purpose],
    ["What we expected", item.expectedText], ["What happened", item.observedText], ["Why", item.reason],
    ["Possible impact", item.impact], ["Next step", item.nextAction],
  ] as const;
  return <Drawer open={Boolean(item)} onClose={onClose} title={title} subtitle={item.occurredAt ? timeLabel(item.occurredAt) : "Time unavailable"} headerActions={
    item.ref ? <button type="button" onClick={copyRef} className="rr-focus inline-flex min-h-11 items-center gap-1.5 rounded-control border border-border bg-surface px-3 text-xs font-medium text-secondary hover:text-fg" aria-label="Copy public reference">
      <Copy size={14} aria-hidden="true" />{copied ? "Copied" : "Copy reference"}
    </button> : null
  }>
    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border pb-4">
      <RecordType kind={type} />
      <StatusBadge status={item.passed ? "passed" : "failed"} />
    </div>
    <div className="divide-y divide-border">
      {fields.map(([label, value]) => <section key={label} className="py-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">{label}</h3>
        <p className="mt-1.5 whitespace-pre-wrap break-words text-sm leading-6 text-fg">{clean(value)}</p>
      </section>)}
    </div>
    {traceHref && <div className="border-t border-border py-4"><Link to={traceHref} state={{ from: location.pathname + location.search }} className="rr-focus inline-flex min-h-10 items-center gap-2 rounded-control text-sm font-medium text-fg underline decoration-border underline-offset-4 hover:decoration-current">
      <ExternalLink size={15} aria-hidden="true" /> Open matching activity
    </Link></div>}
    <details open={technicalOpen} className="mt-2 rounded-xl border border-border bg-page/70 p-4">
      <summary className="rr-focus cursor-pointer text-sm font-semibold text-fg">Technical details</summary>
      <dl className="mt-3 grid min-w-0 gap-2 text-xs sm:grid-cols-[minmax(7rem,auto)_1fr]">
        {item.ref && <><dt className="text-muted">{item.collection === "benchmark" ? "Case ID" : "Reference"}</dt><dd className="num break-all text-fg">{item.ref}</dd></>}
        {item.traceRef && <><dt className="text-muted">Activity reference</dt><dd className="num break-all text-fg">{item.traceRef}</dd></>}
        {item.technical.filter(entry => !(entry.value === item.ref && ["Record reference","Case ID"].includes(entry.label))).map((entry, index) => <div key={`${entry.label}-${index}`} className="contents">
          <dt className="break-words text-muted">{entry.label}</dt><dd className="num min-w-0 break-words text-fg">{entry.value || fallback}</dd>
        </div>)}
      </dl>
    </details>
  </Drawer>;
}
