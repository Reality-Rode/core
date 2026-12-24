import { useEffect, useState, type ReactNode } from "react";
import {
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { correlation, taskClasses, type FleetRow } from "@/lib/data";
import { pct } from "@/lib/format";

function useReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const apply = () => setReduced(mq.matches);
    apply();
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, []);
  return reduced;
}

function ClientOnly({ className, children }: { className?: string; children: ReactNode }) {
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  if (!ready) return <div className={className} />;
  return <div className={className}>{children}</div>;
}

const tipStyle = {
  background: "var(--color-surface)",
  border: "1px solid var(--color-border)",
  borderRadius: 6,
  fontSize: 12,
  boxShadow: "none",
};

export function Sparkline({ data }: { data: number[] }) {
  const reduced = useReducedMotion();
  const rows = data.map((value, index) => ({ index, value }));
  return (
    <ClientOnly className="h-10 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows}>
          <Line
            type="monotone"
            dataKey="value"
            stroke="var(--color-accent)"
            strokeOpacity={0.7}
            strokeWidth={1.5}
            dot={false}
            isAnimationActive={!reduced}
          />
        </LineChart>
      </ResponsiveContainer>
    </ClientOnly>
  );
}

export function FleetChart({ rows }: { rows: FleetRow[] }) {
  const reduced = useReducedMotion();
  return (
    <ClientOnly className="h-56 w-full md:h-64">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="var(--color-border)" vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fill: "var(--color-muted)", fontSize: 11, fontFamily: "var(--font-mono)" }}
            tickLine={false}
            axisLine={false}
            minTickGap={28}
          />
          <YAxis
            domain={[0.55, 1]}
            tickFormatter={(value: number) => `${Math.round(value * 100)}`}
            tick={{ fill: "var(--color-muted)", fontSize: 11, fontFamily: "var(--font-mono)" }}
            tickLine={false}
            axisLine={false}
            width={32}
          />
          <Tooltip
            contentStyle={tipStyle}
            formatter={(value, name) => [pct(Number(value), 1), name]}
          />
          <Legend
            verticalAlign="bottom"
            align="left"
            iconType="plainline"
            wrapperStyle={{ fontSize: 12, paddingTop: 12 }}
          />
          <Line
            type="monotone"
            dataKey="support"
            name="Support"
            stroke="var(--color-accent)"
            strokeWidth={3}
            dot={false}
            isAnimationActive={!reduced}
          />
          <Line
            type="monotone"
            dataKey="billing"
            name="Billing"
            stroke="var(--color-fg)"
            strokeWidth={3}
            dot={false}
            isAnimationActive={!reduced}
          />
          <Line
            type="monotone"
            dataKey="platform"
            name="Platform"
            stroke="var(--color-muted)"
            strokeWidth={3}
            dot={false}
            isAnimationActive={!reduced}
          />
        </LineChart>
      </ResponsiveContainer>
    </ClientOnly>
  );
}

type PointProps = {
  cx?: number;
  cy?: number;
  payload?: { harness: number; verified: number };
};

function CorrPoint({ cx, cy, payload }: PointProps) {
  if (cx == null || cy == null || !payload) return null;
  const gap = payload.harness - payload.verified;
  return <circle cx={cx} cy={cy} r={5} fill={gap > 0.12 ? "var(--color-fail)" : "var(--color-accent)"} />;
}

function CorrTip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: { payload: { name: string; harness: number; verified: number } }[];
}) {
  if (!active || !payload?.length) return null;
  const point = payload[0]?.payload;
  if (!point?.name) return null;
  return (
    <div className="border border-border bg-surface px-2 py-1.5 text-xs">
      <p className="font-medium">{point.name}</p>
      <p className="num mt-1 text-secondary">
        Harness {pct(point.harness, 0)} · Verified {pct(point.verified, 0)}
      </p>
    </div>
  );
}

export function CorrelationChart() {
  const reduced = useReducedMotion();
  const { slope, intercept, r } = correlation();
  const data = [...taskClasses]
    .sort((a, b) => a.harness - b.harness)
    .map((point) => ({
      ...point,
      trend: Math.round((slope * point.harness + intercept) * 1000) / 1000,
    }));

  return (
    <div className="relative">
      <p className="absolute top-0 right-0 text-right">
        <span className="num text-sm">r = {r.toFixed(2)}</span>
        <span className="mt-0.5 block text-kicker text-muted">Pearson · n = {taskClasses.length}</span>
      </p>
      <ClientOnly className="h-72 w-full md:h-80">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 28, right: 8, left: 0, bottom: 8 }}>
            <CartesianGrid stroke="var(--color-border)" />
            <XAxis
              dataKey="harness"
              type="number"
              domain={[0.65, 1]}
              tickFormatter={(value: number) => pct(value, 0)}
              tick={{ fill: "var(--color-muted)", fontSize: 11, fontFamily: "var(--font-mono)" }}
              tickLine={false}
              axisLine={{ stroke: "var(--color-border)" }}
              label={{ value: "Harness score", position: "insideBottom", offset: -2, fill: "var(--color-muted)", fontSize: 11 }}
            />
            <YAxis
              domain={[0.5, 1]}
              tickFormatter={(value: number) => pct(value, 0)}
              tick={{ fill: "var(--color-muted)", fontSize: 11, fontFamily: "var(--font-mono)" }}
              tickLine={false}
              axisLine={false}
              width={40}
              label={{ value: "Verified", angle: -90, position: "insideLeft", fill: "var(--color-muted)", fontSize: 11 }}
            />
            <Tooltip content={<CorrTip />} />
            <Line
              type="linear"
              dataKey="trend"
              stroke="var(--color-secondary)"
              strokeDasharray="4 4"
              strokeWidth={1.5}
              dot={false}
              legendType="none"
              isAnimationActive={!reduced}
            />
            <Scatter dataKey="verified" shape={(props: unknown) => <CorrPoint {...(props as PointProps)} />} />
          </ComposedChart>
        </ResponsiveContainer>
      </ClientOnly>
    </div>
  );
}
