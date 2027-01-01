<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgV5ZYNVYxjBRHjazpYp8MMv)_

## Summary

The dashboard now shows what each feature cost and which roles worked on it. Before, a feature built over many sessions appeared only as separate entries. This builds on #268, which lets a session name its feature.

## Changes

- **Cost and efficiency** opens with **Cost by feature**: estimated cost, tokens, sessions, top roles and last activity. Expand a feature for the cost of each role. **Recent work** is grouped by feature.
- **Activity history** opens on a **Features** view, with a feature filter that stays in the address.
- A feature's page in **Projects** shows estimated cost and tokens for each role.
- Work that belongs to several features counts once, under **Shared with other work**. It is left out of each feature's total.
- Each row says how many of its sessions have token records. A cost is marked **At least** when some prices are missing.
- Features with the same name show a date so you can tell them apart.

## Why

An owner could not see the cost of a feature without adding up its sessions by hand.

## Subsystem Impact

- Dashboard: Cost and efficiency, Activity history, Projects and the move dialog.
- Pipeline: the project board answers a new read-only request for each feature's sessions. Saved records do not change.
- Without the local board, such as in a published snapshot, these pages keep their earlier views.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5geeQpZaABgZYYiKWfLC
