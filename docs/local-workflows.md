# Start a local workflow in Codex

Open an admitted Codex chat in the assigned project. If the existing chat belongs to another team or checkout, open a chat in the assigned project and attach it to the existing Studio feature by ID. Use the launcher and chat ID shown in the RealityRode session notes.

Run `workflow-start --session <chat-id> --workflow <workflow-id> --task "<short summary>" --check-only` with that launcher. Check the target workflow and entry role. Remove `--check-only` when the user authorizes the start. When Codex runs the command as a tool, approve the request in chat. Continue on the next turn to receive the new assignment instructions.

If the command stops after admission, retry the same command with the same task summary. If the saved assignment changed, resolve the pending run in Studio before retrying. A command run directly in a terminal uses the terminal operator's authorization. The chat approval prompt applies to commands run through the Codex tool hook.

The start registers a new local run at step 0 under the project's assigned team. It links the same feature ID, records any pending work under the previous assignment, and derives permissions from the new entry role and workflow. Finish or resolve any pending handoff before starting a workflow. Keep any production approval gates in the task summary.

An existing Studio run keeps its original workflow. `session_hook switch` returns `REFUSE_WORKFLOW_SWITCH` when the requested workflow differs, even if the requested role matches the current role. Use `workflow-start` for the new local run. For a managed workflow, have an authorized operator preview and start it through Studio.
