# Back up and restore live records

Git ignores an organization's live records. `git worktree remove` deletes them with the checkout and shows no warning. Keep a backup outside every checkout before you remove one.

You can also [keep the live records outside the checkout](records-location.md). They still need backups.

A backup covers one organization:

| Included | Contents |
| --- | --- |
| `data/` | Everything in it, such as sessions, the run log, review decisions, owner choices and SQLite stores. Folders added later are included too. Saved images, video and samples are an exception, see below. The other is `data/waiting`, which only says what chats wait for right now |
| `traces/`, `research/` | Recorded traces and research |
| `org.yaml`, `knowledge/`, `evals/` | The organization's definitions |

A backup of `default` leaves out `orgs/`. Back up each named organization separately. Project repositories, settings in your user profile and the dashboard's exports are not included.

**Backups contain private data.** They are not encrypted. Choose a local folder that only you can read, and keep it out of Git and shared folders.

## Back up

Use the same Python environment as the harness. Set `--repo` to the checkout that holds the records, and replace the example folders with your own. The result names the `source` folder it copied. Check it before you remove a worktree.

```text
python -B -m pipeline.record_backup backup --org default --repo /path/to/checkout --destination /path/to/backups
python -B -m pipeline.record_backup status --org default --destination /path/to/backups
python -B -m pipeline.record_backup verify --org default --destination /path/to/backups --backup <backup-id>
```

You can keep working during a backup. SQLite stores are copied through SQLite's backup API. Sessions, the run log, team settings and definitions are read under the harness's own locks. Other files are read again if they change during the copy. The files are not all from the same instant.

Two limits apply. A large database that is written constantly is copied in one pass, which can make its writers wait. On Windows, a program that replaces a file without a harness lock can fail if the backup is reading that file at that moment. For the quietest backup, run it when no agents are working.

The tool checks every copied file against a SHA-256 manifest before the backup appears in `list`. An interrupted backup never appears. `status` shows the last success, the last failure and any backup that did not finish. That includes runs that could not start, such as when the checkout is missing. Failed commands exit with code 1.

- **Folder.** Each organization gets its own folder inside the destination. The tool refuses a destination inside a Git checkout. Use a different destination for each checkout.
- **Links.** A link that leads outside the organization's records stops the backup and is named in the error. A link to something already included is listed under `skipped` and is not recreated on restore.
- **Hard links.** A file with a second name stops the backup, because the other name can belong to another organization. Git's own object files are the exception.
- **Lock files.** Empty `.lock` files are left out.
- **Databases.** If a program stopped while writing a database, the backup names the file and stops. Open it once with the program that uses it, then try again. Reading a database can leave empty `-wal` and `-shm` files beside it.
- **Empty checkouts.** If `data/` has no records but an earlier backup does, the backup fails. This catches a checkout that was deleted and created again. The placeholder files that Git tracks do not count.

### Large folders

Every backup is a full copy. It is not compressed, and it does not share files with earlier backups. Each file is copied and then read again to check it. Large files under `data/` add their full size to every backup and make it slower. With `--keep 7`, allow space for eight copies, because the new backup is finished before an old one is removed. The result of each backup shows its size in `bytes`.

### Saved images, video and samples

The Projects page keeps copies of images, video and samples in `data/previews/media`, up to 500 MB. A backup leaves these copies out and says so. `previews_left_out` in the result shows how many files and bytes were left out. It also appears in `list`, `status` and the result of a restore. The list of previews itself is always included, so a restored page still names them and shows that the saved copies are missing.

Add `--include-previews` to `backup` to include the copies. They never count as records, so they do not affect `kept_larger` or the check for empty checkouts.

## Schedule it

This command is safe to repeat. It does nothing when a backup less than 20 hours old exists, and keeps the newest seven.

```text
python -B -m pipeline.record_backup backup --org default --repo /path/to/checkout --destination /path/to/backups --if-older-than-hours 20 --keep 7
```

`--keep` removes older complete backups made by this tool, and only after a new backup passes its checks. Without it, nothing is removed. A backup with more than twice as many record files as the new one is also kept and listed under `kept_larger`. Review it, then delete its folder yourself if you no longer need it. This protection ends once the checkout has at least half as many record files again, so copy an old backup elsewhere if you want to keep it.

RealityRode does not create a schedule. To add one yourself, put the command in a script that sets `PYTHONPATH` as you do for the harness, with full paths to Python and both folders. Then:

- **Windows.** In Task Scheduler, create a basic task that starts the script daily. Turn on **Run task as soon as possible after a scheduled start is missed**.
- **Linux.** Run `crontab -e` and add a line such as `0 * * * * /path/to/backup-records.sh`.

Check `status` from time to time. The tool does not send alerts.

## Restore

```text
python -B -m pipeline.record_backup list --org default --destination /path/to/backups
python -B -m pipeline.record_backup restore --org default --destination /path/to/backups --backup <backup-id> --to /path/to/new-folder
```

The target must be new or empty, and outside Git checkouts unless Git ignores it. The tool never replaces existing records. It checks every file first, and a damaged backup restores nothing. If a restore is killed, delete the `.restoring-` folder it leaves beside the target.

- **Named organization.** You can restore straight to `orgs/<id>` in a checkout that does not have that organization yet. Check the project path in `org.yaml` afterwards.
- **Default organization.** Restore to a separate folder and compare it with the checkout. Stop the dashboard and active sessions before you copy anything back.

Digests detect damage. They do not prove who made a backup, so restore only backups you trust.
