import assert from "node:assert/strict";
import {test} from "node:test";
import {reviewRate} from "../src/lib/reviewMetrics.ts";

test("distinguishes zero returns from no decisions and keeps denominators visible", () => {
  assert.equal(reviewRate({count: 0, n: 0, value: null}), "Unavailable");
  assert.equal(reviewRate({count: 0, n: 10, value: 0}), "0% (0/10)");
  assert.equal(reviewRate({count: 2, n: 10, value: .2}), "20% (2/10)");
  assert.equal(reviewRate({count: 2, n: 12, value: 2/12}), "16.7% (2/12)");
});
