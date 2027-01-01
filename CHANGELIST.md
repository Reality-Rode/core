<!-- claude-projects-attribution: {"github_login":"Blhester"} -->
_Requested by **Benjamin** · [project thread](https://claude.ai/code/project/chan_011SpJDeHK1Kq4E5X4rhQ6Wg?thread=cmsg_011SpJDeHK1Kq4E5X4rhQ6WgKSaVsAqU7yYnfEzdstDrJZ)_

## Summary

Requests such as "Improve the character model" now start in a role that can do the work in a game project. Until now that one started as a security reviewer.

## Changes

- A game project's role choice recognizes more words for a change: for example improve, update, change, adjust, polish, remove, replace, rename, resize and clean up.
- "Update me on the portrait" and questions such as "What would improve the portrait?" are not requests for a change, so they keep their present role.

## Why

The earlier change covered make, fix, import, export and merge. Without a word that it knows, the choice went by single words, and "model" matches the security role's `threat-model` tag.

## Subsystem Impact

- **Pipeline:** one list of words in `session_hook.py`, used only for a Studio organization. Other organizations choose as before. The files of the Codex plugin don't change.
- **Tests:** three more requests and three messages that are not one. The affected tests pass.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01Cg5gefby4bS7i4DUAXRyG6
