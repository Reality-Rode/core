# Give a managed workflow approved project references

The operator controls what leaves the project. A local Codex client can send content to a remote model. Treat the selected files, names, Markdown headings, images and generated answers as a disclosure to that provider. Use only materials cleared for that purpose. Do not use this path for regulated data, credentials, private customer records or material that must stay on the device.

## Approve documents in Studio

Use the local desktop with an enabled managed workflow, a current operator credential, and the approved Codex model selected for the organization. The [project instructions](ui-spec.md#set-up-project-instructions) panel links to **Studio → Workflows → Workflow document access**. Installing instructions and granting document access are independent decisions.

1. Start a managed run or enter the ID of an existing run before dispatch. For a split step, enter the worker ID. Choose **Check approvals** to find earlier Studio decisions for this run, even after the workflow moves to a different step.
2. Enter the exact repository-relative paths of committed files, one per line. Supply a full commit ID or leave the revision blank for HEAD. Supported files are Markdown, TXT, CSV, JSON, DOCX and PNG. Use the catalog procedure below for reviewed PDF and WebP renditions. Inspect the committed contents locally before approving. Studio shows paths and hashes of the prepared copies.
3. Choose a duration from 1 to 60 minutes. If earlier work contains approved documents, explicitly include accepted handoffs. Leave the file list blank to share those handoffs alone.
4. Choose **Preview access**. Verify the run, team, role, worker, attempt, model, commit and file hashes. Confirm the scope and choose **Approve access**. A preview lasts ten minutes. If a run or file selection changes, preview again. A workflow or policy mismatch requires operator review before dispatch. Checking a preview leaves the run and its attempt counter unchanged.
5. Check the expiry before dispatch. To withdraw a Studio grant, select the intended worker and attempt from the saved approvals and choose **Revoke access**. Revocation cannot recall material already delivered. Each subsequent recipient of protected work needs a separate approval.

Studio stores its decisions and prepared copies privately under the operator profile in `.reality-rode/studio-document-approvals/`, scoped to the installation, organization and repository. Expiration or revocation removes authority to deliver the content. Prepared copies may remain on disk and should be handled under the operator's retention policy. Existing manual grants remain separate. Resolve overlapping grants before dispatch. Studio leaves `workflow-access.json` unchanged and grants no write permissions.

## Select the team

Run these examples from the harness with the pipeline package installed, the organization's managed rollout enabled and the local operator credential already configured. Replace the example IDs, model and revision with your approved values.

```sh
python -B -m pipeline.session_hook workflow preview --org studio --team creative --workflow design-review --task "Review the movement rules and cite the relevant sections"
python -B -m pipeline.session_hook workflow start --org studio --team creative --workflow design-review --run review-01 --task "Review the movement rules and cite the relevant sections"
python -B -m pipeline.session_hook workflow inspect --org studio --run review-01
```

Studio also passes the selected installed team. With no explicit selection the controller can infer one unique owner. The run retains its team when the team list changes. Older runs without the field can appear under a single current owner without rewriting history. A missing or ambiguous owner never grants read access. For an old run, check the original snapshot and unique current membership before issuing a grant.

## Prepare a private catalog

Choose the full commit ID in the organization's configured target Git repository. It must be reachable from HEAD. Review that revision, including the full contents of any folder you select.

```sh
python -B -m pipeline.workflow_project --repo . --org studio --revision FULL_COMMIT_ID --file "Design brief.md" --tree "Studies" --file "Concept.png"
```

The command snapshots committed regular files. It ignores working tree edits. Repeat `--file` for exact paths and `--tree` for recursive UTF-8 Markdown, TXT, CSV and JSON. Select individual PNGs and DOCX files explicitly. PNG delivery strips metadata. DOCX delivery extracts supported paragraph text and refuses unsupported or hidden content. For PDF or WebP, include an independently reviewed rendition committed alongside the original, for example `--file guide.pdf --rendition guide.pdf guide.txt` or `--file scene.webp --rendition scene.webp scene.png`. Only the approved rendition reaches the provider.

Review the returned paths, source hashes and delivered hashes. The private catalog and normalized bytes live under the operator profile in `.reality-rode/workflow-authority/<organization-and-repository-hash>/live-project-inputs/`, each named by SHA-256. Inspect the normalized bytes before granting access. Secret checks cover known patterns only. Preparing a catalog grants no read or write permission. Protect the directory with operator-only permissions and clean up expired catalogs and unneeded blobs according to your retention policy. Other catalogs can share identical blobs.

Limits are 64 files, 4 MiB per catalog and 256 KiB per normalized file. One delivery can include up to 256 KiB of text and 220 KiB of PNGs combined across the selected files, subject to the provider frame limit.

## Authorize a single assignment

Add `live_project_reads` to the existing organization and target repository entry in the OS user's private `.reality-rode/workflow-access.json`. Never commit the file. Use the snapshot digest from inspect, the catalog hash from preparation and a short, timezone-qualified future expiry. The revision below is the workflow revision. The catalog pins the Git commit separately.

```json
{
  "live_project_reads": [
    {
      "run_id": "review-01",
      "team_id": "creative",
      "workflow_id": "design-review",
      "snapshot_digest": "sha256:REPLACE_WITH_RUN_DIGEST",
      "step_id": "design",
      "role_id": "role-designer",
      "agent_id": "role-designer",
      "revision": 1,
      "attempt": 1,
      "model": "APPROVED_MODEL",
      "catalog_sha256": "REPLACE_WITH_64_HEX_DIGITS",
      "selection": "search",
      "expires_at": "REPLACE_WITH_UTC_EXPIRY"
    }
  ]
}
```

Use the worker ID for a split step. For a single worker use the role ID. The role needs read permission for every catalog path, including any rendition. A read grant never adds write or patch authority. Existing offline `project_inputs` grants continue to block live dispatch.

- `search` adds a separate isolated model turn. It receives the task, role instructions, filenames and up to ten Markdown headings per file. The model selects up to eight distinct entries by index. A literal query returns a bounded excerpt around the first matching line. An empty query selects the full file. A miss returns no text.
- `all` supplies the full approved set directly. Use a small catalog for this option.
- After the first project read, treat all subsequent outputs as potentially containing project material. Each subsequent worker, including a replacement or reviewer, requires a matching grant with `"accept_project_handoffs": true`. Use `"selection": "handoff"` with `"catalog_sha256": "none"` to approve predecessor work without supplying new files. Use separate catalogs to restrict different roles. Mock recipients are blocked once the run contains protected handoffs.

Check the exact active step, revision, next attempt and model before dispatch. An unrelated grant provides no documents. Without any matching grant, an ordinary unprotected run can still execute with task context alone. To dispatch from a shell with the current run version, replace the example version and model.

```sh
echo '{"expected_version":1}' | python -B -m pipeline.session_hook workflow dispatch --org studio --run review-01 --provider codex-local --model APPROVED_MODEL --request-json -
```

The agent receives evidence as data in a tool-isolated turn. It can cite paths, revisions and lines or ask for missing material through an available question channel. A question cannot expand authority. Inspect the result before approving any downstream use. Source metadata in Run history describes supplied documents, not proof that an answer used them correctly. Private model outputs may quote the inputs. Keep local artifacts and operator access protected.

Remove grants to revoke future access. The broker rechecks before delivery. Revocation cannot recall content already transmitted. Follow the [recovery procedure](plans/workflow-v2.md) for uncertain dispatches and never retry a provider call solely because the browser timed out.

## Verify supervised isolation

The [dispatch tests](../packages/pipeline/tests/test_dispatch_boundaries.py) use two temporary organizations in one checkout. Both request the same relative file for the same run, role and attempt. Each private mock response must contain only its approved text and its own role instructions. The tests wrap each operation in a local trace and check the events in both organizations’ trace files. They use no external provider.

| Check | Expected result |
| --- | --- |
| Interleave first dispatches, confirm that neither worker received the response, then retry in reverse order | Each organization gets its own inputs and keeps its operation ID. A provider or retry ID from the other organization is refused. |
| Withdraw one staged grant after the first claim, before retry or after the retry claim | The broker refuses the request before reading the snapshot. The other organization can still retry. |
| Withdraw a grant during a staged read | The broker discards the result. A separate run remains usable. |
| Redirect a default directory into a named organization, or redirect the named organization directory into default knowledge | [Organization resolution](../packages/pipeline/tests/test_org_isolation.py) refuses the overlap before returning paths. |

These checks cover supervised use. Keep the checkout, organization directories, private copies, run stores and trace destinations under trusted operator control. Only confirm non-delivery when you have evidence the worker never received the material. A shared operating-system account can still read or replace local files directly. Unattended workers need separate identities and filesystem access controls.
