export const managedProviders = ["codex-local", "gemini", "claude-local", "claude-code"] as const;
export type ManagedProvider = typeof managedProviders[number];
export type ModelSource = { provider: ManagedProvider; model: string; handoff?: "manual" };
export type ManagedSelection = ModelSource & { choice: string; revision: string };
export type CatalogModel = ManagedSelection & { verified: boolean };
export type ProviderConnection = {
  provider: ManagedProvider;
  installed: boolean;
  handoff?: boolean;
  client_managed?: boolean;
  signed_in: boolean;
  login_pending: boolean;
  refusal: string | null;
  billing?: "subscription" | "api" | null;
  models: CatalogModel[];
};
export type ModelCatalog = { ok: true; providers: ProviderConnection[]; default: ModelSource | null };
export type LegacyModel = { id: string; label: string; available: boolean; local?: boolean };

export const providerNames: Record<ManagedProvider, string> = {
  "codex-local": "Codex · ChatGPT",
  gemini: "Gemini · Google",
  "claude-local": "Claude Code (automatic)",
  "claude-code": "Claude chat (copy and paste)",
};
export function modelLabel(source: ModelSource) {
  if (source.provider !== "claude-code" && source.provider !== "claude-local" || source.model.startsWith("claude-")) return source.model;
  return source.model.charAt(0).toUpperCase() + source.model.slice(1);
}

export function sourceLabel(source: ModelSource) {
  if (source.provider === "claude-code") {
    return source.handoff === "manual"
      ? "Pasted reply · " + modelLabel(source) + " requested · model unverified"
      : "Claude " + modelLabel(source);
  }
  if (source.provider === "claude-local") return (source.model.startsWith("claude-") ? "" : "Claude ") + modelLabel(source) + " · Claude Code";
  return source.model + " · " + providerNames[source.provider];
}

export function optionLabel(source: ModelSource) {
  return source.provider === "claude-code" ? "Claude " + modelLabel(source) + " · Copy and paste"
    : source.provider === "claude-local" ? sourceLabel(source) : source.model;
}

// Studio never signs in or out of Claude Code. Each state has one next step
// that the operator takes in Claude Code itself.
export function claudeCodeState(connection?: ProviderConnection): {
  label: string; next?: string; command?: string; install?: boolean;
} {
  if (!connection) return { label: "Status unavailable", next: "Refresh status to check Claude Code." };
  if (!connection.installed || connection.refusal === "REFUSE_NOT_INSTALLED") return {
    label: "Not installed", next: "Install Claude Code on this computer, then refresh status.", install: true,
  };
  if (connection.refusal === "REFUSE_CLI_VERSION") return {
    label: "Update needed", next: "Run this command in a terminal, then refresh status.", command: "claude update",
  };
  if (connection.refusal === "REFUSE_SIGNED_OUT") return {
    label: "Signed out", next: "Run this command in a terminal and sign in, then refresh status.", command: "claude auth login",
  };
  if (connection.refusal === "REFUSE_AUTH_POLICY") return {
    label: "Account not supported", next: "Studio can’t use this sign-in. Run this command in a terminal and choose a Claude account, then refresh status.",
    command: "claude auth login",
  };
  if (connection.refusal || !connection.signed_in) return {
    label: "Not working", next: providerError(connection.refusal ?? "", "claude-local") ?? "Studio couldn’t check Claude Code. Refresh status to try again.",
  };
  return { label: "Ready" };
}

export function billingNote(connection?: ProviderConnection) {
  return connection?.billing === "subscription" ? "Uses your Claude subscription."
    : connection?.billing === "api" ? "Uses the API key set up in Claude Code. You pay for each request." : "";
}

export function sampleCost(connection?: ProviderConnection) {
  return connection?.billing === "api" ? "is also billed to that API key" : "may use quota";
}

// Offer the same kind of model in copy and paste, which lists only the short
// names. The user decides whether to switch.
export function pasteAlternative(catalog: ModelCatalog | null, value: string) {
  let key: unknown;
  try { key = JSON.parse(value); } catch { return undefined; }
  if (!Array.isArray(key) || key[0] !== "managed" || key[1] !== "claude-local") return undefined;
  const choices = availableModels(catalog).filter(item => item.provider === "claude-code");
  return choices.find(item => String(key[2]).split("-").includes(item.model)) ?? choices[0];
}

export function isManagedProvider(provider: string): provider is ManagedProvider {
  return managedProviders.some(id => id === provider);
}

export function exactSelection({ provider, model, choice, revision }: ManagedSelection): ManagedSelection {
  return { provider, model, choice, revision };
}

export function managedKey(model: ModelSource, revision?: string) {
  return JSON.stringify(["managed", model.provider, model.model, revision ?? null]);
}
export function legacyKey(provider: string) {
  return JSON.stringify(["legacy", provider]);
}

export function availableModels(catalog: ModelCatalog | null): CatalogModel[] {
  return catalog?.providers.flatMap(connection =>
    (connection.provider === "claude-code" ? connection.handoff : connection.installed && connection.signed_in && !connection.login_pending)
      ? connection.models.filter(model => model.provider === connection.provider)
      : [],
  ) ?? [];
}

export function resolveModel(catalog: ModelCatalog | null, legacy: LegacyModel[], picked: string | null, fallback?: string) {
  const models = availableModels(catalog);
  const defaultModel = catalog?.default;
  let value = picked ?? "";
  if (picked === null) {
    if (defaultModel) {
      const current = models.find(candidate => candidate.provider === defaultModel.provider && candidate.model === defaultModel.model);
      value = current ? managedKey(current, current.revision) : managedKey(defaultModel);
    } else if (fallback) {
      value = legacyKey(fallback);
    }
  }
  const model = models.find(candidate => managedKey(candidate, candidate.revision) === value);
  const configured = legacy.find(candidate => legacyKey(candidate.id) === value);
  return { value, model, configured, unavailable: Boolean(value && !model && !configured?.available) };
}

export function selectionPayload(resolved: ReturnType<typeof resolveModel>) {
  if (resolved.model) return exactSelection(resolved.model);
  if (resolved.configured?.available) return { provider: resolved.configured.id };
  return undefined;
}

export function verifiedAuthorizationUrl(provider: ManagedProvider, value: string) {
  const message = "The provider returned an unsupported sign-in address.";
  if (provider === "claude-code" || provider === "claude-local") throw new Error(message);
  let url: URL;
  try { url = new URL(value); } catch { throw new Error(message); }
  const origins = provider === "gemini" ? ["https://accounts.google.com"] : ["https://auth.openai.com", "https://chatgpt.com"];
  if (!origins.includes(url.origin) || url.username || url.password) throw new Error(message);
  return url.href;
}

function claudeCodeError(code: string) {
  switch (code) {
    case "REFUSE_NOT_INSTALLED": return "Claude Code isn’t installed on this computer. Install it, then refresh status in AI settings.";
    case "REFUSE_CLI_VERSION": return "Claude Code needs an update. Run “claude update” in a terminal, then refresh status in AI settings.";
    case "REFUSE_SIGNED_OUT":
    case "REFUSE_AUTH_EXPIRED": return "Claude Code is signed out. Run “claude auth login” in a terminal, then refresh status in AI settings.";
    case "REFUSE_AUTH_POLICY": return "Studio can’t use this Claude Code sign-in. Run “claude auth login” in a terminal and choose a Claude account, then refresh status in AI settings.";
    case "REFUSE_ACCOUNT_CHANGED": return "The Claude Code account changed. Refresh status in AI settings and choose the model again.";
    case "REFUSE_QUOTA":
    case "REFUSE_RATE_LIMIT": return "Your Claude account reached its usage limit. Try again later or choose another model.";
    case "REFUSE_TIMEOUT": return "Claude Code took too long to answer. Try again when ready.";
    case "REFUSE_LAUNCH": return "Claude Code couldn’t start. Check that it opens in a terminal, then try again.";
    case "REFUSE_CONNECTION_LOST": return "Claude Code couldn’t finish the request. Check your internet connection and try again.";
    case "REFUSE_MANAGED_SETTINGS":
    case "REFUSE_TOOL_ISOLATION": return "Claude Code loaded extra settings or tools, so Studio didn’t use its reply. Your company’s settings may cause this.";
    case "REFUSE_TURN_INPUT": return "This request is too large for Claude Code. Shorten it and try again.";
    case "REFUSE_PROTOCOL":
    case "REFUSE_RESPONSE_SIZE": return "Studio couldn’t read Claude Code’s reply. Try again.";
    default: return undefined;
  }
}

export function providerError(code: string, provider?: string): string | undefined {
  const specific = provider === "claude-local" ? claudeCodeError(code) : undefined;
  if (specific) return specific;
  switch (code) {
    case "REFUSE_CLAUDE_CANCEL_PENDING": return "We couldn’t confirm the cancellation. Your draft is still here.";
    case "REFUSE_CLAUDE_CANCELLED": return "Cancelled. Your work is still here.";
    case "REFUSE_CLAUDE_RESULT": return "We couldn’t read the full reply. Copy the whole answer from Claude and try again.";
    case "REFUSE_CLAUDE_SIZE": return "That reply is too long. Ask Claude for a shorter version in the same format.";
    case "REFUSE_HANDOFF_EXPIRED": return "The request changed. Keep a copy of your reply, then start again with a new prompt.";
    case "REFUSE_GEMINI_SESSION": return "Use the tab where you linked Google. If you closed it, restart the dashboard or wait for sign-in to expire.";
    case "REFUSE_GEMINI_CLIENT": return "Choose the JSON for a Google Desktop app OAuth client.";
    case "REFUSE_GEMINI_CONFIG": return "The configured Gemini client is unavailable or invalid. Ask the desktop owner to check it.";
    case "REFUSE_GEMINI_MANAGED": return "Gemini setup is managed by this installation.";
    case "REFUSE_GEMINI_EXISTS": return "A Gemini client is already installed. Refresh status to use it.";
    case "REFUSE_GEMINI_INSTALL": return "Studio could not save the Gemini client privately. Check your home folder permissions.";
    case "REFUSE_GEMINI_OWNER": return "The desktop owner did not approve this installation. Wait 15 seconds before trying again.";
    case "REFUSE_GEMINI_DESKTOP": return "Desktop confirmation is unavailable. Ask the owner to configure the Gemini client on the host.";
    case "REFUSE_LOGIN_FAILED": return "Sign-in was cancelled or could not finish. Try linking the account again.";
    case "REFUSE_BACKEND_BUSY": return "Studio is busy. Try again when the current request finishes.";
    case "REFUSE_NOT_INSTALLED":
    case "REFUSE_PROVIDER_SETUP": return "Provider setup is required. Open AI connections for setup details.";
    case "REFUSE_LOGIN_PENDING": return "Sign-in is in progress. Finish or cancel it in AI connections.";
    case "REFUSE_LOGIN_MISSING": return "The sign-in session ended. Start sign-in again.";
    case "REFUSE_SIGNED_OUT":
    case "REFUSE_AUTH_POLICY":
    case "REFUSE_ACCOUNT_CHANGED":
    case "REFUSE_AUTH_EXPIRED": return "This sign-in expired or changed. Refresh or reconnect in AI connections.";
    case "REFUSE_MODEL":
    case "REFUSE_MODEL_CHANGED":
    case "REFUSE_SELECTION":
    case "REFUSE_CHOICE":
    case "REFUSE_REVISION":
    case "REFUSE_PROVIDER": return "The selected model changed or is unavailable. Refresh AI connections and choose the model again.";
    case "REFUSE_RATE_LIMIT":
    case "REFUSE_QUOTA": return "The provider reached its usage limit. Check your account or choose another model.";
    case "REFUSE_TIMEOUT": return "The provider timed out. Try again when ready.";
    default: return undefined;
  }
}
