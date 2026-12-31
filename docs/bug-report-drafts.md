# Local bug report drafts

An agent that notices a possible Reality Rode defect can offer you a draft report. You read, edit or dismiss it in the dashboard. **This version cannot send reports.** It has no send button, signing key, enrollment or support address.

## Turn it on

Drafts are off by default. Set `RR_BUG_REPORT_DRAFTS=1` for both the dashboard and the program that starts the `realityrode-knowledge` server, then restart both. Use the dashboard on its default address, `127.0.0.1:5173`. The feature stays off when the dashboard is shared with a network. To turn it off, remove the variable and restart.

## What happens

1. An agent calls `propose_bug_report` with a short description, the area, the impact and optional steps or version. It cannot attach files or supply an email address.
2. The dashboard refuses text that looks like a password, key, email address, link, file path or raw error, and tells the agent what to remove.
3. A notice appears in the dashboard within 15 seconds. It does not interrupt your work.
4. **Review** opens the draft. The same private-text check runs again when you save an edit. **Dismiss** discards it.

Similar descriptions from the same task, area and version share one draft. After you dismiss a draft, the same problem is not offered again in that task. An unanswered draft is discarded after 24 hours. No more than five drafts wait in one organization.

## Limits

- Drafts live in the dashboard's memory and are lost when it restarts. The agent's own conversation history can still contain what it wrote.
- The private-text check finds common patterns. It cannot recognize names, customer details or a security problem. Read the draft yourself.
- Matching compares words, so two different problems with similar wording can share a draft, and one problem described very differently can produce two.
- Agents cannot read or change drafts through their tool. An agent with shell access under your account could still open the local page. Opening a draft or saving an edit therefore does not prove that a person approved it. Delivery needs separate proof before it is added.
- Claude Code asks you before a role with edit limits, such as a reviewer, uses the tool.
