import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
const upstream = /^(?:https:\/\/github\.com\/|git@github\.com:)Reality-Rode\/core(?:\.git)?$/i;

export function dashboardUpdater(root: string, trustedOrigin = upstream) {
  async function git(...args: string[]) {
    const { stdout } = await run("git", args, {
      cwd: root, windowsHide: true, timeout: args[0] === "fetch" ? 15_000 : 0,
      env: { ...process.env, GIT_TERMINAL_PROMPT: "0", GCM_INTERACTIVE: "never", GIT_SSH_COMMAND: "ssh -o BatchMode=yes" },
    });
    return stdout.trim();
  }

  async function latest() {
    // Never follow Git's parent-directory discovery or a redirected worktree.
    if (!existsSync(path.join(root, ".git")) || process.env.GIT_DIR || process.env.GIT_WORK_TREE) return null;
    if (await git("branch", "--show-current") !== "main" ||
        !trustedOrigin.test(await git("remote", "get-url", "origin"))) return null;
    // Leave FETCH_HEAD alone so a page load doesn't interfere with a manual pull.
    await git("fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
      "origin", "refs/heads/main:refs/remotes/origin/main");
    const [head, target] = (await git("rev-parse", "HEAD", "refs/remotes/origin/main")).split(/\r?\n/);
    if (head === target) return null;
    await git("merge-base", "--is-ancestor", head, target);
    const changed = await git("diff", "--name-only", "--no-ext-diff", head, target, "--", "dashboard/");
    return changed ? target : null;
  }

  let checking: Promise<string | null> | undefined;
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
        const target = await latest();
        const status = await git("status", "--porcelain=v1", "--branch", "--untracked-files=normal");
        if (!target || !/^## main(?:\.\.\.|$)/m.test(status)) {
          return "The update is no longer available. Reload to check again.";
        }
        if (status.includes("\n")) {
          return "The update stopped to protect local Git changes. Commit or stash them, then try again.";
        }
        await git("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", target);
        return null;
      } catch {
        return "Could not update the dashboard. Check your connection and Git checkout, then try again.";
      } finally {
        updating = false;
      }
    },
  };
}
