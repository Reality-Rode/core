type Point = {eval_score: number; recorded_pass?: boolean; production_success?: boolean};
export function scoreAgreement(points: readonly Point[]) {
  if (!points.length) return "empty";
  const flags = points.map(p => p.recorded_pass ?? p.production_success);
  if (points.some((p,i) => !Number.isFinite(p.eval_score) || typeof flags[i] !== "boolean")) return "incomplete";
  if (points.every((p,i) => p.eval_score === Number(flags[i]))) return "identical";
  if (points.length < 2 || new Set(flags).size < 2 || new Set(points.map(p=>p.eval_score)).size < 2) return "constant";
  return "comparable";
}

export function independentScore(pairs: number, value?: number | null) {
  if (pairs < 2) return "At least two scores with independently checked outcomes are needed.";
  if (value == null || !Number.isFinite(value)) return "No estimate is available. Scores and outcomes both need to vary.";
  return "Correlation across " + pairs + " matched jobs is " + value.toFixed(2) + ".";
}
