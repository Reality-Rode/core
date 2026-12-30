# Images and video on the Projects page

The Projects page shows images and video beside the work that made them. They arrive in two ways:

- **Shared.** An agent, or you, runs one command to show a file, with a caption.
- **Picked up.** While the Projects page is open, the dashboard looks at the files that recorded turns changed and saves a copy of the newest images and videos.

Everything stays on this computer. Previews are not part of exports, organization packs or the read-only phone view.

## Share a file

Run this with the same Python environment, `--repo` and `--org` as your other session commands. The dashboard does not need to be running.

```sh
python -B -m pipeline.showcase add --session <session-id> --file screenshots/menu.png --caption "The new menu"
python -B -m pipeline.showcase list --session <session-id>
```

`--file` is a path inside the session's project folder, either absolute or relative to that folder. The reply is one JSON object. If `ok` is false, the command exits with code 1 and `error` says why. A `note` explains a missing copy or thumbnail.

Share a file again after you change it. The page keeps the earlier version, so both can be compared. Sharing the same content again only updates the caption.

## What is accepted

- PNG, JPEG, WebP and GIF images, and MP4, MOV and WebM video. The contents decide the type, not only the name. SVG and HTML are refused because they can contain scripts.
- Files inside the project folder that the session's record names. Links, hard links, paths with `..`, network paths, Git's own folder and the harness's records are refused.
- Images up to 50 million pixels.
- Sessions of experiments and managed runs can't share files, and nothing is picked up from them.

Captions are cleaned of file paths and secrets. A file whose name contains something private is refused.

## What is picked up

Pickup reads new lines in the run log. The first time, it reads the last 200 lines. From each turn it takes at most 12 files, the most recently changed first. It skips:

- folders named `textures`, `materials`, `sprites`, `node_modules`, `dist`, `build` or `library`, and folders whose name starts with a dot
- folders you excluded on the page
- files changed more than 10 minutes after the turn was recorded
- content you removed from the page

## Copies and space

Copies are kept in `data/previews` of the organization's records folder. Your own files are never changed.

| Limit | Value |
| --- | --- |
| Total for one organization | 500 MB, including thumbnails |
| One image, one video | 20 MB, 100 MB. Larger files are listed without a copy |
| Versions of one file | 10 |
| Files listed | 2,000 |

When space runs out, picked up files lose their copies before shared ones, oldest first. Pinned files keep theirs. If pinned files fill the space, new files are listed without a copy. **Remove** deletes the copies of all versions.

Backups leave the copies out unless you add `--include-previews`. See [Back up and restore live records](record-backups.md).

## Thumbnails need Pillow

Pillow is installed with the pipeline package. In an environment set up before this feature, install the package again or run `python -m pip install "pillow>=12.2"`. Without it, files are still checked and saved, but have no thumbnails. Videos never have one.
