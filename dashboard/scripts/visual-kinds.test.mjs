import test from "node:test";
import assert from "node:assert/strict";
import { kindSpec, stateFor, stateSpec } from "../src/lib/visualKinds.ts";

function luminance(hex) {
  const channels = hex.replace("#", "").match(/.{2}/g).map((part) => parseInt(part, 16) / 255);
  const linear = channels.map((channel) => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}
function contrast(foreground, background) {
  const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
  return (values[0] + 0.05) / (values[1] + 0.05);
}

test("all records resolve a visible label, Lucide name, and documented family", () => {
  assert.equal(Object.keys(kindSpec).length, 25);
  for (const [key, spec] of Object.entries(kindSpec)) {
    assert.ok(spec.label, `${key} has a label`);
    assert.ok(spec.icon, `${key} has an icon`);
    assert.ok(["blue", "violet", "plum", "azure", "indigo", "graphite"].includes(spec.family));
  }
});

test("status outcomes remain independent and unknown codes are neutral", () => {
  assert.equal(stateFor("passed").key, "pass");
  assert.equal(stateFor("rejected").key, "fail");
  assert.equal(stateFor("paused").label, "Paused");
  assert.equal(stateFor("no-live-run").key, "neutral");
  assert.deepEqual(stateFor("arbitrary_machine_code"), stateSpec.unknown);
  assert.deepEqual(stateFor(null), stateSpec.neutral);
});

test("approved type ink and edge colors meet their contrast targets", () => {
  const families = {
    blue: ["#164B99", "#2967C5", "#EBF3FF"], violet: ["#6432A6", "#7C4BC1", "#F3EDFF"],
    plum: ["#822B89", "#A341A7", "#FCEEFF"], azure: ["#025576", "#0A749F", "#E4F6FF"],
    indigo: ["#383E95", "#545BC0", "#EFF0FF"], graphite: ["#374151", "#626D80", "#F0F3F7"],
  };
  for (const [name, [ink, edge, tint]] of Object.entries(families)) {
    assert.ok(contrast(ink, tint) >= 4.5, `${name} icon and text contrast`);
    assert.ok(contrast(edge, "#FFFFFF") >= 3, `${name} edge contrast`);
  }
  const intentionallyWeak = "#b8c5d8";
  assert.ok(contrast(intentionallyWeak, "#FFFFFF") < 3, "negative control detects a modified low-contrast color");
});

test("status text colors meet normal-text contrast on their tint", () => {
  const states = {
    pass: ["#19653F", "#E5F5EB"], fail: ["#9C302A", "#FDECEA"], attention: ["#80510D", "#FFF2D9"],
    active: ["#135E65", "#E4F4F5"], wait: ["#50504D", "#F3F3F0"], unknown: ["#50504D", "#F3F3F0"], neutral: ["#50504D", "#F3F3F0"],
  };
  for (const [name, [ink, tint]] of Object.entries(states)) assert.ok(contrast(ink, tint) >= 4.5, `${name} contrast`);
});

test("proposal decisions retain their distinct labels", () => {
  assert.equal(stateFor("staged").label, "Staged");
  assert.equal(stateFor("promoted").label, "Promoted");
  assert.equal(stateFor("discarded").label, "Discarded");
  assert.equal(stateFor("discarded").key, "neutral");
});
