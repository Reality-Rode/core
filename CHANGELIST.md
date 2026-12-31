## Summary

Agents can now share a small web page as a **sample**, and you can run it on the Projects page. A sample is an HTML file plus everything in its folder. Nothing runs until you click **Run**, one sample runs at a time, and **Stop** or **Close** ends it.

This builds on the images and video of #154 and the records location of #157.

## Changes

- [`packages/pipeline/src/pipeline/showcase.py:L434-L571`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/packages/pipeline/src/pipeline/showcase.py#L434-L571) checks and packs the page and its folder into one saved file. It refuses links, paths outside the folder, files that look like passwords or keys, unknown file types, more than 500 files and more than 20 MB.
- [`packages/pipeline/src/pipeline/project_board.py:L480-L507`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/packages/pipeline/src/pipeline/project_board.py#L480-L507) accepts samples in the list of previews, but only ones that were shared.
- [`dashboard/server/samplePlugin.ts:L1-L302`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/dashboard/server/samplePlugin.ts#L1-L302) runs one sample on a server of its own, on this computer only, with an address that changes on every run.
- [`dashboard/server/liveDataPlugin.ts:L35-L55`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/dashboard/server/liveDataPlugin.ts#L35-L55) finds the saved files where the records are. If that setting is damaged, it shows nothing instead of an outdated copy.
- [`dashboard/src/components/projects/Sample.tsx:L1-L117`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/dashboard/src/components/projects/Sample.tsx#L1-L117) is the **Run** button, the frame and everything that ends a run.
- [`dashboard/src/lib/showcase.ts:L87-L104`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/dashboard/src/lib/showcase.ts#L87-L104) holds the wording and the rules for when a run ends.
- [`dashboard/scripts/sample-server.test.mjs:L1-L604`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/dashboard/scripts/sample-server.test.mjs#L1-L604) tests the server over real connections, including damaged files and a records move.
- [`packages/pipeline/tests/test_showcase.py:L1-L1705`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/packages/pipeline/tests/test_showcase.py#L1-L1705) covers sharing, links, names, secrets and limits.
- [`docs/showcase.md:L1-L128`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/docs/showcase.md#L1-L128) explains sharing, what does not work in a sample, and the known limits.
- [`docs/ui-spec.md:L1-L245`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/docs/ui-spec.md#L1-L245), [`docs/records-location.md:L1-L72`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/docs/records-location.md#L1-L72) and [`docs/record-backups.md:L1-L81`](https://github.com/Reality-Rode/core/blob/feat/live-samples-vd5/docs/record-backups.md#L1-L81) describe the page, shared records and backups.

## Why

A picture of a menu, a small game or a layout does not show how it behaves. Until now you had to find the file and open it yourself.

A sample is code, so it is kept away from everything else:

- It runs in a sandboxed frame without `allow-same-origin`, on a different address than the dashboard.
- The server sends a policy that allows only the sample's own files.
- A second page around the sample keeps its frame from moving to an outside page. The plan expected that this might not be possible to block. It was blocked in every browser tested.
- HTML that is only found in changed files is never picked up. An agent has to share it with the command.

## Subsystem Impact

One new server plugin, one new page component and an addition to the share command. No new dependency. Samples use the existing storage limit, versions, pins, removal and backups. Phones, the network view and exports cannot run them.

**Update every checkout that shares the same records before sharing the first sample.** An older version cannot read a list that contains a sample. It shows no previews until it is updated, and its error suggests removing the previews folder. Nothing is lost, so do not remove the folder.

Known limits, also in `docs/showcase.md`. Current Chrome or Edge is recommended:

- **Firefox and older Chromium-based browsers:** a harmful sample can still contact outside addresses, for example through WebRTC, and send out its own files or what someone types into it. It cannot read the dashboard or the records.
- **Firefox and Safari's engine:** a sample can send the dashboard page back in its history. Unsaved input on that page is lost.
- **Safari's engine and older browsers:** an endless loop freezes the page until the tab is closed.
- **All browsers:** a sample can take the keyboard focus, so use the mouse to click **Stop**. After a stuck sample, quitting the browser within about 20 seconds can leave a busy process behind.
- The check for passwords and keys finds common names and formats only.
- If the dashboard is opened as `[::1]`, **Run** asks you to use `localhost` or `127.0.0.1`.

## Verification

On Windows, on the final code:

- `pytest` for showcase, project board, needs you, record backups and location, organization isolation and transfer, packs, live catalog and exports: 738 passed, 4 skipped. The skipped tests cover things Windows cannot make or handles differently.
- `pytest packages/pipeline/tests/test_records_move.py`: 71 passed.
- `npm test` in `dashboard`: 328 passed. `npm run build` works.

In real browsers, on made-up data, with a sample written to do harm. It ran in Edge 159, Chromium 161, Firefox 159 and 150, and WebKit 26.4:

- It could not read the Studio token, the dashboard page, its APIs or other samples in any of them. Pop-ups, downloads, forms and moving to an outside page were blocked too.
- In Edge and Chromium 161 nothing reached the outside, including WebRTC. In Firefox 159 WebRTC did.
- **Endless loop:** the dashboard stayed usable in Edge, Chromium 161 and Firefox, and the sample closed normally. In WebKit the page froze.
- Run, Stop, Close, version changes, a second tab, 375 px width, and the light and dark themes work.
- Samples also ran after a move of the records on made-up data. A run ends when the records move.

An independent code review and a security review approved the change with fixes. The fixes are included, and the security reviewer checked them again and approved the final code.

The browser tests ran before the last changes to the check for passwords and keys and to the docs. The dashboard code is the same since then.

Not checked: macOS and Linux beyond the checks on GitHub, real Safari, a phone, a screen reader, and a real move of live records while a sample runs.
