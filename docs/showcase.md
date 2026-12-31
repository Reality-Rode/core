# Images and video on the Projects page

The Projects page shows images and video beside the work that made them. They arrive in two ways:

- **Shared.** An agent, or you, runs one command to show a file, with a caption.
- **Picked up.** While the Projects page is open, the dashboard looks at the files that recorded turns changed and saves a copy of the newest images and videos.

Everything stays on this computer. Previews are not part of exports, organization packs or the read-only phone view.

## Share a file

Run this with the same Python environment and `--org` as your other session commands. Set `--repo` to the checkout that the dashboard runs from. Each checkout keeps its own previews, so a share saved in another one, such as a linked worktree, does not show there. The dashboard does not need to be running.

```sh
python -B -m pipeline.showcase add --repo <dashboard-checkout> --session <session-id> --file screenshots/menu.png --caption "The new menu"
python -B -m pipeline.showcase list --repo <dashboard-checkout> --session <session-id>
```

`--file` is a path inside the session's project folder, either absolute or relative to that folder. The reply is one JSON object. If `ok` is false, the command exits with code 1 and `error` says why. A `note` explains a missing copy or thumbnail, or that the share shows only in a dashboard that runs from this checkout.

Share a file again after you change it. The page keeps the earlier version, so both can be compared. Sharing the same content again only updates the caption.

## What is accepted

- PNG, JPEG, WebP and GIF images, and MP4, MOV and WebM video. The contents decide the type, not only the name. SVG and HTML are refused because they can contain scripts.
- Files inside the project folder that the session's record names. Links, hard links, paths with `..`, network paths, Git's own folder, the harness's records and other organizations' files are refused. So is a project folder that is a home folder, a folder above it or a whole drive.
- Images up to 50 million pixels.
- Sessions of experiments and managed runs can't share files, and nothing is picked up from them.

Captions are cleaned of file paths and secrets. A file whose name contains something private is refused.

## What is picked up

Pickup reads new lines in the run log. The first time, it reads the last 200 lines. From each turn it takes at most 12 files, the most recently changed first. It skips:

- folders named `textures`, `materials`, `sprites`, `node_modules`, `dist`, `build` or `library`, and folders whose name starts with a dot
- folders you excluded on the page. An excluded folder applies to every project of the organization that has a folder with that path
- files that Git showed to come from another session or from upstream commits
- files changed more than 10 minutes after the turn was recorded
- the content of a file you removed from the page. New content at the same path, or the same content elsewhere, is picked up

A file that is locked or still being written is tried a few more times.

## Copies and space

Copies are kept in `data/previews` of the organization's records folder. Your own files are never changed.

| Limit | Value |
| --- | --- |
| Total for one organization | 500 MB, including thumbnails |
| One image, one video | 20 MB, 100 MB. Larger files are listed without a copy |
| Versions of one file | 10 |
| Files listed | 2,000 |

When space runs out, picked up files lose their copies before shared ones, oldest first. Pinned files keep theirs. A picked up file never replaces a shared one or a newer one. A new file that finds no space is listed without a copy. **Remove** deletes the copies of all versions.

Backups leave the copies out unless you add `--include-previews`. See [Back up and restore live records](record-backups.md).

## Thumbnails need Pillow

Pillow is installed with the pipeline package. In an environment set up before this feature, install the package again or run `python -m pip install "pillow>=12.2"`. Do this before you open the Projects page for the first time. Without Pillow, files are still checked and saved, but cards show an icon until you open the image, and features have no cover. Files saved that way get a thumbnail only when they are shared again. Videos never have one, and neither do JPEG images with more than 100 progressive scans.
