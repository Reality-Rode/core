export function pct(n: number, digits = 1) {
  return `${(n * 100).toFixed(digits)}%`;
}

export function money(n: number) {
  if (Math.abs(n) < 0.1) return `$${n.toFixed(3)}`;
  return `$${n.toFixed(2)}`;
}

export function duration(ms: number) {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 2 : 1)}s`;
  const m = Math.floor(s / 60);
  const rem = Math.round(s % 60);
  return `${m}m ${rem.toString().padStart(2, "0")}s`;
}

export function signedPp(n: number, digits = 1) {
  const v = Math.abs(n).toFixed(digits);
  if (n > 0) return `+${v}`;
  if (n < 0) return `−${v}`;
  return v;
}
