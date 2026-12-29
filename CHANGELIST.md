## Summary

Keep generated sessions and dashboard snapshots out of public commits and builds. Before updating an older checkout, back up local records outside the repository. Previously tracked files may disappear on update. This change preserves Git history.

## Changes

- [`.gitignore:L40-L71`](https://github.com/Reality-Rode/core/blob/8bc2fe058d473e6edf67b79301dacb9aeb0f0c29/.gitignore#L40-L71) excludes workspace state, local exports, sensitive file types and private directories. Untrack the run log, three session records and ten generated dashboard files. Retain both placeholders and the example record.
- [`scripts/publication_guard.py:L11-L54`](https://github.com/Reality-Rode/core/blob/8bc2fe058d473e6edf67b79301dacb9aeb0f0c29/scripts/publication_guard.py#L11-L54) checks staged paths, private markers and recognizable record structures. The installed pre-push hook also checks intermediate commits.
- [`scripts/test_publication_guard.py:L10-L118`](https://github.com/Reality-Rode/core/blob/8bc2fe058d473e6edf67b79301dacb9aeb0f0c29/scripts/test_publication_guard.py#L10-L118) exercises the guard in disposable Git repositories.
- [`dashboard/vite.config.ts:L10-L28`](https://github.com/Reality-Rode/core/blob/8bc2fe058d473e6edf67b79301dacb9aeb0f0c29/dashboard/vite.config.ts#L10-L28) limits public assets copied into builds to three regular branding files.
- [`.github/workflows/ci.yml:L9-L29`](https://github.com/Reality-Rode/core/blob/8bc2fe058d473e6edf67b79301dacb9aeb0f0c29/.github/workflows/ci.yml#L9-L29) checks incoming commit ranges and runs the guard tests. CI also exports outside the checkout and checks a synthetic dashboard build probe.
- [`docs/publication-safety.md:L1-L39`](https://github.com/Reality-Rode/core/blob/8bc2fe058d473e6edf67b79301dacb9aeb0f0c29/docs/publication-safety.md#L1-L39) explains installation, backups and limitations.

## Why

Ignore rules do not protect tracked files and a clean final snapshot can hide an earlier commit with local data. Checks before commit and push reduce accidental publication. CI can flag a problem only after upload.

## Subsystem Impact

Git staging and push checks are local to clones with the reviewed hooks installed. The dashboard continues to read live data locally. Production builds omit local snapshots. No change to workflow execution, application access controls or licensing.

## Verification

- `python -B -m unittest discover -s scripts -p test_publication_guard.py -v` passed all 8 tests.
- `git diff --cached --check` passed. All 14 untracked files remained present and ignored in the cleanup checkout.
- `python -I -B scripts/publication_guard.py range 8bc2fe058d473e6edf67b79301dacb9aeb0f0c29 c133b3b0e2338bce91b825abb39a72f294895000` passed.
- In `dashboard`, `node node_modules/typescript/bin/tsc --noEmit` and `node node_modules/vite/bin/vite.js build` passed with existing local snapshots. Verified no `dist/data` and all three branding assets present.
- The dashboard package test script run with Node 24 passed all 107 tests.
