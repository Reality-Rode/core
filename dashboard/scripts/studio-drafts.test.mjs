import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { draftScope } from "../server/authoringPlugin.ts";
import {
  DRAFT_DAYS, draftDocument, hasUnstoredDrafts, listStudioDrafts, moveStudioDraft, removeStudioDraft, sameFields, samePublished, saveStudioDraft,
} from "../src/lib/studioDrafts.ts";

const fields = (extra = {}) => ({
  targetId: "policy-a", newWorkflow: false, workflowIdLocked: false, attachRoles: "", summary: "Edit policy policy-a",
  markdown: "mine", evalYaml: "", sections: {}, ...extra,
});
const draft = (extra = {}) => ({
  id: "one", organization: "alpha", kind: "policy", documentId: "policy-a", team: null,
  published: { markdown: "live", evalYaml: "" }, fields: fields(), savedAt: Date.now(), ...extra,
});

function browser(t) {
  const values = new Map();
  const unload = new Set();
  const state = { values, unload, blocked: false };
  const guard = () => { if (state.blocked) throw new Error("blocked"); };
  globalThis.window = {
    localStorage: {
      get length() { guard(); return values.size; },
      key: index => [...values.keys()][index] ?? null,
      getItem: key => { guard(); return values.get(key) ?? null; },
      setItem: (key, value) => { guard(); values.set(key, value); },
      removeItem: key => { guard(); values.delete(key); },
    },
    addEventListener: (name, listener) => name === "beforeunload" && unload.add(listener),
    removeEventListener: (name, listener) => unload.delete(listener),
  };
  t.after(() => { delete globalThis.window; });
  return state;
}

test("drafts stay separate by organization, document type, document and visit", t => {
  browser(t);
  const all = [draft(), draft({ id: "two" }), draft({ kind: "role" }), draft({ documentId: "policy-b" }),
    draft({ organization: "beta" }), draft({ organization: "alpha:policy" })];
  for (const item of all) assert.equal(saveStudioDraft(item), true);
  assert.equal(listStudioDrafts("alpha").length, 4);
  assert.deepEqual(listStudioDrafts("beta"), [all[4]]);
  removeStudioDraft(all[0]);
  assert.equal(listStudioDrafts("alpha").length, 3);
  assert.equal(listStudioDrafts("beta").length, 1);
});

test("checkouts share drafts only for the organizations they share", t => {
  browser(t);
  const show = scope => { globalThis.document = { querySelector: () => ({ getAttribute: () => scope }) }; };
  t.after(() => { delete globalThis.document; });
  const roots = ["a", "b"].map(name => mkdtempSync(path.join(tmpdir(), `rr-drafts-${name}-`)));
  t.after(() => roots.forEach(root => rmSync(root, { recursive: true, force: true })));
  const count = root => { show(draftScope(root)); return ["default", "alpha"].map(org => listStudioDrafts(org).length); };
  show(draftScope(roots[0]));
  for (const organization of ["default", "alpha"]) saveStudioDraft(draft({ organization }));
  assert.deepEqual(count(roots[0]), [1, 1]);
  assert.deepEqual(count(roots[1]), [0, 0]);
  for (const root of roots) {
    writeFileSync(path.join(root, ".records-location.json"), JSON.stringify({ home: path.resolve(tmpdir(), "rr-shared-records") }));
  }
  show(draftScope(roots[0]));
  saveStudioDraft(draft());
  assert.deepEqual(count(roots[1]), [0, 1]);
});

test("old drafts expire, and damaged entries are ignored", t => {
  const { values } = browser(t);
  const day = 24 * 60 * 60 * 1000;
  saveStudioDraft(draft({ savedAt: Date.now() - (DRAFT_DAYS + 1) * day }));
  assert.deepEqual(listStudioDrafts("alpha"), []);
  assert.equal(values.size, 0);
  saveStudioDraft(draft({ savedAt: Date.now() - (DRAFT_DAYS - 1) * day }));
  const [key, value] = [...values][0];
  for (const [i, bad] of ["{", "null", "{}", JSON.stringify({ ...JSON.parse(value), fields: null }),
    JSON.stringify({ ...JSON.parse(value), organization: "beta" })].entries()) values.set(key + i, bad);
  assert.equal(listStudioDrafts("alpha").length, 1);
});

test("a blocked browser keeps the draft in the page and warns before unloading", t => {
  const state = browser(t);
  state.blocked = true;
  assert.equal(saveStudioDraft(draft()), false);
  assert.equal(hasUnstoredDrafts(), true);
  assert.equal(state.unload.size, 1);
  assert.equal(listStudioDrafts("alpha").length, 1);
  assert.deepEqual(listStudioDrafts("beta"), []);
  state.blocked = false;
  assert.equal(saveStudioDraft(draft()), true);
  assert.equal(hasUnstoredDrafts(), false);
  assert.equal(state.unload.size, 0);
  // A failed later save must win over the older stored copy.
  state.blocked = true;
  saveStudioDraft(draft({ fields: fields({ markdown: "newer" }) }));
  state.blocked = false;
  assert.equal(listStudioDrafts("alpha")[0].fields.markdown, "newer");
  removeStudioDraft(draft());
  assert.deepEqual(listStudioDrafts("alpha"), []);
  assert.equal(state.unload.size, 0);
});

test("restoring never trades a stored copy for one the browser refused", t => {
  const state = browser(t);
  const ids = () => listStudioDrafts("alpha").map(item => item.id).sort();
  saveStudioDraft(draft());
  moveStudioDraft(draft(), draft({ id: "two" }));
  assert.deepEqual(ids(), ["two"]);
  const { setItem } = window.localStorage;
  window.localStorage.setItem = () => { throw new Error("full"); };
  moveStudioDraft(draft({ id: "two" }), draft({ id: "three" }));
  assert.deepEqual(ids(), ["three", "two"]);
  moveStudioDraft(draft({ id: "three" }), draft({ id: "four" }));
  assert.deepEqual(ids(), ["four", "two"]);
  window.localStorage.setItem = setItem;
  for (const id of ids()) removeStudioDraft(draft({ id }));
  assert.equal(state.unload.size, 0);
});

test("every editable field counts as an edit, but line endings do not", () => {
  const base = fields({ markdown: "a\r\nb" });
  assert.equal(sameFields(base, fields({ markdown: "a\nb" })), true);
  for (const change of [{ targetId: "x" }, { summary: "x" }, { evalYaml: "x" }, { attachRoles: "x" }, { markdown: "x" },
    { workflowMode: "session" }, { sections: { budgets: { source: "a", text: "x" } } }, { visual: { mode: "session", draft: { steps: [] } } }]) {
    assert.equal(sameFields(base, { ...base, ...change }), false, JSON.stringify(change));
  }
  assert.equal(samePublished({ markdown: "a\r\n", evalYaml: "" }, { markdown: "a\n", evalYaml: "" }), true);
  assert.equal(samePublished({ markdown: "a", evalYaml: "" }, { markdown: "a", evalYaml: "x" }), false);
  assert.equal(samePublished(null, { markdown: "a", evalYaml: "" }), false);
});

test("a new draft attaches to a document published later under its ID", () => {
  const fresh = draft({ documentId: null });
  assert.equal(draftDocument(fresh, () => false), null);
  assert.equal(draftDocument(fresh, (kind, id) => kind === "policy" && id === "policy-a"), "policy-a");
  assert.equal(draftDocument(draft({ fields: fields({ targetId: "policy-b" }) }), () => true), "policy-a");
});
