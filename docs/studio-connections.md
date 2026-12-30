# Connect models to Studio

On the local desktop, open **Data and settings → AI connections**. The **AI settings** button next to a model picker opens the same controls over the current draft. Close the dialog to keep editing. The read-only viewer has no authoring controls.

## Link an account

Select **Link Google account** for Gemini or **Link ChatGPT account** for Codex. If you already see **Connected**, you can choose a model immediately. Otherwise, review the provider’s permissions and finish sign-in on the same computer. Return to the dashboard to see available models. If the browser blocked a popup, use the sign-in link in the card. **Check sign-in** also checks for a completed login manually.

Use a trusted, single-operator desktop. Within the dashboard tab that linked Google, you can switch organizations and refresh the page without linking again. Another browser cannot use that Google session. Disconnect before closing the tab. If you lose it, wait for expiry or restart the dashboard. Codex uses the desktop operator’s local login. Always check the destination before sending a draft.

Studio uses [desktop OAuth with PKCE](https://developers.google.com/identity/protocols/oauth2/native-app) and a temporary loopback callback. The Google access token stays in the local worker's memory until it expires, for at most one hour. Reconnect after expiry or a worker restart. Switching models leaves an active session intact.

## Ask Claude

You can use your usual Claude chat in a browser or app. There’s nothing to install or connect in Studio.

1. Choose **Claude Sonnet**, **Claude Opus** or **Claude Haiku** in the model picker. In the project wizard, enter your idea and choose a folder. Select **Ask Claude**.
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

Use **Model** in Studio, refinement, Shadowing or the new project wizard. Switching leaves the current text and results in place. Codex and Gemini receive the inputs described in that form. With Claude, you decide when to share the prompt. It never retries a prompt against a different provider. A result carries its own source label even after the selection changes. In Studio, review a suggestion before opening it over existing edits. In project setup, choose **Keep current team** or **Use replacement** before creation.

For Codex and Gemini, **Test model** sends a small sample. The first use of each structured response format also sends a synthetic check before the real input. These requests can consume quota. A successful model test does not guarantee that every response format is supported.

## Claude Code connection (backend only)

The desktop worker can also draft through the operator's installed Claude Code, version 2.1.358 or later. The model picker does not offer it yet. Sign in and out with Claude Code itself. Studio never reads the sign-in token. It reports whether a request uses a Claude subscription or a billed API key. Keys, tokens and gateways set in personal Claude Code settings or for the dashboard process are ignored, so a setup that depends on them shows as signed out.

Each request runs in an empty folder with tools, project instructions, personal settings, hooks and MCP servers off. Studio refuses the reply if Claude Code reports that anything extra was loaded, including hooks from company-managed settings. Models stay unverified until **Test model** passes.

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
