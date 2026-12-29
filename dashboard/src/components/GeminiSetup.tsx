import { useState } from "react";
import type { AIConnectionState } from "./AIConnections";
import { geminiSetupRequest } from "@/lib/geminiSetup";
import { providerError } from "@/lib/modelSelection";

export function GeminiSetup({ setup }: { setup: AIConnectionState }) {
  const [file, setFile] = useState<File>();
  const [consent, setConsent] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string>();
  const disabled = reading || setup.busy;

  if (setup.organization !== "default") {
    return <p className="text-xs text-secondary">The desktop owner can enable Gemini in the default organization’s AI settings.</p>;
  }

  async function install() {
    if (!file || !consent || disabled) return;
    setReading(true);
    setError(undefined);
    try {
      const request = await geminiSetupRequest(file, consent);
      await setup.update("provider/gemini/setup", request);
    } catch {
      setError(providerError("REFUSE_GEMINI_CLIENT"));
    } finally {
      setReading(false);
    }
  }

  return <details className="rounded-control border border-border bg-page p-3 text-xs">
    <summary className="rr-focus cursor-pointer font-semibold">Set up Gemini for this desktop</summary>
    <div className="mt-3 space-y-3 leading-5">
      <p>Set this up once for your desktop. If your administrator already configured Gemini, refresh status instead.</p>
      <ol className="list-decimal space-y-1 pl-4">
        <li><a className="underline" href="https://console.cloud.google.com/flows/enableapi?apiid=generativelanguage.googleapis.com"
          target="_blank" rel="noopener noreferrer">Enable the Gemini API</a> for your Google Cloud project.</li>
        <li><a className="underline" href="https://ai.google.dev/gemini-api/docs/oauth"
          target="_blank" rel="noopener noreferrer">Configure consent</a>. If the app is in testing, add your Google account to the test audience.</li>
        <li>Check that your account can <a className="underline" href="https://docs.cloud.google.com/docs/quotas/set-quota-project"
          target="_blank" rel="noopener noreferrer">use the project’s quota</a>. API requests may incur charges.</li>
        <li>In <a className="underline" href="https://console.cloud.google.com/auth/clients" target="_blank"
          rel="noopener noreferrer">Google Auth Platform</a>, create a <strong>Desktop app</strong> OAuth client and download its JSON.</li>
      </ol>
      <label className="block font-medium">
        Google client JSON
        <input type="file" accept=".json,application/json" disabled={disabled}
          className="rr-focus mt-1 block w-full min-w-0 max-w-full text-xs file:mr-2 file:rounded-control file:border file:border-border file:bg-surface file:px-2 file:py-1"
          onChange={event => { setFile(event.target.files?.[0]); setConsent(false); setError(undefined); }} />
      </label>
      <label className="flex items-start gap-2">
        <input type="checkbox" className="rr-focus mt-1" checked={consent} disabled={disabled || !file}
          onChange={event => setConsent(event.target.checked)} />
        Allow RealityRode to save this client privately in my home folder for all organizations on this desktop.
      </label>
      <button type="button" className="rr-focus rounded-control bg-accent px-3 py-1.5 font-medium text-white disabled:opacity-50"
        onClick={() => void install()} disabled={disabled || !file || !consent}>Install Gemini client</button>
      {reading && <p role="status">Check the project and client ID in the desktop confirmation window. It closes after 45 seconds.</p>}
      {error && <p role="alert" className="text-warn">{error}</p>}
    </div>
  </details>;
}
