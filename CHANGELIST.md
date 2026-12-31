## Summary

Make the **New project with AI** button on **Teams and workflows** readable in dark and light mode.

## Changes

- [`dashboard/src/components/TeamExplorer.tsx`](https://github.com/Reality-Rode/core/blob/fix/new-project-button/dashboard/src/components/TeamExplorer.tsx) gives the button its own style with one background. The other buttons in the row look the same as before.

## Why

The button added the accent background to a shared style that already set the panel background. The panel background won, but the label kept the color meant for the accent. The result was near-black on dark grey in dark mode, and white on white in light mode.

## Subsystem Impact

Only this button changes, in the Default organization and in the link that other organizations show. On hover it now fades slightly, like the main button in the project wizard.

## Verification

- In Chromium on Linux, with the repository's sample data, on the real page. The label's contrast was measured from the rendered colors:

| Mode | At rest | Hover | Keyboard focus |
| --- | ---: | ---: | ---: |
| Dark | 14.7:1 | 12.0:1 | 14.7:1 |
| Light | 6.1:1 | 4.9:1 | 6.1:1 |

- The link version was checked by adding a link with the same classes to that page. It was not opened in a second organization.
- The dashboard tests pass, and the dashboard builds.

## Remaining work

None.
