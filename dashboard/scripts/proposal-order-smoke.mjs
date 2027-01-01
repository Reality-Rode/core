// Approves a policy, a role and a workflow that were staged in reverse order, one at a time and in bulk.
import assert from "node:assert/strict";
import { cp, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { runStudioSmoke, until } from "./studio-smoke-host.mjs";

const doc = data => `---\n${Object.entries(data).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join("\n")}\n---\n\nGuidance.\n`;
const base = (id, type) => ({ id, type, title: "Sample " + id, source: "smoke", owner: "smoke", confidence: 1, effective_from: "2025-01-01", tags: ["smoke"] });
const safe = ["policy-destructive-ops", "policy-secrets"];
const role = (id, required = []) => ({ ...base(id, "role"), required_ids: [...safe, ...required], allowed_tags: [], forbidden: ["edit-prod-secrets"], output_contract: "Report" });
const knowledge = (root, org) => path.join(root, "orgs", org, "knowledge");

async function fixture(root) {
  for (const org of ["alpha", "beta"]) {
    const folder = knowledge(root, org);
    await mkdir(path.join(folder, "workflows"), { recursive: true });
    await writeFile(path.join(root, "orgs", org, "org.yaml"), `id: ${org}\nname: ${org}\nactive_roles: [${org === "alpha" ? "role-one" : ""}]\n`);
    await mkdir(path.join(root, "orgs", org, "data"));
    for (const id of safe) await cp(path.join(root, "shared", "policies", id, "1.0.0.md"), path.join(folder, id + ".md"));
    // In beta this role is not active, so its first workflow can only use a proposed one.
    await writeFile(path.join(folder, "role-one.md"), doc(role("role-one")));
    // Written as an older version staged them, without a recorded live document.
    const staged = [
      ["workflow", "flow-new", "workflows/flow-new.md", { ...base("flow-new", "workflow"), steps: ["role-new"] }],
      ["role", "role-new", "roles/role-new.md", role("role-new", ["policy-new"])],
      ["role", "role-free", "roles/role-free.md", role("role-free")],
      ["policy", "policy-new", "policy-new.md", base("policy-new", "policy")],
    ];
    for (const [index, [kind, target_id, target_relpath, data]] of staged.entries()) {
      const id = "prop-" + target_id;
      const time = `2026-01-01T00:0${index}:00Z`;
      await mkdir(path.join(folder, "proposals", id), { recursive: true });
      await writeFile(path.join(folder, "proposals", id, "artifact.md"), doc(data));
      await writeFile(path.join(folder, "proposals", id, "proposal.json"), JSON.stringify({
        id, status: "staged", kind, target_id, target_relpath, attach_roles: [], created_at: time, updated_at: time, author: "smoke",
        summary: "Add " + target_id, warnings: [], security_weakening_detected: false, revision_history: [],
      }));
    }
  }
}

async function check(root, origin, cdp, evaluate) {
  const visible = text => until(text, () => evaluate(label => document.body?.innerText.includes(label), text));
  const click = text => until("enabled " + text, () => evaluate(label => {
    const el = [...document.querySelectorAll("button, a, input[type='checkbox']")].findLast(item =>
      item.getAttribute("aria-label") === label || item.textContent.trim() === label);
    if (!el || el.disabled) return false;
    el.click();
    return true;
  }, text));
  const rows = expected => until("order " + expected.join(", "), () => evaluate(wanted => {
    const shown = [...document.querySelectorAll("tbody tr")].map(row => row.innerText)
      .filter(text => text.includes("Staged")).map(text => text.match(/Add (\S+)/)?.[1]);
    const numbers = [...document.querySelectorAll("tbody tr .num.font-semibold")].map(item => Number(item.textContent));
    return JSON.stringify(shown) === JSON.stringify(wanted) && numbers.every((value, index) => value === index + 1);
  }, expected));
  const disabled = label => evaluate(text => [...document.querySelectorAll("button")].find(item => item.textContent.trim() === text)?.disabled, label);
  const status = async (org, id) => JSON.parse(await readFile(path.join(knowledge(root, org), "proposals", "prop-" + id, "proposal.json"), "utf8")).status;
  const shot = async name => {
    if (!process.env.RR_SMOKE_SHOTS) return;
    const { data } = await cdp("Page.captureScreenshot", { format: "png" });
    await writeFile(path.join(process.env.RR_SMOKE_SHOTS, name + ".png"), Buffer.from(data, "base64"));
  };
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });

  // One at a time.
  await cdp("Page.navigate", { url: origin + "/o/alpha/studio?tab=proposals" });
  await rows(["policy-new", "role-new", "role-free", "flow-new"]);
  await visible("first, because this needs it.");
  await shot("list");
  await click("Move Add role-new up");
  await visible("must stay first, because a later proposal needs it");
  await rows(["policy-new", "role-new", "role-free", "flow-new"]);
  await click("Move Add role-free up");
  await visible("is now number 2");
  await rows(["policy-new", "role-free", "role-new", "flow-new"]);
  await click("Add role-new");
  await visible("Number 3 of 4 to approve");
  await visible("No managed runs are blocking this proposal.");
  assert.equal(await disabled("Promote to Live"), true);
  await shot("waiting");
  await click("Open Sample policy-new").catch(() => click("Open policy-new"));
  await visible("Number 1 of 4 to approve");
  await click("Promote to Live");
  await until("the policy to be live", async () => await status("alpha", "policy-new") === "promoted");
  await cdp("Page.navigate", { url: origin + "/o/alpha/studio?tab=proposals&proposal=prop-role-new" });
  await visible("Number 2 of 3 to approve");
  await click("Promote to Live");
  await until("the role to be live", async () => await status("alpha", "role-new") === "promoted");

  // With no live role, a workflow can already be written for the proposed one.
  await cdp("Page.navigate", { url: origin + "/o/beta/studio?tab=workflows" });
  await visible("Proposal Editor (workflow)");
  await until("the proposed role to be enough", () => evaluate(() => document.body.innerText.includes("No workflows yet") &&
    !document.body.innerText.includes("A workflow needs at least one active role")));

  // All together, and at phone width.
  await cdp("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await cdp("Page.navigate", { url: origin + "/o/beta/studio?tab=proposals" });
  await rows(["policy-new", "role-new", "role-free", "flow-new"]);
  await shot("phone-width");
  await cdp("Emulation.clearDeviceMetricsOverride");
  await click("Select all staged proposals");
  await click("Review and approve…");
  await visible("4 of 4 can be approved now.");
  await shot("bulk");
  await click("Leave out Add role-new");
  await visible("2 of 3 can be approved now.");
  await click("Cancel");
  await click("Review and approve…");
  await click("Approve and publish 4 proposals");
  await visible("4 approved.");
  for (const id of ["policy-new", "role-new", "role-free", "flow-new"]) assert.equal(await status("beta", id), "promoted");
  assert.equal(await status("alpha", "flow-new"), "staged");
}

await runStudioSmoke({ prefix: ".rr-proposal-order-smoke-", fixture, check });
console.log("Proposal order browser smoke passed in two disposable organizations.");
