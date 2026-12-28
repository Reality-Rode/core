export type ReviewedRun = {
  baseline: boolean;
  status: string;
  attempts?: readonly unknown[] | null;
  cost?: number | null;
  saved?: number | null;
  cost_saved?: number | null;
};

const terminal = new Set(["COMPLETED", "BLOCKED", "INVALIDATED", "ERROR"]);
const finite = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
function total(values: number[]) {
  const sum = values.reduce((acc, value) => acc + value, 0);
  return values.length && finite(sum) ? sum : null;
}

// The export has already matched each batch with its completed alternatives.
export function summarizeEfficiency(runs: readonly ReviewedRun[]) {
  const closed = runs.filter(r => r.baseline === false && terminal.has(r.status));
  const completed = closed.filter(r => r.status === "COMPLETED");
  const costs = closed.map(r => r.cost).filter(finite);
  const matched = completed.filter(r => finite(r.saved));
  const savings = matched.map(r => r.cost_saved).filter(finite);
  const spend = total(costs);
  return {
    closed: closed.length,
    completed: completed.length,
    firstAttempt: completed.filter(r => r.attempts?.length === 1).length,
    repeated: closed.filter(r => (r.attempts?.length ?? 0) > 1).length,
    unknownAttempts: closed.filter(r => !r.attempts?.length).length,
    pricedClosed: costs.length,
    matched: matched.length,
    pricedMatches: savings.length,
    costPerCompleted: completed.length && costs.length === closed.length && spend !== null
      ? spend / completed.length : null,
    costSaved: total(savings),
    tokensSaved: total(matched.map(r => r.saved).filter(finite)),
  };
}

export function dollars(value: number) {
  const amount = Math.abs(value);
  if (amount > 0 && amount < 0.0001) return "Under $0.0001";
  return "$" + amount.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: amount < 1 ? 4 : 2 });
}

export function comparedCost(value: number | null) {
  if (value == null) return "Cost difference unavailable";
  if (value === 0) return "Same estimated cost";
  return dollars(value) + (value > 0 ? " less" : " more");
}
