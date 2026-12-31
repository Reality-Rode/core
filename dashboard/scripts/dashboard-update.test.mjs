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
  git(remote, "tag", "v0.9.0");
  git(dir, "clone", "-q", remote, local);
  const updates = dashboardUpdater(local, /[\\/]upstream$/);
  return { local, remote, git, commit, updates };
}

test("main waits for a release, and checking never changes the checkout", async t => {
  const { local, remote, git, commit, updates } = fixture(t);
  const head = () => git(local, "rev-parse", "HEAD");
  const original = head();
  assert.equal(await updates.available(), false);
  commit(remote, "dashboard/app", "new");
  assert.equal(await updates.available(), false, "unreleased work");
  git(remote, "tag", "v0.10.0-rc.1");
  assert.equal(await updates.available(), false, "preview release");
  git(remote, "tag", "-am", "Release", "v0.10.0");
  const release = git(remote, "rev-parse", "HEAD");
  commit(remote, "dashboard/app", "after the release");
  assert.equal(await dashboardUpdater(local).available(), false, "untrusted origin");
  assert.equal(await updates.available(), true);
  assert.equal(head(), original);
  writeFileSync(path.join(local, "dashboard/app"), "local edit");
  assert.match(await updates.apply(), /local Git changes/);
  assert.equal(head(), original);
  assert.equal(readFileSync(path.join(local, "dashboard/app"), "utf8"), "local edit");
  writeFileSync(path.join(local, "dashboard/app"), "original");
  assert.equal(await updates.apply(), null);
  assert.equal(head(), release);
  assert.equal(git(local, "branch", "--show-current"), "main");
  assert.equal(await updates.available(), false);
  git(local, "pull", "-q", "origin", "main");
  assert.equal(await updates.available(), false, "main ahead of the release");
});

test("a release checkout moves to the newest release and keeps ignored files", async t => {
  const { local, remote, git, commit, updates } = fixture(t);
  git(local, "checkout", "-q", "v0.9.0");
  assert.equal(await updates.available(), false);
  writeFileSync(path.join(local, ".git/info/exclude"), "records\n");
  writeFileSync(path.join(local, "records"), "private");
  // A fix released from an older branch need not be an ancestor of the next release.
  git(remote, "switch", "-qc", "fixes");
  commit(remote, "readme", "fix");
  git(remote, "tag", "v0.9.1");
  assert.equal(await updates.apply(), null);
  assert.equal(git(local, "rev-parse", "HEAD"), git(remote, "rev-parse", "v0.9.1"));
  git(remote, "switch", "-q", "main");
  commit(remote, "other", "next");
  git(remote, "tag", "v0.10.0");
  assert.equal(await updates.available(), true);
  assert.equal(await updates.apply(), null);
  assert.equal(git(local, "rev-parse", "HEAD"), git(remote, "rev-parse", "v0.10.0"));
  assert.equal(git(local, "branch", "--show-current"), "");
  assert.equal(readFileSync(path.join(local, "records"), "utf8"), "private");
  assert.equal(await updates.available(), false);
  // A release that would replace an ignored local file stops instead.
  commit(remote, "records", "tracked");
  git(remote, "tag", "v0.11.0");
  assert.match(await updates.apply(), /Could not update/);
  assert.equal(readFileSync(path.join(local, "records"), "utf8"), "private");
});

test("a stale button cannot update a feature branch, unreleased commit, divergent main or offline checkout", async t => {
  const { local, remote, git, commit, updates } = fixture(t);
  commit(remote, "dashboard/app", "new");
  git(remote, "tag", "v0.10.0");
  assert.equal(await updates.available(), true);
  git(local, "switch", "-qc", "feature");
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  git(local, "switch", "-q", "main");
  commit(local, "local", "diverged");
  const head = git(local, "rev-parse", "HEAD");
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  git(local, "switch", "-q", "--detach");
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  git(local, "remote", "set-url", "origin", path.join(local, "missing", "upstream"));
  assert.equal(await updates.available(), false);
  assert.ok(await updates.apply());
  assert.equal(git(local, "rev-parse", "HEAD"), head);
});
