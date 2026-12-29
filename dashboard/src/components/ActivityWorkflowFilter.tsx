import { definitionName } from "@/lib/displayNames";

export function ActivityWorkflowFilter({ workflows, value, onChange }: {
  workflows: string[];
  value: string;
  onChange: (value: string) => void;
}) {
  return <label className="inline-flex max-w-full flex-wrap items-center gap-2 text-xs font-medium text-secondary">
    Workflow
    <select value={value} onChange={event => onChange(event.target.value)}
      className="rr-focus min-w-0 max-w-full rounded-control border border-border bg-page px-3 py-2 text-sm text-fg">
      <option value="">All workflows</option>
      {value && !workflows.includes(value) && <option disabled value={value}>Workflow unavailable</option>}
      {workflows.map(id => <option value={id} key={id}>{definitionName("workflow", id)}</option>)}
    </select>
  </label>;
}
