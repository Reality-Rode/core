# Back up and restore live records

Git ignores an organization's live records. `git worktree remove` deletes them with the checkout and shows no warning. Keep a backup outside every checkout before you remove one.

A backup covers one organization:

| Included | Contents |
| --- | --- |
| `data/` | Sessions, the run log, review decisions and SQLite stores |
| `traces/`, `research/` | Recorded traces and research |
| `org.yaml`, `knowledge/`, `evals/` | The organization's definitions |

A backup of `default` leaves out `orgs/`. Back up each named organization separately. Project repositories, settings in your user profile and the dashboard's exports are not included.

**Backups contain private data.** They are not encrypted. Choose a local folder that only you can read, and keep it out of Git and shared folders.

## Back up

Run these from the checkout that holds the records, with the same Python environment as the harness. Replace the example folder with your own.

```text
python -B -m pipeline.record_backup backup --org default --destination /path/to/backups
python -B -m pipeline.record_backup status --org default --destination /path/to/backups
python -B -m pipeline.record_backup verify --org default --destination /path/to/backups --backup <backup-id>
```

You can keep working during a backup. SQLite stores are copied through SQLite's backup API. Session files and the run log are copied under the harness's own locks. Each file is consistent, but the files are not all from the same instant.

The tool checks every copied file against a SHA-256 manifest before the backup appears in `list`. An interrupted backup never appears. `status` shows the last success, the last failure and any backup that did not finish. Failed commands exit with code 1.

- **Folder.** Each organization gets its own folder inside the destination. The tool refuses a destination inside a Git checkout. Use a different destination for each checkout.
- **Links.** A link that leads outside the organization's records stops the backup and is named in the error. A link to something already included is listed under `skipped` and is not recreated on restore.
- **Lock files.** Empty `.lock` files are left out.

## Schedule it

This command is safe to repeat. It does nothing when a backup less than 20 hours old exists, and keeps the newest seven.

```text
python -B -m pipeline.record_backup backup --org default --destination /path/to/backups --if-older-than-hours 20 --keep 7
```

`--keep` removes older complete backups made by this tool, and only after a new backup passes its checks. Without it, nothing is removed.

RealityRode does not create a schedule. To add one yourself, put the command in a script that sets `PYTHONPATH` as you do for the harness, with full paths to Python and the checkout (`--repo`). Then:

- **Windows.** In Task Scheduler, create a basic task that starts the script daily. Turn on **Run task as soon as possible after a scheduled start is missed**.
- **Linux.** Run `crontab -e` and add a line such as `0 * * * * /path/to/backup-records.sh`.

Check `status` from time to time. The tool does not send alerts.

## Restore

```text
python -B -m pipeline.record_backup list --org default --destination /path/to/backups
python -B -m pipeline.record_backup restore --org default --destination /path/to/backups --backup <backup-id> --to /path/to/new-folder
```

The target must be new or empty. The tool never replaces existing records. It checks every file first, and a damaged backup restores nothing.

- **Named organization.** You can restore straight to `orgs/<id>` in a checkout that does not have that organization yet. Check the project path in `org.yaml` afterwards.
- **Default organization.** Restore to a separate folder and compare it with the checkout. Stop the dashboard and active sessions before you copy anything back.

Digests detect damage. They do not prove who made a backup, so restore only backups you trust.
