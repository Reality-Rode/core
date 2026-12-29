import type {ReviewRate} from "./api";

export function reviewRate(rate: ReviewRate): string {
  if (!rate.n || rate.value === null) return "Unavailable";
  const percent = Math.round(rate.value * 1000) / 10;
  return percent + "% (" + rate.count + "/" + rate.n + ")";
}
