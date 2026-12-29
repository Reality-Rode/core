import type { ManagedAttempt } from "@/lib/execution";

export function ProjectSources({ sources }: { sources: ManagedAttempt["project_sources"] }) {
  if (!sources?.length) return null;
  return <details className="mt-1 text-xs text-secondary">
    <summary className="cursor-pointer font-medium text-accent-mid">Project sources ({sources.length})</summary>
    <ul className="mt-1 space-y-1">
      {sources.map((source, index) => <li key={`${source.path}-${source.revision}-${index}`} className="break-all">
        <span className="font-medium text-fg">{source.path}</span>{source.lines && ` · Lines ${source.lines}`}
        <div className="font-mono">Revision {source.revision}</div>
        <div className="font-mono">SHA-256 {source.sha256}</div>
      </li>)}
    </ul>
  </details>;
}
