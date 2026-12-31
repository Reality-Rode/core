import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const upstream = /^(?:https:\/\/github\.com\/|git@github\.com:)Reality-Rode\/core(?:\.git)?$/i;

export function dashboardUpdater(root: string, trustedOrigin = upstream) {
  async function git(...args: string[]) {
    const { stdout } = await run("git", args, {
      cwd: root, windowsHide: true, timeout: args[0] === "fetch" || args[0] === "ls-remote" ? 15_000 : 0,
      env: { ...process.env, GIT_TERMINAL_PROMPT: "0", GCM_INTERACTIVE: "never", GIT_SSH_COMMAND: "ssh -o BatchMode=yes" },
    });
    return stdout.trim();
  }

  // Published releases are tagged vX.Y.Z. Previews such as v1.0.0-rc.1 are ignored.
  async function releases() {
    const found = new Map<string, { tag: string; commit: string; version: number[] }>();
    for (const line of (await git("ls-remote", "--tags", "origin", "v*")).split(/\r?\n/)) {
      const match = /^([0-9a-f]+)\trefs\/tags\/(v(\d+)\.(\d+)\.(\d+))(?:\^\{\})?$/.exec(line);
      // An annotated tag is followed by a ^{} line naming its commit, which replaces the tag object.
      if (match) found.set(match[2], { tag: match[2], commit: match[1], version: match.slice(3).map(Number) });
    }
    return [...found.values()].sort((a, b) =>
      b.version[0] - a.version[0] || b.version[1] - a.version[1] || b.version[2] - a.version[2]);
  }

  async function latest() {
    // Never follow Git's parent-directory discovery or a redirected worktree.
    if (!existsSync(path.join(root, ".git")) || process.env.GIT_DIR || process.env.GIT_WORK_TREE) return null;
    // A release install has no branch checked out.
    const branch = await git("branch", "--show-current");
    if ((branch && branch !== "main") || !trustedOrigin.test(await git("remote", "get-url", "origin"))) return null;
    const published = await releases();
    const head = await git("rev-parse", "HEAD");
    const release = published[0];
    if (!release || release.commit === head) return null;
    // Leave other detached checkouts alone, such as a bisect or a reviewed commit.
    if (!branch && !published.some(item => item.commit === head)) return null;
    // Leave FETCH_HEAD alone so a page load doesn't interfere with a manual pull.
    // Git refuses to replace a local tag that names something else.
    await git("fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
      "origin", `refs/tags/${release.tag}:refs/tags/${release.tag}`);
    const target = await git("rev-parse", "--verify", `refs/tags/${release.tag}^{commit}`);
    // A main that is ahead of the release waits for the next one.
    if (branch) await git("merge-base", "--is-ancestor", head, target);
    return { branch, target };
  }

  let checking: ReturnType<typeof latest> | undefined;
  let updating = false;
  return {
    async available() {
      checking ??= latest().catch(() => null).finally(() => { checking = undefined; });
      return Boolean(await checking);
    },
    async apply() {
      if (updating) return "A dashboard update is already running.";
      updating = true;
      try {
        const update = await latest();
        const status = await git("status", "--porcelain=v1", "--untracked-files=normal");
        if (!update || await git("branch", "--show-current") !== update.branch) {
          return "The update is no longer available. Reload to check again.";
        }
        if (status) {
          return "The update stopped to protect local Git changes. Commit or stash them, then try again.";
        }
        if (update.branch) await git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", update.target);
        else await git("checkout", "--quiet", "--detach", "--no-overwrite-ignore", update.target);
        return null;
      } catch {
        return "Could not update the dashboard. Check your connection and Git checkout, then try again.";
      } finally {
        updating = false;
      }
    },
  };
}
