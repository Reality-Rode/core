# Using methods

A method is a role's own recipe for one kind of job. A [Guide](guides.md) holds knowledge that a team shares, such as how skin weights work. A method says how this role does the job here, in what order, and what to check at each step.

A role can create and revise its own methods without approval. It cannot see or change another role's. Policies and the current assignment always outrank a method, and a method grants no permissions.

## Send a request

Admit the session as usual. From the same directory, with the same `--org` and `--repo`, send one JSON object on standard input.

```powershell
'{"action":"list"}' | python -B -m pipeline.session_hook method --session $session --request-json -
```

| Goal | Request |
| --- | --- |
| List this role's methods | `{"action":"list"}` |
| Open one, or an earlier revision | `{"action":"read","method_id":"character-build","revision":1}` |
| Choose one for this job | `{"action":"use","method_id":"character-build"}` |
| Save the result of a step | `{"action":"step","step_id":"face","result":"passed","evidence":"Renders/side.png"}` |
| Open a linked Guide section | `{"action":"guide","guide_id":"skin","revision":1,"section_id":"limits"}` |
| See revisions and the last 20 uses | `{"action":"history","method_id":"character-build"}` |

A step's result is `passed`, `failed` or `skipped`. A passed step needs evidence. The evidence is the agent's own statement, and the harness does not check it.

## Write a method

```json
{
  "action": "create",
  "method_id": "character-build",
  "method": {
    "title": "Realistic character build",
    "use_when": "Building a figure that will move",
    "avoid_when": "The figure is a static prop",
    "steps": [
      {
        "step_id": "face",
        "title": "Approve the face",
        "action": "Close the lids over the eyes, then render the head from the front and the side.",
        "check": "No gap shows between the lids and the eyes in either view",
        "evidence": "Both renders",
        "guides": [{"guide_id": "skin", "revision": 1, "section_id": "limits"}]
      }
    ],
    "traps": [{"text": "A front view hides gaps at the lids"}]
  }
}
```

A method has up to 12 steps. A role can own up to 20 methods. `avoid_when`, `guides` and `traps` are optional. Guide links need a team directory and stay on the exact revision named, even after the Guide is republished. A trap can include `review_request`, the ID of a review that returned this role's work. See [the review ledger](review-ledger.md). Keep credentials and details of a single job out of the text.

To change a method, send `revise` with the complete new `method`, the `expected_revision` you read and a `reason`. A revision must keep every existing `step_id`, because removing a step also removes its check. You can change, reorder and add steps. The harness cannot tell whether a reworded check is weaker, so every earlier wording stays in the history. A session that already chose the earlier revision stays on it until it sends `use` again.

## What a session sees and records

When a role has methods, its instructions gain a **Methods** section of at most 1,000 characters while it is choosing. After it chooses, the section shows the method in use and the next step. A role without methods sees no change.

Each recorded turn includes the method, its revision and the ID of that use. A choice made after a turn was recorded is not added to that turn. The reply to `record` lists steps that have no passed or skipped result. This is a reminder and does not change the outcome. A rework by the same session and role continues with the same choice. A session admitted again after it completed, or for a different task, starts without one.

Methods, uses and step results are kept in `<org data_dir>/methods.sqlite3` and are only ever added to. The file is private, is left out of Git and organization packs, and is included in [record backups](record-backups.md).

Managed runs and experiment sessions do not use methods yet. Methods have no score yet, and there is no Studio page for them.
