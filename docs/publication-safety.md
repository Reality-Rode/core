# Keeping local work out of releases

Before bringing the cleanup into an older checkout, back up any local session
records and dashboard exports outside the repository. Git can remove unchanged
previously tracked files during an update. Do not discard local modifications
to resolve an update conflict.

## Local checks

With Python 3.12 or later and Git installed, run this once per clone from the
repository root, after reviewing the script.

```sh
python scripts/publication_guard.py install
```

The installer copies the guard into the Git hooks directory and refuses to
overwrite existing hooks. Linked worktrees usually share these hooks. Inspect
`git rev-parse --git-path hooks` and any configured `core.hooksPath` first.
If you already have hooks, call the reviewed script in staged mode from
pre-commit and in push mode from pre-push, preserving all input lines for each
check. Reinstall reviewed updates deliberately. Hooks do not travel with a clone.

Keep proprietary work in a separate private repository. Mark confidential drafts
with a comment such as `# RR-PRIVATE: internal`. The marker is a warning to the
guard, not access control. Keep sessions, local organizations, private packs,
traces and exports outside the files selected for publication. Export snapshots
to an explicit location outside the checkout using `pipeline.export_ui --out`.
Only the three tracked example and placeholder paths are allowed in root data.
Use synthetic fixtures outside reserved directories for tests.

## Coverage and limits

- Pre-commit checks the index, including forced additions and renamed files.
  Pre-push checks each incoming commit beyond the public baseline and any
  existing remote tip, including records deleted by a later commit. Use a full
  clone. Shallow pushes fail closed.
- The checker recognizes reserved paths, explicit private markers, selected
  JSON record structures and exact copies of the original generated blobs.
  It reports no record contents. Review the staged diff and outgoing commits
  yourself, including commit messages, archives and unmarked source.
- Run `python -I -B scripts/publication_guard.py range HEAD origin/main` to
  check commits reachable from the tip but not the base. Both arguments
  accept commit names, tags and abbreviated or full SHAs.
- CI repeats the range check for pull requests and pushes covered by the
  workflow. It runs after upload. A failed check does not retract an upload.
  GitHub secret scanning is complementary. Never publish private inputs to
  test these defenses.
- Dashboard builds copy only named branding files from the public directory.
  Do not distribute local exports or serve a working directory.

Run `python -m unittest discover -s scripts -p test_publication_guard.py` to
exercise the checks in disposable repositories.
