## Summary

Name notes, facts and procedures on the Instructions and policies page. This builds on [#205](https://github.com/Reality-Rode/core/pull/205) and includes its commits until that merges.

## Changes

- [`packages/knowledge/src/knowledge/mcp_server.py`](https://github.com/Reality-Rode/core/blob/fix/note-names/packages/knowledge/src/knowledge/mcp_server.py) saves the title of a suggested note. Before, it was only used to make the ID. Line breaks and `---` are removed, so a title cannot change the rest of the header.
- [`packages/pipeline/src/pipeline/live_catalog.py`](https://github.com/Reality-Rode/core/blob/fix/note-names/packages/pipeline/src/pipeline/live_catalog.py) lists saved titles for every document type, not only policies.
- [`dashboard/src/lib/displayNames.ts`](https://github.com/Reality-Rode/core/blob/fix/note-names/dashboard/src/lib/displayNames.ts) names a document from its title, or from its ID without the prefix and date.

## Why

Notes and procedures showed "Name unavailable", even when the person who suggested the note had given it a title.

## Subsystem Impact

Existing notes are unchanged. An untitled one gets a name made from its ID, such as "Eval on dashboard" for `note-eval-on-dashboard`. IDs made only of random characters or digits still show "Name unavailable".

## Verification

On Linux with Python 3.13 and Node:

- All 351 dashboard tests pass, and the dashboard builds.
- The proposal header safety test passes with a title that tries to add lines and end the header.
- 76 catalog, export, page note and feedback tests pass.
- 24 knowledge package tests can't run in this container and fail the same way on main, so GitHub's checks cover them.
