# Move organizations, teams, workflows, roles and policies with Studio

Use a pack to copy a setup between organizations. The recipient owns an independent copy. Changes made after export stay in the source organization.

## Export

1. On the local desktop, choose the source organization and **All teams → Studio**.
2. To copy the organization, open **Workflows**, **Roles** or **Policies** and select **Export organization pack**. For a workflow or an entire team, open **Workflows**. Find the workflow or the team in the teams section and select **Export pack**. For a single role or policy use **Roles** or **Policies**.
3. Expand the rows to review the exact text. Confirm that you have permission to share it, including project details embedded in the instructions. Download the `.rrpack.json` file.

| Selection | Contents |
| --- | --- |
| Organization | All registered portable teams and active workflows, roles and policies, including standalone definitions. Shared dependencies and required procedures appear once. |
| Team | The team name, membership mode, workflows, roster and dependencies. Fixed rosters include roles without steps. Derived rosters use the current workflow participants. |
| Workflow | Legacy or managed workflow, step roles, explicit watchdog and rework references, workflow and step policies, and role dependencies. |
| Role | Instructions, output requirements, restrictions, model preferences and required definitions. |
| Policy | The selected policy and its declared prerequisites. |

Shared dependencies appear once. Workflow and team packs include portable policies selected by the roles’ allowed tags. Destination access rules still determine which optional guidance a run can use. A new tag match can affect other roles in the receiving organization. Check the warnings during review. Required procedure notes travel with the instructions. Approved role feedback uses portable policy IDs. Pending proposals and chat history stay behind.

## Import

An organization pack merges into the selected organization. To start with a separate copy, create the destination organization first. Studio keeps its identity, owner, existing definitions and default workflow. It adds imported roles to the active roster and preserves team membership and workflow assignments. A repeated import reuses matching definitions.

1. Switch to the receiving organization and choose **All teams → Studio → Workflows**. **Import pack** is also available under **Roles** and **Policies**.
2. Choose the file and select **Preview import**. Check the destination organization, IDs, warnings and instructions. Managed workflows can include relative paths that become worker permissions. Review the step and worker paths and approve them for the receiving project, or close the drawer to cancel.
3. Select **Apply import**. A stale preview requires a new review. If a write fails, Studio rolls back the new definitions and restores the previous roster and role activation list. After an interruption, reopen the pack to trigger recovery.
4. Check the imported team under **Teams and workflows**. For a standalone workflow, assign it to the intended team. Configure local access, repository bindings and permissions before running it.

| Preview | Effect |
| --- | --- |
| Create | Add the new item. |
| Reuse existing | Keep the matching local item. |
| Rename | Create a separate copy and update structured references throughout the pack. Review ID mentions in prose yourself. |

For example, a prop art team might have a modeling workflow and a separate review workflow. If the destination has its own scale policy, Studio preserves it and points both imported roles at the renamed policy. Try a low-poly crate brief and check the scale, pivot and review output. Importing a team does not start a run.

A rollback covers an import that failed or was interrupted. A completed import has no undo. To try a pack first, import it into a new organization.

## Rehearse a transfer with another owner

Use this before relying on a pack between two studios. It needs two owners, each with their own installation, and synthetic content.

1. The sender exports the organization or team and reads every row. Look for local paths, credentials, private examples and run notes in the text. Examples added under **Owner preferences** travel with a role or policy.
2. The recipient previews the pack in a new organization, checks the IDs, warnings and path permissions, then closes it. Nothing should have changed. Preview again and apply.
3. Each owner records how the pack behaves on their own installation and sends the other only that output.

```powershell
python -B -m pipeline.pack_rehearsal record --org studio-sandbox --pack .\studio.rrpack.json > recipient.json
python -B -m pipeline.pack_rehearsal compare --sender .\sender.json --recipient .\recipient.json
```

The record lists the pack's own IDs, the policies each role receives, its restrictions, and each workflow's roles, checks and policies. It counts guidance from the local library without naming it, and shows `local` in place of any local ID. `matches` is true when every item is installed and behaves the same. `differences` names what to review. For example, `local_guidance` on a role means that one owner's own policies also reach it, and `local_hook` on a workflow means that a completion hook runs for only one of them. Definition text is not compared, because a changed copy counts as not installed.

4. Try a pack with a changed `schema_version`, an import closed at the path approval, and an ID the recipient lists in `data/pack-exclusions.txt`. Each should leave the recipient's files as they were.
5. Both owners write down whether the imported team did what they expected, and what they had to change.

## Local safeguards

- Protected policies are requirements resolved locally. For organization, workflow and team imports into an empty named library, Studio can supply missing built-in safeguards from the installed distribution. Their source appears in the preview. An unavailable or inconsistent mandatory pin blocks import.
- Project files, credential stores, execution grants, run history, completion hooks and default workflow selection stay local. Imported workflows may need a local rollout. Review any access already configured at the destination.
- Keep private definitions local by listing IDs in `data/pack-exclusions.txt` under the organization, one per line. The default library also respects local Git exclusions. If a required dependency is unavailable, export stops.
- Use only files from trusted sources. Sensitive-text checks cannot identify every private detail. Content digests check consistency and do not authenticate the author.
- Studio accepts UTF-8 JSON. Version 3 organization packs support up to 2 MiB and 512 items. Each definition must fit within 256 KiB. Studio checks that the combined team directory fits before approval. Version 1 role and policy packs and version 2 workflow and team packs retain the 256 KiB and 64-item limits.
