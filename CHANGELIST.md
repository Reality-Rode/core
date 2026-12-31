## Summary

Show the saved name of every role and policy in the dashboard, and make sure new ones have a name.

## Changes

- [`packages/pipeline/src/pipeline/team_maps.py`](https://github.com/Reality-Rode/core/blob/fix/definition-names/packages/pipeline/src/pipeline/team_maps.py) reads `title` for roles and workflows. Before, only policies and definitions from guided setup had their names read.
- [`dashboard/src/lib/displayNames.ts`](https://github.com/Reality-Rode/core/blob/fix/definition-names/dashboard/src/lib/displayNames.ts) looks up saved titles first, then the built-in names, then makes a name from the ID. The Agents, Traces, Checks, Economics, Correlation, Instructions and Studio pages all use it.
- [`packages/pipeline/src/pipeline/authoring.py`](https://github.com/Reality-Rode/core/blob/fix/definition-names/packages/pipeline/src/pipeline/authoring.py) refuses to stage a new role or policy without a title, and preview warns about it. `pipeline.new_doc` takes `--title`.
- Studio's starter drafts, the AI drafting requests for every provider and the Organization Manager instructions include a title. A rule suggested in chat without a title is named after its opening words, and keeps that name if its title is later cleared.
- [`packages/pipeline/src/pipeline/policy_metadata.py`](https://github.com/Reality-Rode/core/blob/fix/definition-names/packages/pipeline/src/pipeline/policy_metadata.py) no longer writes a YAML alias when it edits the title of an older policy. Studio refused any later metadata edit to such a policy.
- The game studio template's own roles and policies have titles.

## Why

Most custom roles and policies showed "Name unavailable". Role titles were ignored, several pages only knew a fixed list of names, and nothing asked for a title when a definition was created.

## Subsystem Impact

Existing definitions without a title still load, run and can be edited. A script that stages new roles or policies, or calls `pipeline.new_doc` for them, must now supply a title. Run, task and reference IDs are still never shown as names. Built-in definitions and mandatory shared policies are unchanged.

## Verification

On Linux with Python 3.13 and Node:

- All 350 dashboard tests pass, and the dashboard builds.
- 3,840 pipeline tests pass. 8 fail in the same way on an unchanged copy of main, because this container runs as root and has limited network access. 24 knowledge package tests also fail there with and without this change.
- After the last review fixes, the 40 role and chat rule tests pass. The full pipeline suite was run before them.
- In a browser, a sample game studio showed saved titles for titled roles and policies, and names made from the ID for untitled ones, on the Agents and Instructions pages. Studio's role list was also checked.

## Remaining work

[#211](https://github.com/Reality-Rode/core/pull/211) names notes and procedures, and should merge after this.
