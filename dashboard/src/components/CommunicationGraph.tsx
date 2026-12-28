import { useId, useState } from "react";
import { ClipboardList, ClipboardCheck, CodeXml, Gamepad2, Palette, ShieldCheck, Users, UserRound } from "@/components/icons";
import { typeClass } from "./RecordType";
import { stepName, type TeamFlow, type channelPairs } from "@/lib/teamMap";

const icons = new Map([
  ["role-producer", Users], ["role-game-designer", Gamepad2], ["role-gameplay-engineer", CodeXml],
  ["role-ui-effects-artist", Palette], ["role-qa-tester", ClipboardList], ["role-reviewer", ClipboardCheck],
  ["role-security-reviewer", ShieldCheck],
]);

type Props = {
  flow: TeamFlow;
  pairs: ReturnType<typeof channelPairs>;
  focus: string;
  onFocus: (id: string) => void;
};

// HTML controls and the SVG use the same 480 × 380 coordinate system.
// Trim each line at the two circles so arrowheads stay outside the buttons.
export function CommunicationGraph({ flow, pairs, focus, onFocus }: Props) {
  const marker = useId();
  const [hover, setHover] = useState("");
  const highlight = hover || focus;
  const positions = new Map(flow.steps.map((step, index) => {
    const angle = 2 * Math.PI * index / flow.steps.length;
    return [step.id, {x: 240 + 129 * Math.sin(angle), y: 190 - 124 * Math.cos(angle)}];
  }));
  const twoWay = pairs.filter(pair => pair.reverse).length;
  const focused = flow.steps.find(step => step.id === focus);
  return (
    <div className="border-b border-border pb-3">
      <div className="flex flex-wrap items-center justify-between gap-1 px-4 pt-3 text-xs">
        <span className="font-semibold" aria-live="polite">
          {focused ? stepName(flow, focused) : flow.steps.length + " roles"}
          {twoWay > 0 && <> · {twoWay} two-way {twoWay === 1 ? "connection" : "connections"}</>}
          {pairs.length !== twoWay && <> · {pairs.length - twoWay} one-way</>}
        </span>
        {focus && <button type="button" onClick={() => onFocus("")} className="font-medium text-accent-mid hover:underline">Show everyone</button>}
      </div>
      <div role="group" aria-label="Team communication graph"
        className="relative mx-auto aspect-[480/380] w-full max-w-[520px]">
        <svg className={typeClass("handoff") + " absolute inset-0 size-full text-[var(--rr-edge)]"} viewBox="0 0 480 380" aria-hidden>
          <defs>
            <marker id={marker} markerWidth="7" markerHeight="7" refX="7" refY="3.5"
              markerUnits="userSpaceOnUse" orient="auto-start-reverse">
              <path d="M0,0 L7,3.5 L0,7 Z" fill="currentColor" />
            </marker>
          </defs>
          {pairs.map(({from, to, reverse}) => {
            const a = positions.get(from.id)!;
            const b = positions.get(to.id)!;
            const inset = 22 / Math.hypot(b.x - a.x, b.y - a.y);
            const dx = (b.x - a.x) * inset;
            const dy = (b.y - a.y) * inset;
            const lit = highlight === from.id || highlight === to.id;
            const arrow = "url(#" + marker + ")";
            return <line key={from.id + "/" + to.id} x1={a.x + dx} y1={a.y + dy} x2={b.x - dx} y2={b.y - dy}
              markerStart={reverse ? arrow : undefined} markerEnd={arrow} stroke="currentColor"
              strokeWidth={lit ? 2 : 1.4} opacity={lit ? 1 : highlight ? 0.10 : 0.85} />;
          })}
        </svg>
        {flow.steps.map(step => {
          const {x, y} = positions.get(step.id)!;
          const Icon = icons.get(step.role) ?? UserRound;
          const label = y < 100 ? "bottom-[112%] left-1/2 -translate-x-1/2"
            : y > 280 ? "top-[112%] left-1/2 -translate-x-1/2"
            : x < 240 ? "right-[115%] top-1/2 -translate-y-1/2 text-right"
            : "left-[115%] top-1/2 -translate-y-1/2 text-left";
          return <button type="button" key={step.id} aria-pressed={focus === step.id}
            onMouseEnter={() => setHover(step.id)} onMouseLeave={() => setHover("")}
            onClick={() => {setHover(""); onFocus(focus === step.id ? "" : step.id);}}
            style={{left: x / 4.8 + "%", top: y / 3.8 + "%", width: 44 / 4.8 + "%"}}
            className={typeClass("role") + " rr-focus absolute flex aspect-square -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-[var(--rr-edge)] bg-[var(--rr-tint)] text-[var(--rr-ink)] shadow-sm hover:border-accent hover:bg-accent hover:text-white aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:text-white"}>
            <Icon className="size-1/2" aria-hidden />
            <span className={"absolute w-[180%] text-[11px] font-semibold leading-tight text-fg sm:text-xs " + label}>
              {stepName(flow, step)}
            </span>
          </button>;
        })}
      </div>
      <p className="px-3 text-center text-xs text-secondary">Select a role to isolate its connections.</p>
    </div>
  );
}
