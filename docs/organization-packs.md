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

## Local safeguards

- Protected policies are requirements resolved locally. For organization, workflow and team imports into an empty named library, Studio can supply missing built-in safeguards from the installed distribution. Their source appears in the preview. An unavailable or inconsistent mandatory pin blocks import.
- Project files, credential stores, execution grants, run history, completion hooks and default workflow selection stay local. Imported workflows may need a local rollout. Review any access already configured at the destination.
- Keep private definitions local by listing IDs in `data/pack-exclusions.txt` under the organization, one per line. The default library also respects local Git exclusions. If a required dependency is unavailable, export stops.
- Use only files from trusted sources. Sensitive-text checks cannot identify every private detail. Content digests check consistency and do not authenticate the author.
- Studio accepts UTF-8 JSON. Version 3 organization packs support up to 2 MiB and 512 items. Each definition must fit within 256 KiB. Studio checks that the combined team directory fits before approval. Version 1 role and policy packs and version 2 workflow and team packs retain the 256 KiB and 64-item limits.
