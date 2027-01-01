# Images, video and samples on the Projects page

The Projects page shows images, video and runnable HTML samples beside the work that made them. They arrive in two ways:

- **Shared.** An agent, or you, runs one command to show a file, with a caption. This is the only way to add a sample.
- **Picked up.** While the Projects page is open, the dashboard looks at the files that recorded turns changed and saves a copy of the newest images and videos.

Everything stays on this computer. Previews are not part of exports, organization packs or the read-only phone view.

## Share a file

Run this with the same Python environment and `--org` as your other session commands. Set `--repo` to the checkout that the dashboard runs from. Each checkout keeps its own previews, so a share saved in another one, such as a linked worktree, does not show there. The dashboard does not need to be running.

```sh
python -B -m pipeline.showcase add --repo <dashboard-checkout> --session <session-id> --file screenshots/menu.png --caption "The new menu"
python -B -m pipeline.showcase list --repo <dashboard-checkout> --session <session-id>
```

In a [Claude Code](claude-code.md), [Codex](codex.md), [OpenCode](opencode.md) or [Grok Build](grok-build.md) chat with the plugin, the assistant gets a shorter command for this at the start and needs no session ID or checkout from you. Ask it to share the file.

`--file` is a path inside the session's project folder, either absolute or relative to that folder. The reply is one JSON object. If `ok` is false, the command exits with code 1 and `error` says why. A `note` explains a missing copy or thumbnail, or that the share shows only in a dashboard that runs from this checkout.

Share a file again after you change it. The page keeps the earlier version, so both can be compared. Sharing the same content again only updates the caption.

## Share a sample that runs

A sample is an HTML page that people can try on the Projects page, such as a small game or a prototype. Put the page in its own folder, together with the scripts, styles, pictures and other files it needs. Then share the HTML file:

```sh
python -B -m pipeline.showcase add --repo <dashboard-checkout> --session <session-id> --file samples/menu/index.html --caption "Try the new menu"
```

Everything in that folder and the folders below it is saved with the page, as one version. Earlier versions can still be run, one at a time. Nothing is left out silently. If one file can't be accepted, the whole share is refused and `error` names the reason.

A sample runs only after someone clicks **Run**. It can't load files from the internet, and can't see the dashboard, your records or other files. **Use a current version of Chrome or Edge for samples.** Other browsers leave some gaps, see [Known limits](#known-limits). Include libraries and fonts as files in the folder, and refer to them with relative paths. Write names exactly as the files are named, including capital letters. If the page refers to files on the internet, it is saved anyway and `note` says so.

These things don't work in a sample:

- browser storage and cookies: `localStorage`, `sessionStorage`, `indexedDB` and `document.cookie`
- sending forms
- `alert`, `confirm` and `prompt`
- pop-ups, downloads and full screen
- the camera and microphone, and reading the clipboard
- frames inside the page

Using browser storage causes an error. Catch it, or the page can stay empty. If a page or script mentions browser storage or cookies, `note` reminds you.

**Update other checkouts first.** If several checkouts [share one records folder](records-location.md#use-the-records-from-another-checkout), update RealityRode in all of them before you share a sample. An older version can't read a list of previews that has a sample in it. It shows no previews and refuses new ones until it is updated. Nothing is lost. Its error suggests removing the previews folder. Don't do that, because it would delete every saved copy and pin.

A share is refused if:

| Reason | Why |
| --- | --- |
| The HTML file is directly in the project folder | The whole project would be saved with it |
| The folder has a link, junction, hard link or special file | It could bring in files from somewhere else |
| A name starts with a dot, such as `.env` or `.git` | These files are often private. `.DS_Store`, `Thumbs.db` and `desktop.ini` are left out instead |
| A name or a file's contents look like passwords or keys | Anything in a sample can be read by its scripts. This check finds only common names and formats, see below |
| A file is not of a type that web pages use | It is probably there by mistake. Pages, styles, scripts, data, text, images, fonts, sound, video, 3D models, shaders and WebAssembly are accepted |
| There are more than 500 files or more than 20 MB | Samples are meant to be small |

The check for passwords and keys finds private keys, the keys of common services, web addresses with a password in them and file names such as `passwords.txt` or `credentials.json`. It does not look for sign-in tokens (JWTs), `Bearer` headers or values such as `"password": "..."`, because ordinary samples and libraries contain those too. Files named `auth.json` or `cookies.json` are refused by name, so rename them if they hold nothing private, such as translations. Design tools use the name `tokens.json`, so that file is refused only if a value in it looks like a sign-in key. The check doesn't find every format. Look through the folder yourself before you share it.

### Known limits

Run only samples whose source you trust, in a current version of Chrome or Edge. We found no way for a sample to contact the internet in these.

**All browsers**

- A sample can take the keyboard focus and keep it, so text you type on the dashboard can go to the sample. In Chrome and Edge this takes a click in the sample first. Use the mouse to click **Stop**. Don't type passwords while a sample runs.
- If you close a stuck sample and quit the browser within about 20 seconds, the sample's process can keep running and use the processor. End the leftover browser process, or restart the computer.

**Firefox and older Chromium-based browsers**

- A sample written to do harm can contact outside addresses, for example through WebRTC, by opening connections in advance or by loading a page in advance. It could send out its own files, or what someone types into it.
- Clicking a link in a sample with Ctrl, Shift or the middle mouse button can open the address in a new tab.

**Safari and Firefox**

- A sample can move the dashboard page back in its history. The sample ends, and nothing is exposed. Anything you typed on the dashboard but did not save is lost. Open the Projects page again.
- After a key press or click, a sample can write to the clipboard, but not read it.

**Firefox only**

- After a click, a sample can open a floating picture-in-picture video. We could not test this in Safari.

**Safari and older browsers**

- A sample that gets stuck, for example in an endless loop, can freeze the whole page. Close the tab if that happens.
- We did not test whether Safari blocks WebRTC.

## Which images and video are accepted

- PNG, JPEG, WebP and GIF images, and MP4, MOV and WebM video. The contents decide the type, not only the name. An SVG file can't be shared by itself because it can contain scripts. It can be part of a sample.
- Files inside the project folder that the session's record names. Links, hard links, paths with `..`, network paths, Git's own folder, the harness's records and other organizations' files are refused. So is a project folder that is a home folder, a folder above it or a whole drive.
- Images up to 50 million pixels.
- Sessions of experiments and managed runs can't share files, and nothing is picked up from them.

Captions are cleaned of file paths and secrets. A file whose name contains something private is refused.

## What is picked up

Only images and video are picked up. SVG and HTML files are never picked up, because they can contain scripts. Pickup reads new lines in the run log. The first time, it reads the last 200 lines. From each turn it takes at most 12 files, the most recently changed first. It skips:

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
| One sample | 20 MB and 500 files. Larger ones are refused |
| Versions of one file | 10 |
| Files listed | 2,000 |

When space runs out, picked up files lose their copies before shared ones, oldest first. Pinned files keep theirs. A picked up file never replaces a shared one or a newer one. A new file that finds no space is listed without a copy. **Remove** deletes the copies of all versions.

Backups leave the copies out unless you add `--include-previews`. See [Back up and restore live records](record-backups.md).

## Thumbnails need Pillow

Pillow is installed with the pipeline package. In an environment set up before this feature, install the package again or run `python -m pip install "pillow>=12.2"`. Do this before you open the Projects page for the first time. Without Pillow, files are still checked and saved, but cards show an icon until you open the image, and features have no cover. Files saved that way get a thumbnail only when they are shared again. Videos and samples never have one, and neither do JPEG images with more than 100 progressive scans.
