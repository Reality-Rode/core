# Keep live records outside the checkout

By default, live records sit in the checkout under `data/` and `orgs/`. Git ignores them, and `git worktree remove` deletes them. You can keep them in a folder of your own instead. This is off until you turn it on for a checkout.

| Records | In the checkout | In the records folder |
| --- | --- | --- |
| Default organization | `data/` | `default/data/` |
| Named organizations, with their definitions | `orgs/<id>/` | `orgs/<id>/` |

The default organization's `knowledge/`, `evals/`, `traces/` and `research/` stay in the checkout. [Back up](record-backups.md) `traces/` and `research/` before you remove a worktree.

The records folder is `.reality-rode/records` in your user folder unless you pass `--to`. It can be on another drive, and its path can contain spaces. It must be outside every Git checkout. Choose a folder that only you can read.

## Move the records

[Back up every organization](record-backups.md) first. Finish active sessions and managed runs, then stop the dashboard, the Claude Code token use receiver and any agent apps that use the RealityRode knowledge server. Use the same Python environment as the harness.

```text
python -B -m pipeline.records_move preview --repo /path/to/checkout
python -B -m pipeline.records_move move --repo /path/to/checkout --confirm <code>
```

`preview` changes nothing. It lists the organizations, size and destination, and prints the code that `move` needs. Pass the same `--to` to both commands if you choose a folder.

`move` copies every organization, checks each copy and then switches the checkout. If anything fails before the end, the checkout keeps using its own records. If the last check fails after the switch, the checkout returns to its own records, and the error names the copy so that you can check it for new records. The move refuses to start when:

- a managed run is unfinished, or an unfinished session was written in the last hour. A Claude Code session blocks the move for an hour after its last activity, even if it ended. Older unfinished sessions move with the rest and are counted under `idle_sessions`
- the records contain a link or a hard link
- an organization's project folder is inside the records
- the new location already has files, or not enough space

It also stops if records change during the copy. `changed_in_original` lists files that a program still wrote to the original during the switch, and `status` checks again. The records folder does not have those changes, so compare them yourself. Start the dashboard again after the move, and check that the history looks right.

Edit history names the folder it was recorded in, so the move updates those rows. `edit_records_from_elsewhere` counts rows that named another folder already. They are kept and do not count as evidence for this checkout.

## Remove the original

The original files stay in the checkout and are ignored. When you are satisfied with the new location, remove them:

```text
python -B -m pipeline.records_move remove-original --repo /path/to/checkout
python -B -m pipeline.records_move remove-original --repo /path/to/checkout --confirm <code>
```

The first command only shows how many files would go, and how many of those are no longer in the records folder because they were removed or renamed after the move. **The second deletes them permanently.** It refuses if any original file was changed or added after the move. It also refuses if an organization's records are gone from the new location, or if a file there looks damaged: for example, a log no longer starts with the original's lines, a file is empty, or a database has lost most of a table. This cannot find every kind of damage, so keep a backup. Files that Git tracks stay.

To go back to the original instead, stop the same programs as for the move and delete `.records-location.json` from the checkout. Records written after the move stay in the records folder.

## Keep the setting

`.records-location.json` tells the checkout where its records are. `git clean -x` deletes it, and so does plain `git clean` on a branch from before this feature. Such a branch also ignores the setting. The checkout then uses its own `data/` again, which can look like an empty history. The records are still safe in the records folder. `status` shows `not_in_use` if they are in the default place. Run `use` with that folder to connect them again. If the checkout has records of its own by then, back them up and set them aside first.

## Use the records from another checkout

```text
python -B -m pipeline.records_move use --repo /path/to/other-checkout --to /path/to/records
```

Each checkout opts in separately. The command refuses a checkout that has records of its own, because they would be hidden. Set each organization's project to an absolute path first. A relative path starts from the checkout, so two checkouts could work on different projects.

Update RealityRode in every checkout that uses the records before you [share a sample](showcase.md#share-a-sample-that-runs) from any of them. Older versions can't read a list of previews that has a sample in it, so they show no previews until you update them. Nothing is lost. Don't delete the previews folder because of the error they show.

## If the folder is missing

The harness and dashboard stop with an error if the records folder is missing, such as when a drive is disconnected. They never start an empty history in its place. Reconnect the drive if you can. If the folder is lost, restore from backups:

1. Stop the dashboard and agent apps, and delete `.records-location.json` from each checkout that used the folder.
2. [Restore](record-backups.md#restore) each named organization to `orgs/<id>` in one checkout. Set aside an original that is still there first.
3. Restore the default organization to a separate folder, and copy its `data/` into the checkout.
4. Preview and move again.

If a move is killed, `preview` lists the copy it left under `unfinished_copies`. The checkout still uses its own records, so you can delete that folder. Never delete the records folder itself because of a message from `preview`. It can hold the only history. A named organization needs a new backup folder after a move, because its records come from a new place.
