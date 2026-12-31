## Summary

The Projects page now shows images and video beside the work that made them: as a cover on each feature, and in an **Images and video** section with versions to compare.

This builds on the Projects page (#134) and the Needs you list (#137).

## Changes

- [`packages/pipeline/src/pipeline/showcase.py:L105-L342`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/src/pipeline/showcase.py#L105-L342) reads one file, only from inside the project folder the session names. It checks the content, not only the name, and sets decode limits.
- [`packages/pipeline/src/pipeline/showcase.py:L389-L525`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/src/pipeline/showcase.py#L389-L525) keeps each organization within 500 MB. Picked up files give up their copies before shared ones, and pinned files keep theirs.
- [`packages/pipeline/src/pipeline/showcase.py:L553-L577`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/src/pipeline/showcase.py#L553-L577) is the command an agent runs to show a file with a caption.
- [`packages/pipeline/src/pipeline/showcase.py:L619-L830`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/src/pipeline/showcase.py#L619-L830) finds images and video that recorded turns changed, a few seconds of work at a time. It survives restarts, locked files and an image that stops the worker.
- [`packages/pipeline/src/pipeline/project_board.py:L474-L537`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/src/pipeline/project_board.py#L474-L537) checks the previews index and places each file with the feature or project of its session. A damaged index counts as empty.
- [`packages/pipeline/tests/test_showcase.py:L1-L1238`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/tests/test_showcase.py#L1-L1238) covers paths, links, content checks, limits, crashes, pickup, other organizations, exports and packs.
- [`packages/pipeline/src/pipeline/record_backup.py:L636-L643`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/src/pipeline/record_backup.py#L636-L643) leaves saved copies out of a backup and says so. `--include-previews` adds them.
- [`packages/pipeline/pyproject.toml:L10-L10`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/packages/pipeline/pyproject.toml#L10-L10) adds Pillow, used only for thumbnails.
- [`dashboard/server/showcasePlugin.ts:L1-L241`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/server/showcasePlugin.ts#L1-L241) serves saved copies to this computer only, runs the pickup and saves pins, removals and excluded folders.
- [`dashboard/server/projectBoardPlugin.ts:L91-L93`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/server/projectBoardPlugin.ts#L91-L93) turns the board routes off when the dashboard is open to the network.
- [`dashboard/server/liveDataPlugin.ts:L357-L358`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/server/liveDataPlugin.ts#L357-L358) keeps a saved preview from starting a full export.
- [`dashboard/src/components/projects/Previews.tsx:L1-L297`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/src/components/projects/Previews.tsx#L1-L297) shows the covers, the **Images and video** section, versions, comparison and the excluded folders.
- [`dashboard/src/lib/showcase.ts:L1-L91`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/src/lib/showcase.ts#L1-L91) holds the wording, links and reply checks.
- [`dashboard/scripts/showcase-server.test.mjs:L1-L477`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/scripts/showcase-server.test.mjs#L1-L477) and [`dashboard/scripts/showcase.test.mjs:L1-L77`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/dashboard/scripts/showcase.test.mjs#L1-L77) test the server and the page logic.
- [`docs/showcase.md:L1-L61`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/docs/showcase.md#L1-L61) explains sharing, what is picked up, limits and Pillow.
- [`docs/ui-spec.md:L44-L57`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/docs/ui-spec.md#L44-L57) and [`docs/record-backups.md:L44-L49`](https://github.com/Reality-Rode/core/blob/feat/showcase-vd4/docs/record-backups.md#L44-L49) describe the page and the backup option.

## Why

The page listed what agents did, but not what it looks like. For visual work the owner had to find the files by hand.

Files arrive in two ways:

- **Shared.** An agent runs `python -m pipeline.showcase add` for a session, with a caption.
- **Picked up.** While the page is open, the dashboard looks at files that recorded turns changed and saves the newest images and videos.

Copies are saved, because working folders are often deleted or overwritten. The project's own files are never changed.

## Subsystem Impact

One new Python module, one server plugin and one page section. The hooks and recorders do not change. Previews are not part of exports, organization packs or a dashboard that is open to the network.

- **New dependency:** Pillow. An environment set up earlier needs `python -m pip install "pillow>=12.2"`. Install it before the updated dashboard first opens the page. Without it, files are still saved and open normally, but cards show an icon, and features have no cover. Installing it later does not add thumbnails to files that were already picked up.
- **Open to the network:** the whole Projects page is now off in that mode, also on the same computer, as Studio saves already are.
- **Backups** leave the copies out unless `--include-previews` is given. The list of previews is always included, and a restored page shows which copies are missing.

Limits:

- Agents have to be told about the command. The admission text does not mention it yet.
- Each checkout keeps its own previews. A share must use the checkout that the dashboard runs from, and the reply has a note where that can matter.
- SVG, HTML and links are refused. Videos have no thumbnail.
- Sessions of experiments and managed runs cannot share files, and nothing is picked up from them.
- On first load, the last 200 lines of each run log are read, and at most 12 files are taken from each turn, newest first.
- Near the limit of 2,000 files with 10 versions each, picking up 12 files took 36 to 67 s in synthetic tests, against 6.5 s with few files. The board stayed usable meanwhile. A pin made during such a pickup typically waited 2.7 s, and 6.6 s at worst.
- If more than 200 log lines are unread, a share that ends at the exact moment a pickup starts can make it skip older turns. Sharing the file by hand still works.
- An image whose decoding was interrupted twice stays without a thumbnail until it is shared by hand.

## Verification

- `npm test` in `dashboard`: 304 passed, 0 failed. `npm run build`: passed.
- Python tests for previews, the project board, Needs you, backups, organization isolation, the live catalog, exports and packs: 380 passed, 2 skipped on Windows.
- Browser check with a synthetic organization: a shared image appeared within seconds, and changed files were picked up without a reload. Versions, comparison, pin, remove, excluding a folder and undoing that all worked. Real WebM and MP4 clips played. The page was also checked without Pillow. There was no sideways scrolling at 375 px.
- Independent code and security reviews ran, and checked the fixes again. A crafted JPEG that kept the decoder busy, lost files after a lock or a restart, and three lower security findings are fixed. Later small fixes were reviewed too.
- Not run: macOS and Linux by hand, Firefox, Safari, a screen reader, and filling the real 500 MB.
