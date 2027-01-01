# Guided projects

## Create a team

From **Teams and workflows**, choose **New project with AI**. Give the project a name and describe the team you need. Select and check the Codex model in Default, then choose a parent folder for the new project. The planner receives the description. The folder path stays local.

Before creation, review each role's responsibilities, output, required policies, descriptive tags and allowed knowledge tags. Check the sender, recipient and message types for each channel. Regenerate the plan if these need to change. Creating the project initializes a new Git folder and installs its team, dedicated Python environment and startup instructions. Existing folders are never overwritten.

- A role's `tags` describe its work and contribute to role matching. Policy tags describe the topics covered.
- A role's `allowed_tags` can select optional knowledge within the existing team and policy scope. An empty list allows no optional matches. A required policy is always referenced by ID.
- Both workflows use the reviewed step order, role outputs and policy links. The host supplies the two mandatory safeguards. They cannot be replaced in a generated plan.

## Choose a workflow

Starting a chat in the configured project folder still selects the original **session workflow** automatically. It supports ordered handoffs. The directory assignment, dedicated Python environment and existing project instructions continue to work.

The **managed workflow** has the same ID with `-v2` appended. In **Teams and workflows**, choose **Workflow map** and **Communication** to see its permissions. Select the session workflow to see its handoff order. Explicit workflow and run links keep their original selection.

Only managed runs can use message permissions. An operator can assign an offline or live peer. Declaring a channel or assigning a peer makes no model request. Managed execution still requires local operator authorization and rollout for the organization. Creating or upgrading a team does not enable execution, start agents or change credentials. Each managed step checks for a nonempty artifact and allows three attempts. The wizard grants no filesystem write access or completion hooks.

A channel allows only the listed message types in the indicated direction. A reply requires a permitted reverse route and a matching live question. Other messages are denied. The host limits each direction to two messages per active attempt and each message to 4,096 bytes. A handoff gives no messaging rights.

## Upgrade an existing guided team

In the team's own organization, open **Teams and workflows** and choose **Review managed workflow upgrade**. Inspect the proposed tags and channels. Choose **Apply upgrade** to confirm. The original workflow ID, role and policy IDs, other teams, active role roster and project folder settings stay in place. Re-admit older chats to refresh their role instructions when prompted.

The upgrade runs locally without a model request. It fills missing tags using the role or policy ID, preserves existing tags and explicit allowed lists, and suggests optional topics from required policies that do not match other active notes. By default each receiving step can send questions and feedback to the preceding author, who can answer. A single-step workflow has no routes.

The upgrade applies only to the original local team in an active guided project. It skips starter teams and avoids overwriting existing managed workflows or custom definitions. If a reviewed file or change differs, refresh the preview. Finish any managed run using the affected roles or policies before applying the upgrade. The publisher checks the local scope, shared policies, workflow references and role instruction size, then updates team membership last. If publication fails during a write, it restores the previous files.

### Local customization

Run `python -B -m pipeline.team_setup --org <organization-id> upgrade-guided-project` from the RealityRode checkout with Studio's host interpreter and package paths. The dedicated chat interpreter cannot publish changes. The command reads one JSON request on stdin. First send a preview with the original team ID. For example, a project with a planner followed by a grower can use this request.

```json
{
  "action": "preview",
  "team_id": "garden",
  "settings": {
    "tags": {
      "role-grower": ["horticulture", "planting"],
      "policy-soil-test": ["soil", "ph"]
    },
    "allowed_tags": {"role-grower": ["soil"]},
    "channels": [
      {"from_step_id": "role-grower", "to_step_id": "role-planner", "kinds": ["question", "feedback"]},
      {"from_step_id": "role-planner", "to_step_id": "role-grower", "kinds": ["answer"]}
    ]
  }
}
```

The optional `settings` object only supplies missing metadata and a reviewed list of channels. Each channel uses the role IDs from the session workflow as step IDs. Omitting `channels` asks for the adjacent handoff suggestions. An explicit empty list grants no messaging. To publish, repeat the exact settings, change `action` to `apply` and include the `version` from the reviewed response. A subsequent preview reports `current`. Keep organization-specific settings and backups private.
