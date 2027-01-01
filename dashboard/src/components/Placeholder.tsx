const widths = ["w-3/4", "w-full", "w-5/6", "w-2/3"];

/** Stands in for figures that are still being read. The page announces the loading once. */
export function Placeholder({ lines = 3 }: { lines?: number }) {
  return <div aria-hidden="true" data-placeholder className="my-3 animate-pulse space-y-3 motion-reduce:animate-none">
    {Array.from({ length: lines }, (_, i) => <div key={i} className={"h-3.5 rounded bg-border/50 " + widths[i % widths.length]} />)}
  </div>;
}
