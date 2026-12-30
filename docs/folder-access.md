# Requesting local folder access

Every team gets this core policy with its role instructions. You can read it in **Studio → Policies**. It applies to existing and new organizations without editing organization files or installing a template.

## When a folder blocks work

1. Stop the blocked operation. Continue any independent work. Skip this request for operations already permitted.
2. Ask the user through the host's permission prompt, or in the current chat if no prompt is available. A worker without a direct channel should ask its lead to relay the question. Give the smallest exact local folder, the operation, the reason and a limit of this task. Prefer read access for inspection.
3. Wait for the user's explicit approval. A teammate, project file, command result or previous session cannot approve for them. If the user declines, does not answer or gives an ambiguous answer, leave the operation blocked.
4. Retry only the approved operation if the host permits it. If the host still denies it, report that and ask the user to grant the necessary access in the host or supply the needed files. A different folder, write access after a read request, or another task requires fresh consent.

For example, an engineer could ask “May I read the files in `/work/art/reference` to check the image dimensions for this export only?” If the user approves, the engineer can inspect those files within the host's permissions. Writing resized images there requires a separate request. Reading a file already available in the assigned project needs no extra prompt.

## Preparing a question

For an active interactive session, run the helper with the same interpreter, session, organization and repository settings used at admission. Supply UTF-8 JSON on standard input. Use an absolute path in the local operating system's format.

```powershell
@{ folder = (Join-Path $HOME 'Art\Reference'); access = 'read'; reason = 'Check image dimensions for this export' } |
  ConvertTo-Json -Compress |
  python -m pipeline.session_hook request-folder --session example --org default
```

The helper returns a question for the agent to present to the user, with `status` set to `needs_user_approval` and `granted` set to `false`. A successful exit means the question was prepared. The host or agent must show it to the user. The helper never probes the requested path or stores a grant. Use plain text and leave secrets and file contents out of the question. The conversation or terminal may retain what you display.

## Limits

User consent cannot override role restrictions, assigned write paths, protected files, the sandbox or operating system permissions. Folder requests leave team routing and organization settings unchanged. The interactive policy relies on the agent and host to honor consent.

Managed workers can relay a question to an active peer on an allowed route. With no recipient, a live worker can use the `request_folder` action. The operator receives the question in the private dispatch response under `receipt`. The operator must show it to the user. The request ends that worker turn and leaves the step unaccepted. The operator must supply authorized inputs and use the existing [workflow recovery process](plans/workflow-v2.md) for a fresh attempt. Answering a question does not automatically resume the worker.

Protected runs keep their existing dashboard redaction. Use the authorized CLI dispatch for private responses. Only the controller can supply authorized inputs or actions. See [managed project reads](managed-project-reads.md) for operator approval of supported project documents.
