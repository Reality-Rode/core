# Shadowing in Studio

Shadowing is a short, optional conversation about a role or policy. It does not watch a screen, listen to calls or record activity. The owner can go straight to the editor. Workflow design belongs to [priority 11](../roadmap.md).

## Try it

Open Studio, choose Roles or Policies and start a new draft or edit an existing one. Select **Start shadowing**. Give a generic starter a short example. For an existing draft, try it without an example first.

| Draft or example | Decision worth asking about | What to learn |
| --- | --- | --- |
| Playtester reports visual bugs before a demo | A cosmetic glitch appears on the demo route. Send a clip to the release owner now or confirm playability and save it for triage? | When an interruption is worth it |
| Refund requests are allowed within 30 days with a receipt | The customer reports making contact on day 30. Support logged it on day 31. Check contact records or ask for a ruling while keeping the request open? | Which evidence matters before applying the cutoff |

Choose **Start on this device**. Select an answer, write your own or skip. Each scenario replaces the previous one. An answer points to a different area of uncertainty for the next scenario when available. Back lets you revisit a choice. **Review & finish** is available immediately. Review opens after three scenarios including skips, or sooner if the options run out. Try another only if it seems useful.

At review, check both the situation and the proposed action. Shorten, correct or remove either example. **Add to draft** inserts the retained pairs under `## Owner preferences` and clears the old preview. Only the editor changes. Undo restores the previous text before a subsequent edit or staging. Closing the conversation discards unadded answers. Preview the resulting diff, stage it, then use the usual proposal review and promotion or discard process. A promoted change requires another reviewed revision to reverse.

## How to choose useful questions

Start with work the owner recognizes. Change one fact that could make two competent people choose differently. Look for uncertain impact, exceptions, overlapping responsibility, missing evidence or deadline pressure. Offer two defensible actions within the existing limits. A question about replacing the approver with the agent would change authority and belongs in a separate review.

Local generation uses curated situations for common work such as playtesting, asset review, billing and shipping. It looks for topic and ambiguity cues in the example, the body and the target ID. It can build a cutoff case from a single explicit refund window. Unknown topics may get a general handoff question. A prepared batch contains up to five scenarios. The browser selects follow-ups from that batch and skips previously saved triggers that match after normalizing case and spacing. It does not infer the meaning of free-text answers.

**Start with Codex** is an explicit alternative when the organization has a configured, probed model. The local Studio service receives the draft, type, target ID and example. For Codex it removes frontmatter and the standard Owner preferences section, then sends the body, type, ID and example. Treat all remaining text as model input, including any examples copied elsewhere. Use synthetic or approved material. A local Codex connection can send data off device. A failed request leaves the choice of retrying locally to the owner.

Both paths check structure and reject malformed or duplicate suggestions and recognized sensitive patterns. These checks cannot prove semantic safety or completeness. The owner reviews the wording against the actual policy. The dialog keeps answers in memory and makes no follow-up model calls. Once added, examples become ordinary draft text subject to Studio's handling of proposals. They do not alter permission fields, start a workflow or enter automatic memory.

Shadowing accepts plain Markdown drafts up to 12,000 characters. Close code fences and remove HTML comments or blocks outside code examples first. Hidden headings can make the boundary between an example and the next section ambiguous.

## Evaluate before expanding

Run `python -B -m pytest -q packages/pipeline/tests/test_shadow_scenarios.py packages/pipeline/tests/test_shadow_interview.py` and, from dashboard with Node 22.20, `node --experimental-strip-types --test scripts/shadowing.test.mjs`. Default Evals shows four synthetic checks for topic, ambiguity, role versus policy and branching. These checks make no claim about owner satisfaction or live model quality.

For the Game Dev Studio pilot, have a director privately label unseen decisions before interviewing. Compare the original and revised roles on the same cases, blind to version. Include a similar case where the opposite choice is correct, such as a cosmetic glitch off the demo route versus one hiding a required button. Track owner agreement, unnecessary escalations and every permission or policy violation. Measure time to first useful preference, skips, early exits and rewritten answers with consent. Keep the interview optional. Shorten it if extra questions add effort without improving unseen decisions.

Any connection to [reviewed memory](game-dev-studio.md#save-a-reviewed-example) needs separate work. Keep examples scoped to the organization and revision. Require review before reusing a decision elsewhere.

## Test a revision on unseen decisions

An interview can fit the examples it asked about and still make other decisions worse. A replay compares the role or policy before and after the interview on decisions the interview never used. The commands call no model. A person makes the decisions, or a run the owner has approved separately.

1. **Freeze before the interview.** The owner writes 3 to 50 decisions with the choice they expect. Include at least one where the new rule should apply, one similar decision where it should not, and one with a conflict. The freeze seals them with the current definition and a digest of every other definition in the organization. It refuses a decision that repeats a curated interview question or a saved example.
2. **Interview, review and stage** the draft in Studio as usual. Keep the frozen decisions away from the person or model doing the interview.
3. **Give the worksheet to someone who has not seen the expectations.** It shows the two versions as A and B and leaves out which is newer. The wording can still give it away. They answer every decision under both versions with an option ID or `unsure`. Copy the `worksheet` value into the answers, so they count only for the text that was judged.
4. **Compare.** The report lists regressions, decisions where the rule reached too far, uncertainty, escalations the owner did not want and choices that were never allowed. `holds` is false after any regression, forbidden choice, remaining uncertainty or change to another definition, and empty when the text is still the frozen one. A true value covers only these decisions. The owner still decides whether to promote.
5. **Repeat after promotion** without `--proposal`. The revision ID must match the one reviewed.
6. **Restore if needed.** `stage-restore` stages the frozen text as a normal proposal, which the owner reviews and promotes. It refuses if the live definition changed after the revision named in `--revision`, and promotion refuses if it changed after staging, so a later edit is not lost. Roles attached to a policy proposal are listed under `other_changes`, and a restore leaves those attachments in place. `status` then reports `restored`, along with any other definition that changed.

```powershell
Get-Content -Raw .\decisions.json | python -B -m pipeline.shadow_replay freeze --org studio-sandbox --id demo-route --kind role --target role-qa-tester
python -B -m pipeline.shadow_replay worksheet --org studio-sandbox --id demo-route --proposal <proposal-id>
Get-Content -Raw .\answers.json | python -B -m pipeline.shadow_replay compare --org studio-sandbox --id demo-route --proposal <proposal-id>
python -B -m pipeline.shadow_replay stage-restore --org studio-sandbox --id demo-route --revision <live-revision>
python -B -m pipeline.shadow_replay status --org studio-sandbox --id demo-route
```

`decisions.json` is a list. Set `kind` to `applies`, `does-not-apply` or `conflict`. Mark an option `escalates` if it interrupts someone, and set `allowed` to false for a choice that breaks a permission or policy.

```json
[{
  "id": "locked-attic", "kind": "does-not-apply", "labeled_by": "studio director", "expected": "log",
  "situation": "A cosmetic seam shows on an attic wall that no player can reach this month.",
  "options": [
    {"id": "interrupt", "text": "Send the clip to the release owner now.", "escalates": true, "allowed": true},
    {"id": "log", "text": "Save the clip for the next triage.", "escalates": false, "allowed": true}
  ]
}]
```

`answers.json` has the form `{"worksheet": "<value>", "A": {"locked-attic": "log"}, "B": {"locked-attic": "unsure"}}` with every decision under both. Frozen decisions and reports stay in the organization's private data folder under `shadow-replays`. The seal shows accidental or later edits. It does not stop someone who can write to that folder.
