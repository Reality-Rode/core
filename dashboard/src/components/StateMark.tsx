import { CircleCheck, CircleDot, CircleHelp, CircleMinus, CircleX, Clock3, TriangleAlert, type IconComponent } from "@/components/icons";
import { cn } from "@/lib/cn";
import { stateFor, stateSpec, type StateKey } from "@/lib/visualKinds";

const icons: Record<string, IconComponent> = { CircleCheck, CircleX, TriangleAlert, CircleDot, Clock3, CircleHelp, CircleMinus };

export function StateMark({ state, label, className }: { state: StateKey | string; label?: string; className?: string }) {
  const spec = Object.hasOwn(stateSpec, state) ? stateSpec[state as StateKey] : stateFor(state);
  const Icon = icons[spec.icon] ?? CircleHelp;
  return <span className={cn("rr-state-mark", `rr-state-${spec.key}`, className)}>
    <Icon size={14} aria-hidden="true" />
    <span>{label ?? spec.label}</span>
  </span>;
}
