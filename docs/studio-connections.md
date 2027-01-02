# Connect models to Studio

On the local desktop, open **Data and settings → AI connections**. The **AI settings** button next to a model picker opens the same controls over the current draft. Close the dialog to keep editing. The read-only viewer has no authoring controls.

## Link an account

Select **Link Google account** for Gemini or **Link ChatGPT account** for Codex. If you already see **Connected**, you can choose a model immediately. Otherwise, review the provider’s permissions and finish sign-in on the same computer. Return to the dashboard to see available models. If the browser blocked a popup, use the sign-in link in the card. **Check sign-in** also checks for a completed login manually.

Use a trusted, single-operator desktop. Within the dashboard tab that linked Google, you can switch organizations and refresh the page without linking again. Another browser cannot use that Google session. Disconnect before closing the tab. If you lose it, wait for expiry or restart the dashboard. Codex uses the desktop operator’s local login. Always check the destination before sending a draft.

Studio uses [desktop OAuth with PKCE](https://developers.google.com/identity/protocols/oauth2/native-app) and a temporary loopback callback. The Google access token stays in the local worker's memory until it expires, for at most one hour. Reconnect after expiry or a worker restart. Switching models leaves an active session intact.

## Choose how to use Claude

Studio offers Claude in two separate ways. Pick either one in the model picker.

| Choice | What happens | What you need |
| --- | --- | --- |
| **Claude Code (automatic)** | Studio sends the request through Claude Code on this computer and shows the result. | Claude Code 2.1.358 or later, installed and signed in |
| **Claude chat (copy and paste)** | You copy a prompt into Claude and paste the reply back. | Any Claude chat |

Studio never moves from one to the other by itself. If an automatic request fails, your text stays in the form and **Switch to copy and paste** selects the other choice. Nothing is sent until you ask again. Copy and paste choices saved earlier still work the same way.

## Draft with Claude Code

**AI connections → Claude Code (automatic)** shows the state of the connection and what to do next.

| State | Next step |
| --- | --- |
| **Not installed** | Follow the [installation guide](https://code.claude.com/docs/en/setup). |
| **Update needed** | Run `claude update` in a terminal. |
| **Signed out** | Run `claude auth login` in a terminal. |
| **Account not supported** | Run `claude auth login` and choose a Claude account. Studio does not use cloud providers or gateways set up in Claude Code. |
| **Not working** | Follow the message in the card. |
| **Ready** | Choose a model. |

Select **Refresh status** after each step. Sign in and out with Claude Code itself. Studio never reads the sign-in token. Keys, tokens and gateways set in personal Claude Code settings or for the dashboard process are ignored, so a setup that depends on them shows as signed out.

Before you send, the form says what will be shared. It also says whether the request uses your Claude subscription or an API key that is billed for each request.

Each request runs in an empty folder with tools, project instructions, personal settings, hooks and MCP servers off. A file named in your text with `@` stays plain text and is not read. Other Claude Code sessions cannot add text to the request. Studio refuses the reply if Claude Code reports that anything extra was loaded, including hooks from company-managed settings. Models stay unverified until **Test model** passes. While a workflow is being drafted, the organization's role and policy IDs are visible in this computer's process list. Your prompt and account details are not.

## Use Claude chat

You can use your usual Claude chat in a browser or app. There’s nothing to install or connect in Studio.

1. Choose a model under **Claude chat (copy and paste)** in the model picker. In the project wizard, enter your idea and choose a folder. Select **Ask Claude**.
2. Select **Preview prompt** to check for private details. If there’s anything you don’t want to share, choose **Cancel** and edit your request. When you’re ready, select **Copy prompt**. Studio includes your project description and instructions that help Claude return a team you can review. The wizard leaves out the folder path and files.
3. Select **Open Claude** or switch to the app you already use. Start a new chat, choose the same model if available, paste the prompt and send it. Studio only shares what you choose to paste into Claude.
4. Copy Claude’s entire answer. It may look like code. Leave it as is. Come back to the wizard, paste the reply and select **Review team**. Check the roles, policies and workflow before choosing **Create project**.

If copying is blocked, select the text under **Preview prompt** and use your device’s Copy and Paste controls. If the reply is incomplete, try copying the full answer again. Studio also offers a message you can send in the same chat to ask Claude for a corrected reply.

Keep the wizard open while you use Claude. Cancelling keeps your work in Studio. You can also use this flow for drafts, refinements and Shadowing. Studio checks pasted replies locally and labels the model as unverified because it can’t see which model you used in Claude.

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

Keep model choice and billing separate from organization policy and approval. A hosted design can let each customer authorize an eligible provider connection or pair a trusted local client. Provider support and billing relationships need separate decisions. For example, [Claude Platform OAuth](https://platform.claude.com/docs/en/manage-claude/oauth-apps/overview) describes identity and linked billing for eligible organizations. Copying a prompt leaves the user in control of their Claude account and grants no account access to the dashboard.

## Choose the model for a draft

Connections are shared across organizations on this desktop. **Make default** remembers a provider and model for the current organization. An explicit choice in a draft takes precedence. **Clear default** removes the preference.

Use **Model** in Studio, refinement, Shadowing or the new project wizard. Switching leaves the current text and results in place. Codex, Gemini and Claude Code receive the inputs described in that form. With Claude chat, you decide when to share the prompt. Studio never retries a prompt against a different provider. A result carries its own source label even after the selection changes. In Studio, review a suggestion before opening it over existing edits. In project setup, choose **Keep current team** or **Use replacement** before creation.

For Codex, Gemini and Claude Code, **Test model** sends a small sample. The first use of each structured response format also sends a synthetic check before the real input. These requests can consume quota. A successful model test does not guarantee that every response format is supported.

## Recover an interrupted draft

Keep the current draft open. If you canceled sign-in, reconnect the account and select the model again. A selection made before disconnecting can expire. If a response fails validation, keep the existing text and retry the refinement explicitly. Check the source and preview the changes before deciding whether to publish.

### Recovery checks for [#97](https://github.com/Reality-Rode/core/issues/97)

These results use disposable organizations and simulated providers. All four live flows remain unverified.

| Route | Offline coverage | When the route is unavailable |
| --- | --- | --- |
| Codex | Cancel sign-in, reject a stale selection, reconnect, refuse reuse in another organization and refine the saved draft | Reconnect and choose a fresh model |
| Gemini | Reject malformed metadata and retry with the original draft | Check sign-in and model availability |
| Local Claude Code | Model checks, draft and refinement, missing program and invalid replies | Check the local installation and sign-in |
| Manual Claude chat | Validate a pasted reply and cancel or expire a handoff | Create a fresh handoff after cancellation or expiry |

For live qualification, agree on a test connection, synthetic input and spending limit with the owner first. In a disposable organization, create a draft and preview it. Interrupt a refinement, then reconnect and retry. Check that the original survives, another organization cannot access it, and publication still needs owner approval. Record each step as passed, failed, unavailable or unverified. Keep account identifiers, prompts, credentials and raw replies out of the report.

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
