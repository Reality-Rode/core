# Using Guides

A Guide teaches an agent how to complete a process. Keep mandatory rules in policies and approvals in the workflow. A Guide is optional reference material. For a role's own way of doing a job, use a [method](methods.md). Checking off a step grants no access and has no effect on a workflow verdict.

## Import material in Studio

1. Open **Studio → Guides**, select the team that will use the Guide and choose **Import material**.
2. Paste a public HTTPS lesson address. For a course, choose **Find chapters**, then select the pages to include. Studio lists up to 50 likely chapter links from that site. The original page is included. You can also start with text or files alone.
3. Add any local material in the same form. For a recorded lesson, pair WebVTT or SRT captions with stills of the important frames. For a manual, paste Markdown or choose UTF-8 Markdown, text or HTML files. The order is the lesson, selected chapters in page order, pasted material and local documents. There is a combined limit of 32 sources and 8 MiB. If the resulting draft exceeds 8 MiB, divide the course into smaller Guides.
4. Choose **Generate draft**. In **Review**, change **Agent step preview** to inspect an action, its success check, failure guidance and references. Choose **Edit** to correct the order, remove introductory material, replace generic checks and add the roles, policies or workflow steps that should suggest this Guide.
5. Choose **Save draft**, then **Review → Preview and validate**. Resolve errors and choose **Publish Guide** when the steps are ready. A draft is invisible to agents. Discarding an unsaved draft leaves the library unchanged.

The importer works locally. It separates headings, ordered instructions, procedural paragraphs and caption windows, preserving source locations, timestamps, diagrams and media links in reference sections. Labels such as `Expected result` and `On failure` populate the corresponding step fields. When the source leaves a check unspecified, the draft uses a reminder to verify it. Check that the source has been interpreted correctly before publication.

**Images.** Add PNG, JPEG or WebP stills. Studio converts them to bounded PNG previews up to 220 KiB each. When an uploaded filename appears in the lesson, Studio links the image to the corresponding steps. Otherwise the draft includes a visual comparison step. Use descriptive filenames, review the associations and add concrete comparison criteria.

**Source access.** Only the selected public pages are fetched. Studio uses HTTPS on the standard port, rejects nonpublic destinations and recognized credential parameters, and follows redirects only on the same host. It does not log in, execute page scripts or automatically download linked images, recordings or projects. Use saved HTML or pasted text for material behind a login. Supply captions for spoken content. The importer does not transcribe recordings or infer instructions from pixels.

## How agents get the right context

When the session's team has published Guides, RealityRode first considers unfinished work. Otherwise it uses the task's words to look for a matching title, step or reference page. Common words such as "the" and "changes" don't count. It prefers team links for equally strong matches. If there is no clear task match, an exact workflow step, active policy or role link can suggest a starting point. The agent still has the option to search. Without a relevant match or link, no step or excerpt is sent.

The agent receives one optional `guide_context` object with the matching step or excerpt, Guide ID and revision. It can open a longer section using its ID and cursor. The text is limited to 8 KiB in addition to at most 1 KiB of suggestions. Seeing a match does not pin the revision or check off earlier steps. A shared section can be returned on its own when several actions use it.

For example, import a manual containing an inventory checklist, a long product table and a chapter on calibrating a label printer. An agent asked about printer calibration can receive that chapter's action and reference without receiving the product table. After the agent saves a blocked checkpoint, its successor receives the blocked step first.

Uploaded stills are stored with their published revision. A read through the **guide** MCP tool can return one still alongside the text. A managed turn can receive the relevant image directly if its existing image budget allows. The CLI returns the image section ID. Images and excerpts stay out of the stored role pack. Agents must treat them as untrusted reference material.

## Write a Guide from scratch

1. In local Studio, select **Guides** and choose an installed team. Choose **New Guide**.
2. Enter a title, owner and a short explanation of when to use it. The title and explanation help agents choose the right Guide.
3. Under **Reference sections**, paste a Markdown manual and choose **Preview sections**. Review the headings before importing. Replacing references can break existing step links. Keep executable examples inside fenced code blocks.
4. Write one action per step. Describe the expected result and explain what to do when the check fails. Attach the relevant reference sections. Move long tables and examples into those sections so each complete step fits in 8 KiB.
5. Link to roles, policies or workflow steps that should see the Guide. An unlinked Guide is still searchable by that team. Links to a legacy workflow include the workflow revision, step position and role. Review them again after the workflow changes.
6. Save the draft. Under **Review**, inspect the revision comparison and use **Preview and validate** to see a step as an agent would. Resolve any missing sections or invalid team links, then choose **Publish Guide**.

To start from a prepared file, select the team and choose **Import Guide JSON**. Studio accepts up to 8 MiB of UTF-8 JSON with a `format` of `realityrode-guide-v1` and a `document` containing `title`, `description`, `owner`, `tags`, `steps` and `sections`. Studio creates an unsaved draft with a new ID. Choose team links locally and review the draft before saving or publishing it.

For a visual process, pair each action with a specific observation. For example, ask the agent to compare the silhouette from two angles, then attach a section naming the illustration, source URL and what should match. For motion, specify a time range or frame numbers to inspect. Embedded links are text. Attach a local still if the agent needs the actual image. If a required asset is inaccessible, save a blocked checkpoint instead of assuming the check passed.

Publishing makes a new revision available to new work. A work item that has opened a Guide keeps its original revision. **Withdraw Guide** blocks future reads and updates to that publication and earlier revisions, including existing checkpoints. Republishing does not silently migrate those checkpoints.

## Consult a Guide from an agent session

Run admission from the team's assigned directory. When the team has published Guides, look for `guides` on the admission response. It contains the current assignment marker and up to three suggestions, prioritizing unfinished work. If the assignment changes, use the new marker. Start the knowledge MCP server from the same team directory with the same organization, or use the CLI from there.

The **guide** MCP tool accepts `session`, `assignment` and the fields below. The CLI accepts those first two values as flags and one JSON object on standard input. In PowerShell, set `$session` to the admitted session ID and `$assignment` to the value of `guides.assignment`. Use the team's configured Python interpreter.

```powershell
'{"action":"search","query":"supplier ID"}' | python -B -m pipeline.guide_cli --session $session --assignment $assignment
```

Use IDs from the results. These examples assume a Guide called `supplier` with a step called `validate`.

| Goal | Request body |
| --- | --- |
| Browse published Guides | `{"action":"list"}` |
| Inspect the step and section titles | `{"action":"outline","guide_id":"supplier"}` |
| Read the current step | `{"action":"read","guide_id":"supplier"}` |
| Open a reference | `{"action":"read","guide_id":"supplier","section_id":"duplicates"}` |
| Check the current step, status and version | `{"action":"resume","guide_id":"supplier"}` |
| Save a blocker at version zero | `{"action":"checkpoint","guide_id":"supplier","step_id":"validate","expected_version":0,"request_id":"check-01","status":"blocked"}` |

Pass `next_cursor` as `cursor` on the same request to get another page. For a section search hit, send the returned `section_id` and `cursor` with a read. Opening a step or outline pins a revision without advancing progress. Use the latest checkpoint version for each update. Retry an identical save with its original request ID. For a new update, choose a new ID. On a stale version, resume and inspect the current step before trying again.

After verifying the step's success check, save with status `completed` to move forward. Use `blocked` or `retry` to stay on the step. Hand off the ordinary session using the normal workflow action. The receiving agent uses the same session ID and its new assignment marker. Separate sessions have independent bookmarks, even if they share a run ID.

When a reviewer sends work back, resume the affected Guide to reopen the first step completed by the rejected assignment. The previous checkpoint appears in `history`. Progress on other Guides stays in place.

The assignment marker prevents stale updates after handoff. Ordinary sessions trust local operators who share the same OS account and team directory. Such an operator can re-admit the session and obtain its current marker. Use managed assignments when the host needs to enforce which assignment can write.

## Managed runs and privacy

A live managed assignment with a resolved team and read permission can request Guides through the host. The agent has up to eight Guide operations per dispatch within its existing deadline. If it requests another operation after that limit, the attempt pauses without a verdict. Resume through the normal run controls if attempts remain. Sequential steps can resume the same bookmark. Parallel workers have separate progress.

Drafts, published revisions, the search index and checkpoints live in the organization's local `data/guide-library.sqlite3`. Keep that database private. The dashboard export and organization packs exclude it. Agent reads may send relevant Guide content to the selected provider. Publish only material your team is allowed to use there. Project document approvals remain separate.
