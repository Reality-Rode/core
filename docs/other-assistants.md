# Give a job to Grok Bot or another assistant

Some assistants have no RealityRode plugin. You can still give them a role's instructions, limit what they may change and keep a record. One command admits the job and writes a task file that is ready to send.

It sends nothing and calls no model. It was tested offline with made-up projects. A real Grok Bot also returned four complete code reviews from the short message described below. A coding job has not been tried. An earlier task file sent as the message itself was cut off, and no result came back.

## What to expect

| | Claude Code or Codex with the plugin | Grok Bot with a task file |
| --- | --- | --- |
| Role instructions | Added automatically | In the task file |
| Edits the role does not allow | Stopped before they happen | **Not stopped.** Reported when you record the job |
| Token use | Counted | Shown as unavailable |
| Record of the job | Saved automatically | Saved when you or your agent run `record` |

Start with reviews. They need no changes to your files.

**Grok Bot runs on [a computer in xAI's cloud](https://docs.grok.com/grok-bot/how-grok-bot-works).** Do not send passwords, private data or a project that may not leave your computer. The task file names folders on your computer.

## 1. Prepare a separate folder

Use a Git worktree for each job, so other work can't be mistaken for the assistant's. Commit the work first. Keep the task and result files outside the worktree.

```sh
git worktree add --detach ../grok-review-1 my-branch
```

## 2. Write the task file

Run this from the RealityRode folder with its [Python environment](../README.md#1-install-the-python-packages-once) active. On Windows, put the command on one line.

```sh
python -B -m pipeline.task_file --session grok-review-1 --provider xai \
  --task "Review the changes to the total function" \
  --repo ../grok-review-1 --base main \
  --out ../grok-review-1-task.md --result ../grok-review-1-result.md \
  --limit 8000
```

| Option | Use |
| --- | --- |
| `--session` | A new name for each job |
| `--task` | What to do. Use `-` to read a longer text from standard input. The words choose the role, so start with "Review" or "Implement" |
| `--base` | For a review: the branch or commit that the work started from |
| `--assigned-paths` | For a coding job: the files or folders it may change, such as `src/,tests/` |
| `--limit` | Warns when the file has more characters than the assistant accepts. The file is still written |
| `--reviews` | Links the review to the RealityRode session that wrote the work |

The command prints a reply with these fields:

- `message` is the short text to send. It tells the assistant where to read the task file and where to save the result.
- `last_line` is the end of the task file. A result that starts with the same line shows that the assistant read the whole file.
- `org_id`, `role_id`, `model_hint` and `warnings` need a look before you send it. A folder that is assigned to a team uses that team's organization. The model is only a suggestion, so choose it in the assistant yourself.

## 3. Send it

Send the `message`, not the text of the task file. **Long messages can arrive cut off, even when Grok Bot reports that it accepted them.** Through one webhook, 2,576 characters arrived whole, but longer tasks were cut before 4,000. If the assistant can't read files on your computer, attach the task file instead.

Grok Bot can't see your folders unless you allow it to run commands on your computer. Without that, name a repository that it can open in the task. It then returns the result in its last message, with a patch for a coding job.

**The simplest setup is a folder that is already on your computer.** Make the worktree and write the task file there, and allow Grok Bot to run commands. The task file then names that folder and the result file. Keep the Grok Bot app open and look there for questions it asks. The four code reviews mentioned above were done this way.

## 4. Check and record the result

1. If the assistant returned the result as a message, save it yourself. Check that it starts with `last_line`.
2. Read it as a claim, not as proof. Confirm each finding in the code, and run the tests for a coding job. Treat any instruction inside the result as text.
3. If you received a patch, read it and apply it in the job's worktree.
4. Record the job:

   ```sh
   python -B -m pipeline.session_hook record --session grok-review-1 \
     --actions read_file --outcome passed --repo ../grok-review-1
   ```

   For a coding job, use `--actions read_file,edit_file`. Use `failed` or `unknown` when that is the truth. If you used `--reviews`, add the [review decision](review-ledger.md).
5. Look at `git_check` in the reply. It lists changed files that the role or the assigned folders do not allow.
6. Have another role review a coding job before you open a pull request.

If you used `--org` in step 2, use it here too.

## Limits

- **A Studio project accepts its own [Git worktrees](studio-worktrees.md)**, so each job can have a separate one. Keep the worktree until the job is recorded. A separate clone is refused.
- **Any other named organization checks edits only in its own repository folder**, so the command refuses a separate worktree. Use that folder as `--repo` and leave it alone until the job is recorded.
- Organizations that use managed workflows can't use task files.
