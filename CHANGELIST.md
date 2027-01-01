<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgV5ZYNVYxjBRHjazpYp8MMv)_

## Summary

One feature is built by many sessions and roles, and nothing connected them. A session can now name its feature when it starts, and the Projects page groups by it.

## Changes

- `admit --feature "<name or ID>"` joins a feature. An unknown name is refused with a list of likely matches, unless `--new-feature` is given, so a spelling difference does not split a feature.
- Without `--feature`, a new session takes the last feature of its chat, a helper agent takes its chat's, and a reviewer admitted with `--reviews` takes the author's.
- `session_hook features` lists the features. `session_hook feature --session <id> --feature <name or ID>` sets or corrects one on a session that already exists, such as one that a hook started.
- The Projects page uses a session's own feature before its run or branch. A move made on the page still comes first.

## Why

In one organization, 393 of 456 sessions had no workflow run ID, so the cost and the roles of a feature could not be seen. The run ID could not be used for this, because a run ID that differs from the session ID marks an agent's session and changes its role choice.

A session with recorded turns cannot change feature through `admit`, because its cost cannot be split.

## Subsystem Impact

- **`session_hook` and the hooks that use it:** one more saved field. Roles, limits and steps stay the same.
- **Projects page:** its cache is rebuilt once.
- **Cost and efficiency, Activity:** not changed here. Cost by feature follows separately.

Reading session records for this is limited to the 64 newest unread ones per start, so a chat does not wait long in a large organization.

This replaces #266 with one signed commit. All 18 GitHub checks passed there.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5geeQpZaABgZYYiKWfLC
