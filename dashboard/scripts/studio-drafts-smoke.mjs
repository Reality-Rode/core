import assert from "node:assert/strict";
import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { runStudioSmoke, until } from "./studio-smoke-host.mjs";

const markdownSelector = "textarea[rows='12']";
const evalSelector = "textarea[placeholder='cases: ...']";
const summarySelector = "input[placeholder='Short description of this change']";
const budgetsSelector = "details textarea[rows='4']";
const themes = ["light", "dark"];

const doc = (data, body) => `---\n${Object.entries(data).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join("\n")}\n---\n\n${body}\n`;
const base = (id, type) => ({ id, type, source: "smoke", owner: "smoke", confidence: 1, effective_from: "2025-01-01", tags: ["smoke"] });
const policyFile = (root, org) => path.join(root, "orgs", org, "knowledge", "policy-one.md");

async function fixture(root) {
  for (const org of ["alpha", "beta"]) {
    const knowledge = path.join(root, "orgs", org, "knowledge");
    await mkdir(path.join(knowledge, "workflows"), { recursive: true });
    await writeFile(path.join(root, "orgs", org, "org.yaml"), `id: ${org}\nname: ${org}\nactive_roles: [role-one]\n`);
    await mkdir(path.join(root, "orgs", org, "data"));
    await writeFile(path.join(root, "orgs", org, "data", "teams.yaml"),
      "teams:\n- id: delivery\n  name: Delivery\n  role_ids: [role-one]\n  workflow_ids: [workflow-one]\n");
    for (const id of ["policy-destructive-ops", "policy-secrets"]) {
      await cp(path.join(root, "shared", "policies", id, "1.0.0.md"), path.join(knowledge, id + ".md"));
    }
    for (const id of ["policy-one", "policy-two"]) {
      await writeFile(path.join(knowledge, id + ".md"), doc(base(id, "policy"), `Published ${id} in ${org}.`));
    }
    await writeFile(path.join(knowledge, "role-one.md"), doc({
      ...base("role-one", "role"), required_ids: ["policy-destructive-ops", "policy-secrets"], allowed_tags: ["smoke"],
      forbidden: ["edit-prod-secrets"], output_contract: "Report findings",
    }, "Published role."));
    const step = step_id => ({
      step_id, role_id: "role-one", required_policy_ids: ["policy-destructive-ops"], exclusive_paths: [],
      output_contract: "report", required_checks: ["artifact-nonempty"], attempt_limit: 2,
    });
    await writeFile(path.join(knowledge, "workflows", "workflow-one.md"), doc({
      ...base("workflow-one", "workflow"), schema_version: 2, steps: [step("build"), step("review")],
      communication: { default: "deny", edges: [] },
      budgets: { max_corrective_retries_per_edge: 2, max_rejection_events: 4, max_transport_retries: 2 },
      completion: { hook_id: "none", require_all_steps_accepted: true },
    }, "Published workflow."));
  }
}

async function check(root, origin, cdp, evaluate) {
  // A full page load can end the evaluation that is watching for it.
  const landed = (label, ...read) => until(label, () => evaluate(...read).catch(() => false));
  const visible = text => until(text, () => evaluate(label => document.body?.innerText.includes(label), text));
  const hidden = text => until(text + " to go", () => evaluate(label => !document.body?.innerText.includes(label), text));
  const click = text => until("enabled " + text, () => evaluate(label => {
    const el = [...document.querySelectorAll("button, a")].find(item =>
      item.getAttribute("aria-label") === label || item.textContent.trim() === label);
    if (!el || el.disabled) return false;
    window.confirm = message => { window.lastConfirm = message; return true; };
    el.click();
    return true;
  }, text));
  const input = (selector, value) => until(selector, () => evaluate((query, text) => {
    const el = document.querySelector(query);
    if (!el || el.disabled) return false;
    el.focus();
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set.call(el, text);
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }));
    return true;
  }, selector, value));
  const value = selector => evaluate(query => document.querySelector(query)?.value, selector);
  const holds = (selector, text) => until(`${selector} to hold ${text}`, async () => (await value(selector))?.includes(text));
  const edit = id => until("edit " + id, () => evaluate(name => {
    const button = document.querySelector(`button[aria-label="Export pack for ${name}"]`)?.nextElementSibling;
    if (!button || button.disabled) return false;
    button.click();
    return true;
  }, id));
  const go = async (org, tab, extra = "") => {
    await cdp("Page.navigate", { url: `${origin}/o/${org}/studio?tab=${tab}${extra}` });
    await landed("Studio in " + org, (o, t) => location.pathname === `/o/${o}/studio` &&
      location.search.includes("tab=" + t) && document.querySelector("button[aria-label^='Export pack for']") !== null, org, tab);
  };
  const reload = async () => {
    await evaluate(() => { window.beforeReload = true; });
    await cdp("Page.reload");
    await landed("reload", () => !window.beforeReload && document.readyState === "complete");
  };
  const stored = () => evaluate(() => Object.keys(localStorage).filter(key => key.startsWith("rr.studio.draft.")).length);
  const press = async key => {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key, code: key, ...(key === "Enter" ? { text: "\r", windowsVirtualKeyCode: 13 } : { windowsVirtualKeyCode: 9 }) });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key, code: key });
  };
  const published = org => `Published policy-one in ${org}.`;

  // Opening another document, then coming back. Nothing is restored silently.
  await go("alpha", "policies");
  await edit("policy-one");
  await holds(markdownSelector, published("alpha"));
  assert.equal(await stored(), 0, "Opening a document stores nothing");
  await input(markdownSelector, (await value(markdownSelector)) + "Mine alpha.\n");
  await input(evalSelector, "cases: [] # mine");
  await input(summarySelector, "My summary");
  await edit("policy-two");
  await holds(markdownSelector, "Published policy-two");
  await visible("Unsaved edits");
  await edit("policy-one");
  await visible("You have unsaved edits to policy-one");
  assert.doesNotMatch(await value(markdownSelector), /Mine alpha/);
  await hidden("The published document changed");

  // By keyboard: opening moves focus to the choice, and Tab reaches Restore.
  await until("focus on the choice", () => evaluate(() => document.activeElement?.getAttribute("aria-label") === "Unsaved edits to this document"));
  await press("Tab");
  assert.equal(await evaluate(() => document.activeElement.getAttribute("aria-label")), "Restore edits to policy-one");
  await press("Enter");
  await holds(markdownSelector, "Mine alpha.");
  assert.equal(await value(evalSelector), "cases: [] # mine");
  assert.equal(await value(summarySelector), "My summary");
  assert.equal(await stored(), 1);

  // Leaving Studio inside the dashboard, reloading, and the header's team and organization menus.
  await click("Overview");
  await until("Studio to close", () => evaluate(() => !document.querySelector("section[aria-label='Proposal editor']")));
  await go("alpha", "policies");
  await visible("Unsaved edits");
  await reload();
  await click("Review edits to policy-one");
  await click("Restore edits to policy-one");
  await holds(markdownSelector, "Mine alpha.");
  await until("the team menu", () => evaluate(() => [...document.querySelectorAll('select[aria-label="Team"] option')].some(o => o.value === "group=delivery")));
  await input('select[aria-label="Team"]', "group=delivery");
  await until("the team", () => evaluate(() => location.search.includes("group=delivery")));
  await click("Review edits to policy-one");
  await click("Restore edits to policy-one");
  await holds(markdownSelector, "Mine alpha.");

  // Update Dashboard, with the update service replaced so that nothing is fetched.
  await evaluate(() => {
    const send = window.fetch;
    window.fetch = (url, init) => String(url).includes("dashboard-update")
      ? Promise.resolve(new Response(JSON.stringify(init?.method === "POST" ? { ok: true } : { available: true }),
        { headers: { "Content-Type": "application/json" } }))
      : send(url, init);
  });
  await click("Overview");
  await until("Studio to close", () => evaluate(() => !document.querySelector("section[aria-label='Proposal editor']")));
  await click("Studio");
  await click("Review edits to policy-one");
  await click("Restore edits to policy-one");
  await holds(markdownSelector, "Mine alpha.");
  await evaluate(() => { window.beforeReload = true; });
  await click("Update Dashboard");
  await landed("the updated page", () => !window.beforeReload && document.readyState === "complete");
  await click("Review edits to policy-one");
  await click("Restore edits to policy-one");
  await holds(markdownSelector, "Mine alpha.");

  await input('select[aria-label="Organization"]', "beta");
  await landed("beta", () => location.pathname === "/o/beta/studio");
  await go("beta", "policies");
  await hidden("Unsaved edits");
  await edit("policy-one");
  await holds(markdownSelector, published("beta"));
  await hidden("You have unsaved edits");

  // A published document that changed since the draft began, in both themes.
  await writeFile(policyFile(root, "alpha"), (await readFile(policyFile(root, "alpha"), "utf8")).replace(published("alpha"), "Published again."));
  await go("alpha", "policies");
  await click("Review edits to policy-one");
  await visible("The published document changed after you started these edits.");
  const versions = await evaluate(() => ["Published now", "Your unsaved edits"].map(name => document.querySelector(`pre[aria-label="${name}"]`)?.textContent));
  assert.match(versions[0], /Published again\./);
  assert.match(versions[1], /Mine alpha\.[\s\S]*Eval YAML\s+cases: \[\] # mine/);
  for (const theme of themes) {
    await evaluate(name => { document.documentElement.dataset.theme = name; }, theme);
    if (process.env.RR_SMOKE_SHOTS) {
      await evaluate(() => document.querySelector("section[aria-label='Unsaved edits to this document']").scrollIntoView({ block: "start" }));
      const { data } = await cdp("Page.captureScreenshot", { format: "png" });
      await writeFile(path.join(process.env.RR_SMOKE_SHOTS, `studio-drafts-${theme}.png`), Buffer.from(data, "base64"));
    }
  }
  await click("Discard edits to policy-one");
  await hidden("You have unsaved edits");
  assert.equal(await stored(), 0);
  await holds(markdownSelector, "Published again.");

  // Another tab removes the kept copy while this tab is still editing it.
  await input(markdownSelector, "scrap");
  await until("a stored draft", async () => await stored() === 1);
  assert.match(await evaluate(() => Object.keys(localStorage).find(key => key.startsWith("rr.studio.draft."))),
    /^rr\.studio\.draft\.v1:[0-9a-f]{12}:alpha:policy:policy-one:/);
  await evaluate(() => {
    const key = Object.keys(localStorage).find(name => name.startsWith("rr.studio.draft."));
    localStorage.removeItem(key);
    window.dispatchEvent(new StorageEvent("storage", { key, newValue: null }));
  });
  assert.equal(await stored(), 1, "The editing tab saves its draft again");

  // Discarding from the editor returns to the opened document.
  await click("Discard edits");
  await holds(markdownSelector, "Published again.");
  await until("no stored draft", async () => await stored() === 0);

  // A published document that fails to open must not trap its draft.
  await input(markdownSelector, "Trapped edit");
  await go("alpha", "policies");
  await evaluate(() => {
    const send = window.fetch;
    window.fetch = (url, init) => String(url).includes("/author/doc?") ? Promise.reject(new Error("Damaged document")) : send(url, init);
  });
  await click("Review edits to policy-one");
  await visible("The published document could not be opened");
  await click("Restore edits to policy-one");
  await holds(markdownSelector, "Trapped edit");
  await click("Discard edits");
  await until("no stored draft", async () => await stored() === 0);

  // Role, and a new document that has never been published.
  await go("alpha", "roles");
  await edit("role-one");
  await holds(markdownSelector, "Published role.");
  await input(markdownSelector, (await value(markdownSelector)) + "Mine role.\n");
  await click("+ New role");
  await holds(markdownSelector, "id: role-custom");
  await input(markdownSelector, (await value(markdownSelector)) + "Mine new role.\n");
  await reload();
  await click("Restore edits to role-custom");
  await holds(markdownSelector, "Mine new role.");
  await click("Review edits to role-one");
  await click("Restore edits to role-one");
  await holds(markdownSelector, "Mine role.");
  await click("Discard edits to role-custom");
  await until("one draft", async () => await stored() === 1);

  // Staging clears the draft.
  await click("Stage Proposal");
  await visible("This is a staged proposal");
  await until("no stored draft", async () => await stored() === 0);

  // Workflow settings that were typed but not applied, and edits inside the visual editor.
  await go("alpha", "workflows");
  await edit("workflow-one");
  await holds(budgetsSelector, "budgets:");
  await input(budgetsSelector, "budgets:\n  max_rejection_events: 9");
  await reload();
  await click("Review edits to workflow-one");
  await click("Restore edits to workflow-one");
  await holds(budgetsSelector, "max_rejection_events: 9");
  // Editing the same section in the Markdown replaces the text that was never applied.
  await input(markdownSelector, (await value(markdownSelector)).replace(/^budgets:.*$/m,
    'budgets: {"max_corrective_retries_per_edge": 2, "max_rejection_events": 7, "max_transport_retries": 2}'));
  await holds(budgetsSelector, '"max_rejection_events": 7');
  await click("Discard edits");
  await click("Edit visually");
  await click("Retry limits");
  const retries = "dialog[open] input[type='number']";
  const before = await until("retry field", () => value(retries));
  const next = String(Number(before) + 1);
  await input(retries, next);
  await until("a stored visual draft", async () => await stored() === 1);
  await go("alpha", "workflows", "&edit=workflow-one");
  await visible("You have unsaved edits to workflow-one");
  assert.equal(await evaluate(() => document.querySelector("dialog[open]")), null, "The choice comes before the visual editor");
  await click("Restore edits to workflow-one");
  await click("Retry limits");
  await until("restored retry limit", async () => await value(retries) === next);
  await click("Close editor");
  await click("Discard changes");
  await until("no stored draft", async () => await stored() === 0);

  // Closing a visual editor that failed to load keeps its edits.
  await click("Edit visually");
  await click("Retry limits");
  await until("retry field", () => value(retries));
  await input(retries, next);
  await until("a stored visual draft", async () => await stored() === 1);
  await go("alpha", "workflows");
  await click("Review edits to workflow-one");
  await visible("Includes visual editor changes");
  await evaluate(() => {
    const send = window.fetch;
    window.fetch = (url, init) => init?.method === "POST" ? Promise.reject(new Error("Server restarting")) : send(url, init);
    window.allowPosts = () => { window.fetch = send; };
  });
  await click("Restore edits to workflow-one");
  await visible("Server restarting");
  await click("Close editor");
  await visible("Choose Edit visually to finish changes");
  await evaluate(() => window.allowPosts());
  await click("Edit visually");
  await click("Retry limits");
  await until("kept retry limit", async () => await value(retries) === next);
  await click("Close editor");
  await click("Discard changes");
  await until("no stored draft", async () => await stored() === 0);

  // A new workflow that was published after its draft began can still be edited.
  await click("+ New workflow");
  await input("input[aria-describedby='studio-workflow-id-help']", "workflow-new");
  await until("managed mode", () => evaluate(() => {
    const mode = document.querySelector("input[name='workflow-mode'][value='managed']");
    mode?.click();
    return mode?.checked;
  }));
  await holds(markdownSelector, "workflow-new");
  await input(markdownSelector, (await value(markdownSelector)) + "Mine new workflow.\n");
  const workflows = path.join(root, "orgs", "alpha", "knowledge", "workflows");
  await writeFile(path.join(workflows, "workflow-new.md"),
    (await readFile(path.join(workflows, "workflow-one.md"), "utf8")).replaceAll("workflow-one", "workflow-new"));
  await go("alpha", "workflows");
  await click("Review edits to workflow-new");
  await visible("These edits did not start from the published document.");
  await click("Restore edits to workflow-new");
  await holds(markdownSelector, "Mine new workflow.");
  assert.equal(await evaluate(query => document.querySelector(query).disabled, markdownSelector), false);
  await hidden("That ID is already in use.");
  await click("Discard edits");
  await until("no stored draft", async () => await stored() === 0);

  // Blocked storage: warn, keep the edits while the page lives, and ask before it unloads.
  const unloadBlocked = () => evaluate(() => !window.dispatchEvent(new Event("beforeunload", { cancelable: true })));
  await go("beta", "policies");
  await edit("policy-one");
  await holds(markdownSelector, published("beta"));
  assert.equal(await unloadBlocked(), false);
  await evaluate(() => { Storage.prototype.setItem = () => { throw new Error("blocked"); }; });
  await input(markdownSelector, "Unstored edit");
  await visible("This browser cannot save your edits.");
  assert.equal(await unloadBlocked(), true);
  await click("Overview");
  await until("Studio to close", () => evaluate(() => !document.querySelector("section[aria-label='Proposal editor']")));
  assert.equal(await unloadBlocked(), true);
  await click("Studio");
  await click("Review edits to policy-one");
  await click("Restore edits to policy-one");
  await holds(markdownSelector, "Unstored edit");
  await click("Discard edits");
  await until("no unload warning", async () => !await unloadBlocked());

  // The read-only viewer has no authoring token and stores nothing.
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `new MutationObserver(() =>
    document.querySelector('meta[name="rr-author-token"]')?.remove()).observe(document, { childList: true, subtree: true });` });
  await cdp("Page.navigate", { url: origin + "/o/beta/studio?tab=policies" });
  await visible("Read-only preview mode");
  await input(markdownSelector, "Read-only text");
  await holds(markdownSelector, "Read-only text");
  assert.equal(await stored(), 0);
}

await runStudioSmoke({ prefix: ".rr-studio-drafts-smoke-", fixture, check });
console.log("Studio unsaved edits browser smoke passed in two disposable organizations.");
