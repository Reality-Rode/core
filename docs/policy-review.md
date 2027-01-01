# Review and share policies

Open **Studio â†’ Policies** to see the roles that use each policy. **Bulk edit metadata** stages up to 25 separate proposals. Select the policies, change the fields that need attention, then open **Proposals** to review each diff. Staging leaves the live instructions unchanged. A warning identifies policies with no descriptive tags or no required roles.

## Names

Every new role and policy needs a `title` in its frontmatter. Staging refuses one without it, and `python -m pipeline.new_doc` takes it as `--title`. The dashboard shows this title wherever the role or policy appears. Definitions saved before this rule still work and can still be edited. Until you add a title, the dashboard makes a name from the ID, such as "Level Designer" for `role-level-designer`.

## Suggest a rule from chat

An admitted session can propose a lasting rule for an active role. Use the interpreter, working directory, organization and repository from admission. Send one JSON object through standard input.

```powershell
'{"role":"Reviewer","rule":"Include a minimal reproduction for each finding.","request_id":"review-001","title":"Reproducible findings","description":"Help maintainers verify reported problems.","tags":["review","reproduction"]}' |
  python -B -m pipeline.session_hook feedback --session example --org default --request-json -
```

Use an exact role ID or name. Use `self` for the admitted role. Keep the rule to one plain sentence of up to 600 characters. Reuse the request ID only when retrying the same submission. Keep private context and credentials out of the request. The optional title and description accept 120 and 320 characters respectively. Supply up to 20 unique lowercase tags of up to 48 letters, digits, underscores or hyphens each.

The receipt links to local Studio. An owner can change suggested fields with **Save metadata for review** and inspect the updated diff before approving. The instruction stays in the Markdown body. The title lives in YAML so duplicate detection can compare the rule directly. Opening a proposal or saving metadata never approves it. A rule sent without a title is named after its opening words, so give it a clearer one before approving.

## Assign or share a policy

When creating or editing a policy, select all the roles that require it. Approving the proposal updates the policy and adds it to those roles in one operation. Existing required assignments remain in place. If verification cannot inject the policy into a required role, promotion rolls back.

When chat feedback matches an approved rule from another role in the team, select **Stage shared assignment** to reuse the existing policy. This closes the duplicate draft and opens a separate proposal for the assignment. Review the role diff and approve it. Future revisions to the shared ID reach every assigned role. Existing duplicate policies and their histories remain separate.

## Revise an approved rule

Open the active policy in Studio and stage a new proposal. The original approval remains available. Review the current diff again if the definition, attached roles or draft has changed. Finish any affected managed run before approving a revision.

In a directory assigned to an external project team, Organization Manager can use `org-edit get`, `org-edit preview` and `org-edit stage` with the same session. Provide `kind` and `target_id` for reads. For preview and stage add the full `artifact_markdown`, an optional `summary` and optional `attach_roles` array of exact team role IDs for policies. Use `--session <id> --request-json -` and send the JSON on standard input. The manager may revise an existing owner-approved chat ID. Only the chat capture path can allocate a new one. The local Studio owner reviews and approves the revision.

## Approve proposals in order

Each staged proposal in an organization has a number. Policies come first, then the roles that use them, then the workflows that use those roles. Within each group, the oldest comes first. There is one exception: an edit to a live role goes before a policy that will be attached to it, because the older edit would otherwise take the policy off again. A reviewed change to a policy goes before a change to a role that uses it, because it is tied to that exact role. Studio, bulk approval and phone approval show the same numbers. They are worked out again whenever a proposal is staged, edited, approved or discarded.

- **A proposal can wait for another.** You can stage a role that requires a proposed policy, or a workflow that uses a proposed role. It can't be approved until what it needs is live. Proposals that don't need each other can be approved in any order. In a team's own view, a new workflow can only use the team's live roles, so use **All teams** for a workflow with a proposed role.
- **Something can be missing.** If you discard a proposal that another one needs, the other one names what is missing and stays blocked until you stage it again or remove the reference.
- **You can move a proposal.** Use the arrows in the list. A proposal can't go ahead of one it needs.
- **A new policy for a new role:** add the policy to the role's `required_ids`. A policy can only be attached to a role that is already live.

On the command line, `pipeline.authoring list` shows each staged proposal's `order`.

## When the live version changed first

A proposal holds the whole document, so approving it replaces the live one. If the live document changed after the proposal was staged, Studio shows a warning and the new difference, and names each required policy that the role would lose. Bulk and phone approval hold the proposal back. Open it in Studio and read the difference before you approve it.

On the command line, `pipeline.authoring promote` refuses such a proposal. Read `get --id <id> --preview`, then pass its `review_revision` as `promote --id <id> --revision <revision>`.

## How selection works

* A roleâ€™s `required_ids` and workflow requirements supply mandatory policies.
* `tags` describe policies for catalog search. New policies default to `injection_tags: []`. A separately configured `injection_tags` list may make a policy eligible for optional guidance when it overlaps a roleâ€™s `allowed_tags`. Organization and team restrictions still apply.
* Chat policies without `injection_tags` use only their explicit assignments. Older non-chat policies without this field retain their previous optional eligibility. When descriptive tags change through Studio, the previous eligibility is recorded separately. Notes and procedures retain their existing tag behavior.

## Upgrading an existing installation

Finish active managed runs before installing this version. A managed run checks the exact knowledge snapshot it started with. The new prompt format omits descriptive policy fields, so an older run can refuse to resume after an upgrade. An open session keeps the instructions it started with.

No policy migration is required. The original approval record stays with each policy. Once installed, editing titles, descriptions or descriptive tags through Studio leaves the policy text sent to agents unchanged.

## Local review authority

Studio trusts the local host operator. Keep the desktop on loopback. Project sessions can submit drafts, and the Studio host checks the current organization, review revision and affected role definitions before approval. Use a separate OS account or sandbox for untrusted clients that would otherwise have the operator’s local access.
