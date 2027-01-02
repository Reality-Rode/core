## Summary

Refs #212. Reproduce the Python part of opening the dashboard with 5 or 400 synthetic sessions. Compare the same visible records with and without large Git snapshots.

## Changes

- [`scripts/dashboard_load_timing.py:L1-L304`](https://github.com/Reality-Rode/core/blob/feat/212-dashboard-load-timing/scripts/dashboard_load_timing.py#L1-L304) measures catalog and workflow requests and exports the reports in a temporary folder.
- [`scripts/test_dashboard_load_timing.py:L1-L114`](https://github.com/Reality-Rode/core/blob/feat/212-dashboard-load-timing/scripts/test_dashboard_load_timing.py#L1-L114) checks counts, sizes, timing, isolation, integrity and cleanup, including deliberate failures.
- [`docs/roadmap.md:L27`](https://github.com/Reality-Rode/core/blob/feat/212-dashboard-load-timing/docs/roadmap.md#L27) and [`docs/roadmap.md:L60`](https://github.com/Reality-Rode/core/blob/feat/212-dashboard-load-timing/docs/roadmap.md#L60) separate offline measurement from the remaining browser and network work.
- [`CHANGELIST.md:L1-L21`](https://github.com/Reality-Rode/core/blob/feat/212-dashboard-load-timing/CHANGELIST.md#L1-L21) records the baseline and verification.

## Why

A slow first request can spend time processing records before anything reaches the browser. This gives the team a repeatable way to isolate that cost before choosing which lists to page.

## Subsystem Impact

Developer tools only. This uses temporary named organizations and skips usage collection. It does not change existing records, dashboard behavior or #259's background refresh. Only synthetic copies omit evidence. No dashboard server, sign-in or provider is needed.

## Verification

110 tests passed. The default run verified matching projections, session counts, organization isolation, unchanged fixture hashes and cleanup. It waited 120.0003 seconds between the two groups of samples. Full records ranged from 1.21 to 2.70 MB. The help command also passed after adding the space and wait requirements.

Run in PowerShell at the checkout root with the development Python. Allow about 1 GB of temporary space.

```powershell
$env:PYTHONPATH = (Get-ChildItem (Join-Path $PWD 'packages') -Directory | ForEach-Object { Join-Path $_.FullName 'src' }) -join ';'
python -B -m pytest -p no:cacheprovider -q --tb=short scripts/test_dashboard_load_timing.py packages/pipeline/tests/test_session_records.py packages/pipeline/tests/test_live_export_perf.py
python -B scripts/dashboard_load_timing.py --help
python -B scripts/dashboard_load_timing.py
```

Each timing column shows first, repeat and return in milliseconds. The last column gives the first workflow payload in bytes before and after gzip.

| Sessions | Git evidence | Catalog | Workflow | Report export | Workflow bytes |
| --- | --- | --- | --- | --- | --- |
| 5 | full | 25 / 15 / 20 | 25 / 23 / 34 | 5914 / 89 / 83 | 5675 / 809 |
| 5 | reduced | 28 / 22 / 22 | 24 / 24 / 26 | 93 / 75 / 184 | 5675 / 808 |
| 400 | full | 25 / 26 / 19 | 1023 / 860 / 4155 | 1443 / 1357 / 1598 | 320167 / 6382 |
| 400 | reduced | 26 / 20 / 32 | 192 / 153 / 282 | 1437 / 466 / 423 | 320167 / 6381 |

One Windows run while other tests were running. The first export may include one-time initialization costs. The samples share a process and OS file caches. The return call for each case occurs at least two minutes after its repeat. These are Python calls and serialized sizes. Browser readiness, actual wire bytes, LAN and signed-in phone behavior still need separate checks. Keep #212 open.
