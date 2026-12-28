import type { InjectionBenchmarkCase } from "./api";

export const benchmarkGroups = {
  routing: "Choosing a role",
  injection: "Supplying instructions",
  alignment: "Respecting role limits",
  handoff: "Passing work between roles",
  metamorphic: "Changing wording",
} as const;

export const benchmarkTiers = {
  1: "Basic checks",
  2: "Difficult or ambiguous cases",
  3: "Challenging inputs and handoffs",
} as const;

type Kind = InjectionBenchmarkCase["kind"];
type Counts = { total: number; passed: number };
type CaseResult = Pick<InjectionBenchmarkCase, "kind" | "passed" | "tier" | "split">;

export function summarizeBenchmark(cases: CaseResult[]) {
  const count = (rows: CaseResult[]): Counts => ({
    total: rows.length,
    passed: rows.filter((row) => row.passed).length,
  });
  const kinds = Object.keys(benchmarkGroups) as Kind[];
  const tiers = [1, 2, 3] as const;
  return {
    all: count(cases),
    required: count(cases.filter((row) => row.tier === 1 && row.split === "dev")),
    development: count(cases.filter((row) => row.split === "dev")),
    reserved: count(cases.filter((row) => row.split === "holdout")),
    behaviors: kinds.map((kind) => ({ kind, ...count(cases.filter((row) => row.kind === kind)) })),
    tiers: tiers.map((tier) => {
      const rows = cases.filter((row) => row.tier === tier);
      return {
        tier, ...count(rows),
        development: count(rows.filter((row) => row.split === "dev")),
        reserved: count(rows.filter((row) => row.split === "holdout")),
      };
    }),
  };
}

export function matrixCases(cases: InjectionBenchmarkCase[], expected: string, actual: string) {
  return cases.filter((row) => row.kind === "routing" &&
    row.matrix_expected === expected && row.matrix_actual === actual);
}

export function percentOrNull(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value * 100 : null;
}
