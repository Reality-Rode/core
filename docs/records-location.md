# Keep live records outside the checkout

By default, live records sit in the checkout under `data/` and `orgs/`. Git ignores them, and `git worktree remove` deletes them. You can keep them in a folder of your own instead. This is off until you turn it on for a checkout.

| Records | In the checkout | In the records folder |
| --- | --- | --- |
| Default organization | `data/` | `default/data/` |
| Named organizations, with their definitions | `orgs/<id>/` | `orgs/<id>/` |

The default organization's `knowledge/`, `evals/`, `traces/` and `research/` stay in the checkout. [Back up](record-backups.md) `traces/` and `research/` before you remove a worktree.

The records folder is `.reality-rode/records` in your user folder unless you pass `--to`. It can be on another drive, and its path can contain spaces. It must be outside every Git checkout. Choose a folder that only you can read.

## Move the records

[Back up every organization](record-backups.md) first. Stop the dashboard and finish active sessions and managed runs. Use the same Python environment as the harness.

```text
python -B -m pipeline.records_move preview --repo /path/to/checkout
python -B -m pipeline.records_move move --repo /path/to/checkout --confirm <code>
```

`preview` changes nothing. It lists the organizations, size and destination, and prints the code that `move` needs. Pass the same `--to` to both commands if you choose a folder.

`move` copies every organization, checks each copy and then switches the checkout. If anything fails before the end, the checkout keeps using its own records. The move refuses to start when:

- a managed run is unfinished, or an unfinished session was written in the last hour. Older unfinished sessions move with the rest and are counted under `idle_sessions`
- the records contain a link or a hard link
- an organization's project folder is inside the records
- the new location already has files, or not enough space

It also stops if records change during the copy. Start the dashboard again after the move, and check that the history looks right.

Edit history names the folder it was recorded in, so the move updates those rows. `edit_records_from_elsewhere` counts rows that named another folder already. They are kept and do not count as evidence for this checkout.

## Remove the original

The original files stay in the checkout and are ignored. When you are satisfied with the new location, remove them:

```text
python -B -m pipeline.records_move remove-original --repo /path/to/checkout
python -B -m pipeline.records_move remove-original --repo /path/to/checkout --confirm <code>
```

The first command only shows how many files would go. **The second deletes them permanently.** It refuses if any original file was changed or added after the move. Files that Git tracks stay.

To go back to the original instead, stop the dashboard and delete `.records-location.json` from the checkout. Records written after the move stay in the records folder.

## Use the records from another checkout

```text
python -B -m pipeline.records_move use --repo /path/to/other-checkout --to /path/to/records
```

Each checkout opts in separately. The command refuses a checkout that has records of its own, because they would be hidden.

## If the folder is missing

The harness and dashboard stop with an error if the records folder is missing, such as when a drive is disconnected. They never start an empty history in its place. Reconnect the drive or [restore a backup](record-backups.md#restore).

If a move is killed, `preview` lists the copy it left under `unfinished_copies`. The checkout still uses its own records, so you can delete that folder. A named organization needs a new backup folder after a move, because its records come from a new place.
