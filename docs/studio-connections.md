# Connect models to Studio

On the local desktop, open **Data and settings → AI connections**. The **AI settings** button next to a model picker opens the same controls over the current draft. Close the dialog to keep editing. The read-only viewer has no authoring controls.

## Link an account

Select **Link Google account** for Gemini or **Link ChatGPT account** for Codex. If you already see **Connected**, you can choose a model immediately. Otherwise, review the provider’s permissions and finish sign-in on the same computer. Return to the dashboard to see available models. If the browser blocked a popup, use the sign-in link in the card. **Check sign-in** also checks for a completed login manually.

Use a trusted, single-operator desktop. Within the dashboard tab that linked Google, you can switch organizations and refresh the page without linking again. Another browser cannot use that Google session. Disconnect before closing the tab. If you lose it, wait for expiry or restart the dashboard. Codex uses the desktop operator’s local login. Always check the destination before sending a draft.

Studio uses [desktop OAuth with PKCE](https://developers.google.com/identity/protocols/oauth2/native-app) and a temporary loopback callback. The Google access token stays in the local worker's memory until it expires, for at most one hour. Reconnect after expiry or a worker restart. Switching models leaves an active session intact.

## Use Claude Code on your computer

1. [Install Claude Code](https://code.claude.com/docs/en/setup) and sign in with `claude auth login` in your own terminal. Studio never reads that login or starts a Claude process.
2. Choose **Claude Code** with **Sonnet**, **Opus** or **Haiku** in the same **Model** picker. The local handoff is available even if Studio cannot detect a client. The alias requests a model from your installation. Access and usage depend on that account.
3. Generate a suggestion and preview the request. Copy the displayed command into PowerShell on Windows or your shell on macOS or Linux, on the same computer as the dashboard. Approve the temporary folder and the Studio tools in Claude Code only if you recognize the request.
4. The first tool reads the prepared request. The second returns a candidate to Studio for validation. Review it in the original form before applying any changes. Exit that Claude session when done.

Studio creates a private, temporary folder with a loopback [MCP configuration](https://code.claude.com/docs/en/mcp) and per-run settings. It writes no prompt or reply to that folder. The launch command restricts tools, disables Chrome and turns off user hooks and artifacts for this run. [Managed hooks](https://code.claude.com/docs/en/hooks) can still run. Claude Code can keep its own transcripts. Check your client settings before sharing sensitive content.

The request closes after a valid result, confirmed cancellation or ten minutes. While Studio is busy, cancellation is queued. If Studio cannot confirm it, exit that terminal session. Already shared information cannot be recalled. If local setup or MCP is unavailable, use **Copy request** and paste the JSON response for validation. Pasted answers are marked unverified. Choosing a different model for the next step keeps your draft.

## Set up a desktop installation once

The operator supplies the [supported local Codex installation](plans/codex-isolation.md). Codex manages ChatGPT sign-in through the operating system keyring. The Gemini connector calls the Gemini API directly and requires no Gemini CLI.

1. In the intended Google Cloud project, [enable the Generative Language API](https://console.cloud.google.com/flows/enableapi?apiid=generativelanguage.googleapis.com) and [configure consent](https://ai.google.dev/gemini-api/docs/oauth). If the app is in testing, include the intended Google accounts in its test audience.
2. In [Google Auth Platform → Clients](https://console.cloud.google.com/auth/clients), create a **Desktop app** OAuth client. [Google requires manual registration](https://developers.google.com/identity/protocols/oauth2/resources/best-practices). Download its JSON file. Keep it private and outside source control.
3. Choose either deployment setup or the owner’s local installer below. A Google account must also be [allowed to use the configured quota project](https://docs.cloud.google.com/docs/quotas/set-quota-project). Gemini requests use that project’s quota and may incur charges.

**Managed installation.** Set `RR_GEMINI_DESKTOP_CLIENT_FILE` in the dashboard process environment to the absolute path of a private, local JSON file outside all checkouts. Restart the dashboard after changing this setting. The worker reads the registration in place. Only availability is shown to the user. A missing or invalid managed registration disables Gemini until corrected. It takes precedence over any personal file.

**Local installation.** In the default organization, open **AI connections → Set up Gemini for this desktop**. Choose the downloaded JSON, approve saving the registration and select **Install Gemini client**. Verify the project and client ID in the desktop confirmation window before choosing **Install**. The window closes after 45 seconds. This extra confirmation protects the operator’s profile from other local users who can reach the dashboard. It requires an interactive desktop and Python’s Tk support. Use managed installation on machines without either.

Settings checks the new configuration automatically. The desktop worker writes only the required client fields to `.reality-rode/gemini-client.json` under the operator’s home folder. Existing files are never overwritten. The original download stays where it was. Keep the folder and file private. The dashboard’s loopback port is reachable by other local users. Do not use it as a multi-user server.

## Hosted deployment boundary

The desktop worker shares its session across the operator’s organizations and accepts authoring requests only over loopback. Keep that boundary intact. For a multi-user service, register a [separate web OAuth client](https://developers.google.com/identity/protocols/oauth2/web-server) with a fixed HTTPS callback and keep its credentials on the server. Bind each consent flow, connection, model choice and job to the authenticated user and authorized organization. A hosted release also needs a billing and quota policy, per-user disconnection and [Google’s production consent requirements](https://developers.google.com/identity/protocols/oauth2/policies). The desktop setup described here does not enable hosted access.

Keep model choice and billing separate from organization policy and approval. A hosted design can let each customer authorize an eligible provider connection or pair a trusted local client. Provider support and billing relationships need separate decisions. For example, [Claude Platform OAuth](https://platform.claude.com/docs/en/manage-claude/oauth-apps/overview) describes identity and linked billing for eligible organizations. The current terminal workflow alone does not grant the hosted service permission to use a Claude subscription.

## Choose the model for a draft

Connections are shared across organizations on this desktop. **Make default** remembers a provider and model for the current organization. An explicit choice in a draft takes precedence. **Clear default** removes the preference.

Use **Model** in Studio, refinement, Shadowing or the new project wizard. Switching leaves the current text and results in place. Generation sends the inputs shown by that form to the selected model. It never retries a prompt against a different provider. A result carries its own source label even after the selection changes. In Studio, review a suggestion before opening it over existing edits. In project setup, choose **Keep current team** or **Use replacement** before creation.

For Codex and Gemini, **Test model** sends a small sample. The first use of each structured response format also sends a synthetic check before the real input. These requests can consume quota. A successful model test does not guarantee that every response format is supported.

## Planned connections

The next connectors should reuse the same provider and model selection, account-change checks and local validation. Keep the previous result until its replacement has been reviewed. Selecting a model for drafting never transfers permission to execute a workflow.

- **xAI**. Confirm a supported customer authorization and quota arrangement first. Prototype model discovery and [structured output](https://docs.x.ai/developers/quickstart) with synthetic requests. Offer a model only when it can produce the required response safely.
- **OpenCode**. Evaluate pairing with the operator’s [local OpenCode server](https://opencode.ai/docs/server/) and keep its upstream provider identity visible. Require a task-scoped workspace and verify that unrelated tools, files and credentials cannot be accessed. Leave generation disabled if the client cannot enforce these restrictions.
- **Multiple models in one workflow**. Start with explicit choices at each review step. A future automated workflow would need a verified connection for each assigned role, separate permission to execute, and a pause if a model becomes unavailable. Never silently route a request to another account.

## Troubleshooting

- If a model disappears, refresh the connection and choose an available model. After an account change, select the model again to confirm the destination.
- If Google refuses access, verify the OAuth client type, consent audience, project access and API quota. An API key cannot be used in this setup.
- If a response fails validation, the existing draft remains available. Check your selection before requesting a new generation.
- **Disconnect** stops Studio generation for that provider across organizations on this desktop. It leaves other applications signed in. Configure Codex for workflow runs and document approvals separately under **Settings → Managed workflow execution**.
