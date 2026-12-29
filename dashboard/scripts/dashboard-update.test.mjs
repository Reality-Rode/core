import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { dashboardUpdater } from "../server/dashboardUpdate.ts";

function fixture(t) {
  const dir = mkdtempSync(path.join(tmpdir(), "rr-update-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const remote = path.join(dir, "upstream");
  const local = path.join(dir, "desktop");
  const git = (cwd, ...args) => execFileSync("git", [
    "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false", ...args,
  ], { cwd, encoding: "utf8", windowsHide: true }).trim();
  function commit(cwd, file, text) {
    writeFileSync(path.join(cwd, file), text);
    git(cwd, "add", file);
    git(cwd, "commit", "-qm", text);
  }
  git(dir, "init", "-qb", "main", remote);
  mkdirSync(path.join(remote, "dashboard"));
  commit(remote, "dashboard/app", "original");
  git(dir, "clone", "-q", remote, local);
  const updates = dashboardUpdater(local, /[\\/]upstream$/);
  return { local, remote, git, commit, updates };
}

test("only a dashboard change offers an update, and checking never changes the checkout", async t => {
  const { local, remote, git, commit, updates } = fixture(t);
  const head = () => git(local, "rev-parse", "HEAD");
  const original = head();
  assert.equal(await updates.available(), false);
  commit(remote, "readme", "unrelated");
  assert.equal(await updates.available(), false);
  commit(remote, "dashboard/app", "new");
  assert.equal(await dashboardUpdater(local).available(), false, "untrusted origin");
  assert.equal(await updates.available(), true);
  assert.equal(head(), original);
  writeFileSync(path.join(local, "dashboard/app"), "local edit");
  assert.match(await updates.apply(), /local Git changes/);
  assert.equal(head(), original);
  assert.equal(readFileSync(path.join(local, "dashboard/app"), "utf8"), "local edit");
  writeFileSync(path.join(local, "dashboard/app"), "original");
  assert.equal(await updates.apply(), null);
  assert.equal(head(), git(remote, "rev-parse", "HEAD"));
  assert.equal(await updates.available(), false);
});

test("a stale button cannot update a feature branch, divergent main or offline checkout", async t => {
  const { local, remote, git, commit, updates } = fixture(t);
  commit(remote, "dashboard/app", "new");
  assert.equal(await updates.available(), true);
  git(local, "switch", "-qc", "feature");
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  git(local, "switch", "-q", "main");
  commit(local, "local", "diverged");
  const head = git(local, "rev-parse", "HEAD");
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  git(local, "remote", "set-url", "origin", path.join(local, "missing", "upstream"));
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  assert.equal(git(local, "rev-parse", "HEAD"), head);
});
