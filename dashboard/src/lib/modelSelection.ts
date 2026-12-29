export const managedProviders = ["codex-local", "gemini", "claude-code"] as const;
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
  models: CatalogModel[];
};
export type ModelCatalog = { ok: true; providers: ProviderConnection[]; default: ModelSource | null };
export type LegacyModel = { id: string; label: string; available: boolean; local?: boolean };

export const providerNames: Record<ManagedProvider, string> = {
  "codex-local": "Codex · ChatGPT",
  gemini: "Gemini · Google",
  "claude-code": "Claude · Copy and paste",
};
export function modelLabel(source: ModelSource) {
  if (source.provider !== "claude-code") return source.model;
  return source.model.charAt(0).toUpperCase() + source.model.slice(1);
}

export function sourceLabel(source: ModelSource) {
  if (source.provider === "claude-code") {
    return source.handoff === "manual"
      ? "Pasted reply · " + modelLabel(source) + " requested · model unverified"
      : "Claude " + modelLabel(source);
  }
  return source.model + " · " + providerNames[source.provider];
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
  if (provider === "claude-code") throw new Error(message);
  let url: URL;
  try { url = new URL(value); } catch { throw new Error(message); }
  const origins = provider === "gemini" ? ["https://accounts.google.com"] : ["https://auth.openai.com", "https://chatgpt.com"];
  if (!origins.includes(url.origin) || url.username || url.password) throw new Error(message);
  return url.href;
}

export function providerError(code: string) {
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
