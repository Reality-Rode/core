# Use different repositories in one organization

Suppose the organization already uses a website checkout at `D:\sites\web`. An engineering team works in `D:\engineering`, with a Git checkout at `D:\engineering\service` and linked worktrees in `D:\engineering\worktrees`.

1. Install a local session workflow and its participants on the engineering team. A workflow that requires the managed controller cannot serve as the local default.
2. In **Data and settings → Team directories**, choose the installed team. Add `D:\engineering` under **Directory paths** and enter `D:\engineering\service` under **Team Git checkout**. Save both together.
3. Check the selection with `python -B -m pipeline.session_hook suggest-role --repo D:\engineering --task "Resume backlog work"` using the installed harness. Check the website separately. Start a new chat in the intended checkout or worktree.

## Where Git checks run

| Chat directory | Git checkout for the session |
| --- | --- |
| Workspace or a plain folder under it | Configured team checkout |
| Folder in the team checkout | Configured team checkout |
| Registered linked worktree inside the assigned workspace | That linked worktree |
| Unrelated nested repository | Refused unless a more specific assignment applies |
| Website with its existing assignment | Original organization target |

Keep one worktree per session. When starting work on a feature in a sibling worktree, open the chat there so the baseline covers the files being edited. A workspace chat checks the configured root and cannot verify all sibling changes.

## Limits and recovery

- The binding is private to this operator and harness installation. Organization knowledge, team workflows and records remain in their existing locations. The organization target, managed controller and Organization Manager keep their own project restrictions. Game studios always use their configured project.
- Use an existing absolute path to a committed local checkout. Avoid links, junctions, network paths, separate clones and copied Git pointer files. Every assigned directory must contain the checkout, be inside it or belong to a registered worktree. A more specific directory assignment wins.
- A stale path or inconsistent Git registration blocks routing. Repair the checkout or reload the saved directories and update the path. If a session's checkout changed, start a new session. Earlier sessions without a team retain their original scope.
- Leave the checkout field empty to keep legacy behavior. Clearing it restores the organization default, or the assigned folder when no target is configured. Removing all directories clears the override. Reload before saving if another editor changed the settings.
- Upgrade the dashboard and hooks together. Before reverting to a version that accepts only lists of directories, remove the new assignments in the updated dashboard. An older reader cannot interpret entries with an explicit checkout.
