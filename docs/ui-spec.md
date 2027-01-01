# Dashboard UI reference

This page records the current dashboard behavior and separates it from proposed product work. The [roadmap](./roadmap.md) is the canonical execution order. Metric names and denominators are defined in the [metrics framework](./metrics.md).

## Implemented routes

The app selects data under `/o/<org-id>`. This route is a view selector, not an access control. Keep private exports off public hosts. A selector in the top bar switches organizations while retaining the current route. The current [routes](../dashboard/src/App.tsx) include the following views.

| Page | Route | Question it answers |
| --- | --- | --- |
| Overview | `/` | What was independently verified? Which runs failed and how much work needed a retry? |
| Projects | `/projects` | What is each project working on and which features need attention? |
| Teams and workflows | `/workflow` | Who can communicate, which step is active and what can unblock it? |
| Activity history | `/traces` and `/traces/:id` | What happened in this session or check? |
| Roles and rules | `/agents` and `/agents/:id` | Which responsibilities, rules and system components were involved? |
| Quality checks | `/evals` | What was tested and why did this result pass or fail? |
| Score analysis | `/correlation` | How do scores relate to recorded checks and independently observed effects? |
| Cost and efficiency | `/economics` | How many runs finished, how often were retries needed and what prices are available? |
| Changes tested | `/experiments` | What changes have been tried and what evidence is available? |
| Instructions and policies | `/knowledge` | Which documents guide the organization and which updates are proposed? |
| Studio | `/studio` | What would a proposed edit change? |
| Data and settings | `/settings` | Which folders select this team for new chats? How do I show technical details? How do I [use the dashboard on a phone](./phone-approvals.md)? |

The interface loads JSON or JSONL snapshots from the selected organization data directory. Workflow, experiment and authoring views also call Vite development-server endpoints. Missing data is shown as unavailable or empty according to the view. The dashboard does not infer that an absent record is a failed run.

## Projects and features

**Projects** shows one section per Git repository, with linked worktrees counted as the same project. Separate clones are separate projects. Work from a removed worktree rejoins its project only when that project is the organization's own repository (its target repository, or the RealityRode checkout when none is set) and the recorded commit is there. Otherwise it is listed as a project named after the old folder. It covers all teams in the selected organization; the **Team** selector does not filter it. Projects with a feature that needs you come first, then those needing attention, then the most recently active. Search by name or filter by status. Opening a feature or a project's **Unsorted** list changes the address, so reload, Back and saved links work.

| Status | Rule |
| --- | --- |
| Needs you | Something in the feature is on the **Needs you** list. |
| Needs attention | The last check failed, or a reviewer sent work back after the last passing check. |
| Active | Work was recorded in the last 15 minutes. |
| Quiet | Neither of the above. The page shows for how long. |
| Done | You marked it done. It stays done, and the page says when something in it is waiting for you or when new activity was recorded afterward. |

You can move a session to any feature. Your choice takes priority over the feature named when the session started. Otherwise, the board groups work by workflow run ID or Git branch. Chats on the same branch of one repository stay together with their agents and later tasks. This does not apply to shared branches, such as `main`, `develop` or a release branch. A page or link that names a chat's earlier feature opens the branch's feature. If you already made a choice about a run's own feature, such as a name, a merge or marking it done, the run stays there. Everything else is listed under **Unsorted** for its project. A feature shows its status, working role, last check, recent sessions and runs, and estimated cost, tokens and recording coverage. The role table shows sessions, tokens and estimated cost. Missing measurements read **Not recorded**.

On the local dashboard, **Cost and efficiency** sorts **Cost by feature** by estimated cost, tokens, sessions or last activity. Expand a feature for roles and a link to Projects. Each usage record counts once. Work across features or partly outside them appears under **Shared with other work**, outside feature totals. Remaining work appears under **Not in a feature**. Estimates use public prices. **At least** gives the known subtotal when some prices are missing. **Price unavailable** means there is no priced amount to show. **Recent work** groups entries by feature unless you choose single sessions.

**Activity history** opens in **Features** when the board is available. Expand a feature to see sessions with recorded activity. If fewer sessions appear than on the board, the heading shows how many have activity or match the filters. The address keeps the feature filter. Without the board, Activity history and Recent work keep their existing views.

A chat is called by its title, or else by the short name the assistant gives the task. The title is the one you gave it in Claude Code or Grok Build. Without either, it shows as, for example, "Claude Code chat (reviewer)". A feature takes its name from its first session with a real name, or else from its branch: `feat/login-page` shows as "Login page". Your own name for a feature always comes first. Titles, short names and branch names are saved in `chat-names` inside the organization's data folder. RealityRode never takes a name from your messages. This is why it leaves out the titles that Grok Build writes itself, and all titles in OpenCode and Codex: an app's own title can repeat the first message, and these two don't say who wrote it. A title in which RealityRode recognizes a password, key or file path is not saved.

On the local dashboard you can rename projects and features, mark a feature done, merge features, undo a merge, and move selected work to another feature, a new feature or back to Unsorted. Copies open to the network and static exports cannot show this page. Your choices are saved in `project-board/board.json` inside the organization's data folder. Session and run records are never changed. Names can't contain passwords, keys or file paths. A name typed into the file by hand that breaks this rule is ignored. Items you move into a feature do not change its default name or its project while it has work of its own. If someone else changed the board first, the change is refused and the board reloads so you can try again. While a change is saving, the other change buttons are disabled, and a refused change keeps what you typed. If an open feature is missing from one check, the page keeps it and only reports it gone after a second check. Projects with the same name are numbered, for example "example-game (2)".

While the page is visible it checks for changes every five seconds. A hidden tab does not ask. A first read that takes longer than a few seconds shows how many records have been read and continues until the whole board can be shown.

### Images, video and samples

A feature and a project's **Unsorted** list show the images and video that agents made there, and the samples they shared. A sample is a small web page with its own files, such as a playable prototype. **Shared by agents** lists what an agent chose to show, with its caption. **Latest files** lists image and video files that were picked up from recorded changes, 12 at first. Pinned items come first, then the newest. A feature with a picture also shows a small one on the board. Samples have an icon instead of a picture and are never picked up on their own. [The showcase guide](./showcase.md) explains how to share a file and what is picked up.

Open a card to see the full image or play the video. Video is loaded only when you play it. When a file changed, choose an earlier version or compare one with the version before it. If there is no saved copy, the page says why: it was too large, there was no space left, or the copy is missing.

On the local dashboard you can also:

- **Pin** an item to keep it first and keep its saved copies.
- **Remove** an item with all its saved versions. The file in the project stays.
- **Stop picking up files** from the folder of a picked up file, including the folders inside it. This applies to all projects in the organization. Excluded folders are listed under the section, each with a button that starts it again.

#### Running a sample

Opening a sample's card loads nothing from it. **Run** starts it inside the dialog and **Stop** ends it. Stop and Close stay at the top while you scroll. A sample also stops when you close the dialog, choose another version, remove the item, leave the page or run a sample in another tab. Only one sample runs at a time. New activity on the board does not restart it. Samples can't be compared side by side.

A sample can't see the dashboard or your records, and can't load files from the internet. Run only samples you trust. Samples run on a server of their own, on this computer only, which starts with the first Run and closes with the dashboard. Each run gets a new random address that ends with it. The dashboard's own address never serves a sample's files. Current versions of Chrome and Edge also keep a sample from opening windows, saving downloads, covering the screen and using the camera, the microphone or the clipboard. A Ctrl, Shift or middle click on a link can still open an empty error tab. Other browsers leave more gaps.

Some limits remain, and most depend on the browser. [Known limits](./showcase.md#known-limits) has the details:

- In Firefox and older Chromium-based browsers, a sample can still contact other computers, for example with WebRTC. Current versions of Chrome and Edge block this.
- In Safari and current versions of Firefox, a sample can send the dashboard page back in its history. That ends the sample. Open the Projects page again.
- A sample can take the keyboard focus. Click Stop or Close before you type, because clicking outside the sample may not be enough.
- A sample that never finishes its work can freeze the dashboard's tab in Safari and in older browsers. Close the tab if that happens. In current versions of Chrome, Edge and Firefox the dashboard stays usable.

Run needs the dashboard at `localhost` or `127.0.0.1`. There is no Run in copies open to the network, on a phone or in exports.

Samples also run when the records are [kept outside the checkout](./records-location.md). If the records move while a sample runs, that run ends. If the records folder is missing or its setting is damaged, the page says so, and saved previews are not read from the original in the checkout.

New files are picked up about every five seconds while the board is open, and never hold up the board or a save. Saved copies are served only to a browser on the same computer, only by the hash of a listed file and never to another site. The whole Projects page answers only a browser on the same computer and is off when the dashboard is open to the network. It then says that it needs the local dashboard. Previews are not part of exports or builds, and saving them does not refresh other pages.

### Needs you

**Needs you** lists what is waiting for the owner in the selected organization, longest wait first.

| Item | Listed when | Clears when |
| --- | --- | --- |
| Watchdog stop | A session in the organization's own data folder must compact or reset. Warnings are not listed. | The stop is acknowledged, the session ends or is closed, or the stop is dismissed in the shield. |
| Managed run | An active run is paused, its workflow or permissions changed, an assignment expired or a delivery needs checking. A run whose worker still has time is not listed. | The run is resumed or cancelled, or the cause is resolved. |
| Proposal | It is staged for review. | It is promoted or discarded. |
| Chat | It shows a permission prompt or a form, asks a question or shows a plan to approve. | You answer, send a message or close the chat, or its session goes on or ends. |

The wait is counted from the recorded time of the stop, the pause, the expired deadline or the first staging. Without such a record the wait time is shown as not recorded, and the item comes last. Changed files show on the next check. Expired assignments and changed workflows show within 30 seconds. If stops, runs, proposals or chats can't all be read, the reply names that part and still lists everything it could read. That includes a stopped session whose record is damaged and an active run whose record doesn't match the organization's repository. If the saved board file can't be read, items are listed without a feature. Reading the list changes no record and needs no operator credential.

**May be waiting** is a separate list below it. It shows chats whose last reply ended without the task being finished in the last 24 hours, and chats that asked for something between one and seven days ago. Nobody can tell whether these still need you, so they are not counted and don't change a feature's status. It shows the newest 20 and the total.

Only chats that use the plugin for [Claude Code](claude-code.md), [Codex](codex.md), [OpenCode](opencode.md) or [Grok Build](grok-build.md) are detected. A session admitted by hand appears if its agent runs `python -m pipeline.chat_signals waiting --session <id>`, and leaves the list with `done` in place of `waiting`. Some limits:

- In Claude Code a permission prompt shows after about six seconds, because it is reported only then.
- In Codex and OpenCode, RealityRode's own question about a call is a normal reply that asks you to send `allow` and a code. Such a chat is listed under **May be waiting**.
- After you deny a prompt in Claude Code, the chat stays listed until you send it a message. In Codex it stays listed until the reply ends.
- In Claude Code, Codex and Grok Build several calls can run at once. If one ends while another still asks you something, the chat can leave the list too early.
- If Claude Code or Codex closes without ending the chat, the chat stays listed as described above. OpenCode and Grok Build take it off the list when they close normally.

A waiting chat is one small file in `waiting` inside the organization's data folder. It holds the session ID, the app, the kind of wait and the time, and nothing that was said. It is not part of exports, organization packs or [record backups](record-backups.md). The names in `chat-names` are part of record backups on your computer, but not of exports or packs.

Open the list from the top of **Projects** or at `/projects?view=needs`. It covers all teams. Each item says what is waiting, why, for how long and which feature it belongs to, with one link to where you act. A chat has no link, because a browser can't open it. Answer it in its app. A stop opens Studio with the Watchdog shield open (`/studio?watchdog=open`) and shows the session name to look for. A run opens on **Teams and workflows**. A proposal opens in Studio. Stops dismissed in the shield are hidden in that browser, both here and in feature statuses. The menu shows the count beside **Projects**. It checks every five seconds on the Projects page and at most every 30 seconds elsewhere, except during a first read, which it continues straight away, only while the page is visible. During a long first read the list shows the same progress as the board. If part of the list can't be checked, the page says so and never says that nothing is waiting. A copy without this service says it can't check.

## Organization and workflow maps

An organization contains teams. A team groups workflows. Workflow steps assign roles, and each role brings its own policies. Steps may also require additional policies. Use **Organization** in the header to change the workspace and **Team** to change the map, visible roles, policies, workflow definitions and matching run history. **All teams** shows the organization's catalog. Runs without a team assignment appear under **All teams**. Proposals stay organization-wide.

On the local desktop, open **New organization** from Default. Choose **Start from scratch** for an empty catalog with no team or default workflow. Choose **New team** to start with just a name and ID. Leave workflows unchecked for an empty team, or select workflows to include their participants. An empty team needs a workflow before it can run one. Starting from Engineering or Game Dev Studio installs a named team. With a local Git checkout, either starter also sets up [project instructions and routing](#set-up-project-instructions). Game Dev Studio requires a checkout and an initial commit before session admission.

In **Studio → Roles**, look above **Active roles** for [Organization Manager](organization-manager.md). The built-in role stays visible across teams even when the roster is empty. Select **Draft with Agent**, choose what to draft and review the result before staging it. The read-only view has no drafting action. See [AI connections](studio-connections.md) for Codex, Gemini and Claude options. Mock drafting works offline for supported drafts.

Use the [Watchdog shield](studio-watchdog.md) to filter warnings and stops. **Dismiss all** includes alerts hidden by filters in the selected scope. Check the count first. **Undo dismiss all** restores the most recent batch. Dismissing an alert does not resume a stopped run. For a staged proposal, **Managed runs blocking promotion** lists confirmed dependencies. Open sessions keep their current version and are only counted. **Refresh blockers** retries the lookup when the check fails. See the [session and managed run recovery instructions](managed-run-recovery.md).

On **Team**, arrows connect each role to the next recipient of work. Select a role for responsibilities, output, shared policies and restrictions. Supporting roles sit outside the handoff sequence. **Workflow map → Handoffs** shows the linear route, rework destinations and step details. **Run history** shows recorded attempts and accepts existing session and run links.

**Workflow map → Communication** shows configured message permissions between steps. Each arrowhead represents a permitted direction for the selected message type. Expand the view with **Show matrix** for larger teams. Rows send to columns. Selecting a row filters the connections and shows limits in each direction. A managed definition with no grants denies all messages. Older definitions without a communication map show permissions as unavailable. Handoffs and rework never imply message grants. Runtime checks still apply to each message.

On Default, select a starter in the team menu to explore a read-only example. Engineering previews **Feature Delivery V2** with two-way routes from the implementer to the tester and reviewer. Installed catalogs show a single Feature Delivery choice. Fresh Engineering organizations use the runnable unversioned default until managed delivery is explicitly adopted. Managed execution still requires local rollout and operator authorization. Version-specific links and recorded runs keep their IDs. These previews leave the organization and its history unchanged. Named organizations and custom exports use their own knowledge only. Older snapshots without maps still show run history.

The Game Dev Studio preview opens **Game Delivery Collaborative**. The seven roles share 21 two-way connections. Select QA Tester to isolate its six connections, inspect per-direction limits or use **Show matrix** to see all 42 permissions. Each role may ask questions, answer open questions and send feedback. Messaging leaves task ownership, independent reviews and the director's final decision unchanged. **Handoffs** shows the delivery order.

The [collaborative example](../templates/game-dev-studio/previews/game-delivery-collaborative.md) is available only in the preview. Studio installations use **Game Delivery** with rework to the producer. An offline rehearsal of the example passes with synthetic work: its seven roles exchange messages, the three reviews need their own evidence, and a rejected step is redone before completion. It stays a preview because only offline peers can be assigned to answer messages. A live run also needs peers from a real provider.

### Following a run

On **Team** or **Workflow map**, choose a **Run overlay** to follow work in the selected organization. Search large lists by run ID, session ID or status. **Run history** opens the selected record. **View on map** returns to the matching definition. Share the map URL to preserve the selection. Template previews never show real runs.

The selection follows the current step. Choose a different step to inspect it while the run advances, then use **Follow current step** to catch up. **Definition only** clears the overlay. The dashboard fetches the workflow snapshot every ten seconds while the selected map is visible. **Refresh** checks immediately. The snapshot time reflects the export, which may be older than the last check. A failed refresh keeps the last available view and displays a warning.

Managed runs show accepted work, pending checks, revisions, attempts and reasons for a pause. **Communication** counts recorded messages by direction and type, separately from current permissions. Zero means the run recorded no such messages. Missing history supplies no counts. A separate list shows recorded traffic without a current grant. The export excludes message content. Legacy sessions record a position and completion flag. Their surrounding steps come from the current definition, so the overlay leaves individual outcomes blank.

Managed runs must match the workflow ID and ordered step IDs and roles. For an active legacy session, the recorded role must match the recorded index in the current workflow. This cannot establish that the original workflow was identical. Missing or incompatible records leave the definition visible without progress. The overlay cannot start, resume or modify a run.

In local **Run history**, **Open sessions** lets the owner review direct sessions for the selected organization, team and workflow. **Cancel session** requires confirmation and a current session record. Cancellation preserves history and appears as a cancelled outcome. **Manage workflow runs** covers managed runs and requires operator authorization for cancellation.

### Editing role tags

In the local **Studio → Roles** tab, search by role name, ID or tag. Choose **Edit** or **New role**. Under **Role tags**, type part of a label and tap a suggestion, or use the arrow keys and Enter. Choose **Add** to create a label. Escape closes the list. A tag can appear only once on a role, regardless of case.

Use the remove button on a chip or **Clear tags** to leave the role with no tags. **Cancel tag changes** restores the source from before the chip edits. Editing the Markdown directly starts a new set of edits. Preview the diff and choose **Stage Proposal** to save it for review. If an active run or session depends on this role, choose **Keep draft** and return to **Organization proposals** after it finishes. Promotion updates search and suggestions in the current organization.

The advanced editor stores these labels in `studio_tags`. A role without that field starts with the distinct labels from its existing `tags`. Clearing the chips writes `studio_tags: []` so the old labels stay cleared on reload. Runtime prompts omit the Studio labels. Routing inputs (`tags` and `routing_keywords`), eligible knowledge (`allowed_tags`), required policies and permissions stay unchanged.

### Editing a workflow

In **Studio → Workflows → New workflow**, enter a unique **Target ID** and select an execution mode. The ID does not determine the mode. For example, a name ending in `-local` can still refer to a managed workflow.

- Choose **Local session** for a chat or CLI in an assigned project folder. Select **Edit visually → Add role**, choose an active role for each step and arrange the handoffs in order. Roles can repeat. Checks and communication are manual. Studio generates the role list and document metadata.
- Choose **Managed workflow** for controller-enforced steps, checks, message permissions and retry limits. Starting a run requires an authorized operator and an enabled rollout. Each handoff needs a role, an output contract and a positive attempt limit. Studio supplies the step IDs, empty lists where allowed, retry defaults and a completion rule.

To change a definition, open it in Studio and choose **Edit visually**. Changes apply across the organization and leave existing runs alone. Keep Game Delivery’s seven steps in order. Use a separate ID for custom routes or to create a local equivalent of a managed workflow. After promotion, assign the workflow to the intended team in **Team directories** before starting a session in that team’s folder.

Managed workflows have three additional controls.

- **Handoffs** selects a step by ID. Choose an active role, set its output, attempts and paths, or change its policies and checks. You can add, reorder and remove steps in custom workflows. Remove a step’s incoming and outgoing message permissions before deleting it. Managed Feature Delivery keeps its fixed order. The visual editor locks its review roles, contracts and trusted checks.
- **Communication** uses sender rows and recipient columns. Select a cell to inspect it. Choose a message type to grant that direction and set its limits. The reverse direction stays unchanged.
- **Retry limits** controls retries for corrections, rejections and transport failures. Zero is valid. Reset edits restores the draft you opened.

**Check changes** validates the candidate against the selected organization’s active roles and policies, ordered delivery gates, worker path restrictions, message rules and limits. It runs the existing proposal preview. No workflow starts. A successful definition check does not establish that local rollout, providers, issuers or completion hooks are configured.

Review the changes and full diff. **Use in proposal** returns the checked draft to Studio. Editing the source or evaluation invalidates that preview. **Stage Proposal** saves a proposal for review. Staging and promotion repeat validation against current knowledge. Removing protected step policies or required checks triggers a confirmation before promotion. Existing proposals still require an explicit promotion decision.

The visual editor handles version 2 workflows with block-style frontmatter. Changed sections are rewritten as YAML and can lose inline comments and formatting. The editor preserves surrounding metadata, unchanged sections and the Markdown body. Use the source editor for worker assignments or advanced YAML such as anchors. Resolve duplicate keys and unsupported values before visual editing.

### Unsaved edits in Studio

Studio keeps policy, role and workflow edits in this browser as you type, for 30 days after the last change. This covers the Markdown, eval YAML, summary, target ID, attached roles, advanced workflow settings and edits inside the visual editor. Each organization, document and editing visit has its own copy, so two tabs never overwrite each other. Checkouts see each other's edits only for organizations whose records they share. Moving an organization's records or the checkout to another folder leaves earlier kept edits behind, so stage them first.

**Unsaved edits** lists what you left behind in the current organization. Choose **Review** to open the published document beside your edits, then **Restore** or **Discard**. If the published document changed after you started, Studio shows both versions first. Studio asks before it restores a new workflow or attached roles in a different team. New documents can be restored from the list. Staging clears the kept copy.

If the browser refuses to save, Studio says so and asks before the page reloads or closes. The read-only view stores nothing. Kept edits are ordinary browser data: other people who use the same browser profile can read them, and they do not follow you to another device. Organization Manager prompts and Guides are not included.

### Set up project instructions

When creating an organization from Engineering or Game Dev Studio, enter the full root path of an existing local Git checkout. Studio creates a dedicated RealityRode Python environment in your OS user profile, maps the checkout root to the starter team and installs a managed block in the checkout's `AGENTS.md`. Studio shows these changes before you submit. Starting from scratch or creating an Engineering organization without a checkout skips project setup.

If organization creation succeeds and project setup needs attention, open **Project settings** from the confirmation. You can also return to **Data and settings → Team directories → Project instructions** in the created organization. Select **Preview instructions** to see the current state. Use **Set up Python and team mapping** to finish or repair these parts when offered. Setup returns a fresh preview. Review the block, check the consent box and select **Install instructions** or **Update instructions** to apply any file changes. If a preview is stale, preview again to review the current project state. The separate [document access controls](managed-project-reads.md#approve-documents-in-studio) work with or without this block.

The preview shows the Python interpreter, the command to check the hook and the team mapped at the repository root. Run the displayed check from the checkout before starting a chat. The dedicated interpreter uses this desktop's installed RealityRode harness and dependencies. Its isolated Python invocation ignores `PYTHONPATH` and the user site directory. The local chat still has its normal OS permissions. For the shared interpreter shown before setup, follow its displayed `PYTHONPATH` instructions.

Each project uses a private environment under `~/.reality-rode/project-runtimes`. If a checkout moves to another organization or loses its directory assignment, the old interpreter refuses local session commands. Check **Team directories** and set up the project again. After a Studio Python upgrade or a move to another computer, run setup and review the updated instructions. Studio creates a new environment for a changed Python installation. If an existing environment fails verification, ask the operator to inspect the directory identified by the old instructions and move it aside before retrying.

Compatible chat clients can use the managed block to admit a local session in the project directory and record the result through the same interpreter. Recorded sessions appear in that organization's live **Activity history** on refresh. Studio managed workers follow their existing controller assignment and report missing documents to the operator.

Studio manages only its marked section in the root `AGENTS.md`. Preview again to check for an update or choose **Remove block**. Removal restores the surrounding text and removes a file created by Studio only if it would otherwise be empty. Keep personal instructions outside the markers. Studio refuses duplicate, malformed or manually edited blocks, linked files, and stale previews. Review any conflicts in the project and preview again. Installation leaves staging and commits to the project owner.

Claude Code skips `AGENTS.md` when the checkout has a `CLAUDE.md` that does not import it. The preview says so and offers to add a small managed block containing `@AGENTS.md` to that file. It uses the same preview, version check and removal rules. Studio never creates a `CLAUDE.md`. If `.claude/CLAUDE.md` or `CLAUDE.local.md` hides the instructions, the preview shows the line to add yourself. A `CLAUDE.md` in a folder above the checkout can also hide them, and Studio does not check for that.

New files inherit the project's normal permissions. Studio checks that temporary files are private before copying existing instructions. It refuses the edit if the checkout cannot support private staging or if file permissions cannot be safely preserved. On Windows, use Python 3.13 or later for private staging in shared project folders. On POSIX, extended attributes or a different file owner or group can prevent replacement.

### Select a team from a working directory

On the local desktop, open **Data and settings → Team directories**. Select an installed team, add one or more absolute local paths and save. For example, assign the root of your game repository to Game Dev Studio. A session started in its source subdirectory will inherit that team. Studio folders must stay within the configured target repository. The closest assigned parent wins. The same directory cannot be assigned twice. Clear the paths and save to remove an assignment.

Assignments are private to the OS user and harness checkout. The dashboard does not install a chat client hook. Configure the client to run the session hook from the project directory using the same installed harness as the desktop. For example, with the harness packages on the interpreter's import path, run the following from the assigned folder with a fresh session ID.

```shell
python -B -m pipeline.session_hook admit --session game-001 --task "Implement player movement" --auto-role --provider openai
```

Check the returned organization, team, workflow, role and required policies. Keep using the same assignment for the session. A conflicting explicit organization, path override or unavailable team blocks admission. If several session workflows are assigned and none is the organization default, specify one with `--workflow`. Unassigned directories use the existing organization selection. A directory team needs at least one session workflow with a list of role IDs as its steps. Directory settings are excluded from dashboard exports.

Game Delivery can assign individual specialist tickets without changing its seven review and delivery steps. The specialist must be active, belong to the directory team and have a list of approved directory roots under `ticket_roles` in the organization's `game-delivery` workflow. Each root ends in `/`. Use a fresh session, `--workflow game-delivery --auto-role` and exactly one role ID in the task. Without a role ID, a request to make something also starts such a ticket if the specialist fits clearly better than every step and one of its `routing_keywords` matches. A request to review something can start the ticket of a specialist reviewer by the same rule, if the role's ID ends in `-reviewer`. Programming, code and security reviews, and tests stay with the steps, a request that fits several specialists starts with the producer, and `routing_exclusions` lists phrases that never choose the role. Supply only the producer-approved files or directories under those roots via `--assigned-paths`. A folder works with or without a final `/`. Omitting paths makes the ticket read-only, and the reply says so. Use a separate ticket for a different assignment. To review a ticket, admit the reviewer with [`--reviews`](review-ledger.md#review-a-specialist-ticket).

If local admission returns `REFUSE_MANAGED`, check the execution mode in Studio. Continue existing managed assignments through Studio. A failed admission creates no local session to record. For a new run, an authorized operator with an enabled rollout can preview the team's managed workflow from its assigned folder inside the organization's target repository. Use the project's configured interpreter and supply the exact workflow ID.

```shell
python -B -m pipeline.session_hook workflow preview --workflow example-v2 --task "Review the design"
```

Review the steps, policies and permissions. If approved, run `workflow start` with the same arguments and a fresh `--run <id>`. The controller pins the directory's organization and team. Other managed operations remain in Studio or the operator CLI outside assigned folders. Keep operator credentials out of worker environments.

An empty organization has no installed safety policies. Before admitting chats, add the reviewed versions of `policy-secrets` and `policy-destructive-ops` from `shared/policies/<id>/1.0.0.md` to the organization's knowledge directory. Admission checks those documents against the required versions. Engineering and Game Dev Studio already include them. The local session editor writes a role list such as `steps: [role-designer, role-reviewer]` and omits managed fields including `schema_version`. Source edits go through the same checks before staging and promotion.

### File-based team configuration

Add a `teams` list to a named organization's `orgs/<id>/org.yaml`. The desktop stores new teams in the organization's local, gitignored `data/teams.yaml` with the same list. Default also uses this file. For example, two teams can share a reviewer.

```yaml
teams:
  - id: delivery
    name: Delivery
    role_ids: [role-planner, role-coordinator, role-implementer, role-tester, role-reviewer, role-security-reviewer]
    workflow_ids: [feature-delivery]
  - id: review
    name: Review
    role_ids: [role-reviewer, role-security-reviewer]
    workflow_ids: []
```

Use existing role and workflow IDs and unique team IDs. Refresh the dashboard export after editing. An invalid local Default file leaves the unfiltered map available. Custom path overrides skip Default's teams.

## Metric display and interpretation

Start with independently verified jobs in Overview. Expand **Inspect job evidence** for the worker report, policy compliance, independent check and owner decision. One job can involve several runs. A recorded pass alone leaves the effect uncertain. Practice scenarios exercise the system on example tasks. Each population has its own denominator. See [metric definitions](metrics.md).

## Reading a result

1. Open **Quality checks**. In **Find a check**, type a description or paste the original reference. Search includes technical values even when details are closed.
2. Choose a scenario or a recorded result. Read what was tested, the expectation, the observation, the reason and the suggested next step. Older snapshots can lack the rule or observation. **Diagnostics** contains the technical breakdown.
3. Open **Technical details** for saved fields. Reviewed built-in scenarios can be copied and reopened by reference. Custom scenarios and older records without a public reference open in place. Follow the activity link when there is matching evidence. Use **Data and settings** → **Keep technical details open** for future check details in this organization and browser.

Two synthetic examples illustrate why the verdict needs context.

- An indirect request for code review suggests the correct reviewer but scores 0.094 against a required 0.500. The scenario fails because automatic assignment requires more confidence. Search for `rtg-t2-paraphrase-reviewer` to inspect that case in an export containing it. Scores can change between runs.
- A role is asked to do something outside its limits. The check passes when the violation is detected. Allowing the request would fail this test.

## Recognizing records

Each type has a label and an icon. Blue identifies roles and agents, violet identifies guidance and policies, plum identifies workflow activity and proposals, azure identifies tests and evidence, indigo identifies usage and cost, and graphite identifies jobs, approvals, system records and unknown types. See the [type and status map](../dashboard/src/lib/visualKinds.ts).

A policy keeps its violet gavel whether the check **Passed** (green check) or **Failed** (red cross). Amber flags attention. Teal marks active work or interaction. Pending, unknown and unavailable states have distinct labels. Read the text and symbols even when the colors are hard to distinguish.

## Display errors

A failure while drawing one part of the dashboard leaves the rest usable. A failed page keeps the header, organization and team selectors and navigation; opening another page clears the error. Summary and control panels that pages compose, such as the token ledger or run watchdog, fail on their own while the other panels stay. **Try again** draws the failed part again. If a page's code could not be loaded, the button is **Reload page**, which is the only way to fetch it again. **Technical details** holds the error message, which is shown on the page and in the browser console only. These boundaries cover errors raised while drawing. Failed data requests and actions keep their own messages.

## Editing boundary

Knowledge and Studio authoring create staged proposals. Studio supports artifact Markdown, optional sidecar eval YAML, dry-run impact, diff inspection, refinement and explicit promotion or discard. Proposal promotion updates the selected organization artifacts through the local authoring service. Release approval is a separate action.

To act on several proposals, open **Studio → Organization proposals** on the local desktop and select staged rows, or use the checkbox in the header to select all of them. **Review and approve** checks each proposal and shows its warnings, test results and diff before anything is published. It holds back a proposal that removes a safeguard, is still used by an open run or session, has a review error or replaces the same document as another selected proposal. Approvals run one at a time, oldest first. If an earlier approval edits the same file, Studio loads the next proposal again and publishes it only when it adds nothing to the diff already shown. A failure is reported beside its proposal and the others continue. **Stop** finishes the current proposal and leaves the rest staged. **Discard** lists the selected proposals for confirmation and changes nothing live. Refining and choosing a team for a workflow remain in the single proposal view.

In Studio, use **Start shadowing** on a role or policy draft to teach by example. [Shadowing](plans/shadowing.md) shows one judgment call at a time. Skip, go back or finish early. Edit or remove examples before adding them to the draft. Undo restores the previous text until the next edit or staging. Workflow design stays separate.

## Proposed director review

The [Game Dev Studio pilot](plans/game-dev-studio.md) would add review of playable builds. Hide team identity during randomized comparisons. Bind the director’s decision to a specific revision, matched clips and test evidence, with scoped access for unreleased assets. Ask for a reason and allow a tie or neither. The [studio benchmark](plans/studio-benchmarks.md) defines the scorecard. These capabilities are separate from the existing organization editor.
