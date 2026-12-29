import { AIConnectionsShortcut, type AIConnectionState } from "@/components/AIConnections";
import { availableModels, modelLabel, legacyKey, managedKey, managedProviders, providerNames, type LegacyModel } from "@/lib/modelSelection";

export function ModelPicker({ setup, legacy = [], value, onChange, disabled, unavailable, label = "Model" }: {
  setup: AIConnectionState;
  legacy?: LegacyModel[];
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  unavailable: boolean;
  label?: string;
}) {
  const models = availableModels(setup.catalog);
  const model = models.find(item => managedKey(item, item.revision) === value);
  const missing = !model && !legacy.some(item => legacyKey(item.id) === value);
  return <div className="space-y-1.5">
    <div className="flex flex-wrap items-end gap-2">
      <label className="flex min-w-0 flex-col gap-1 text-xs font-medium">
        {label}
        <select
          className="rr-focus max-w-full rounded-control border border-border bg-page px-2.5 py-1.5 text-sm disabled:opacity-50"
          value={value} onChange={event => onChange(event.target.value)} disabled={disabled}
        >
          <option value="" disabled>{setup.busy ? "Checking connections…" : "Choose a model"}</option>
          {value && missing && <option value={value} disabled>Selected model unavailable</option>}
          {legacy.length > 0 && <optgroup label="Local and configured">
            {legacy.map(item => <option key={item.id} value={legacyKey(item.id)} disabled={!item.available}>
              {item.label}{item.available ? "" : " · Unavailable"}
            </option>)}
          </optgroup>}
          {managedProviders.map(provider => {
            const connectedModels = models.filter(item => item.provider === provider);
            return <optgroup label={providerNames[provider]} key={provider}>
              {connectedModels.length ? connectedModels.map(item =>
                <option key={managedKey(item, item.revision)} value={managedKey(item, item.revision)}>{item.provider === "claude-code" ? "Claude " + modelLabel(item) : item.model}</option>,
              ) : <option value={provider} disabled>{providerNames[provider]} · No available models</option>}
            </optgroup>;
          })}
        </select>
      </label>
      <AIConnectionsShortcut setup={setup} disabled={disabled} />
    </div>
    {setup.error && <p role="status" className="text-xs text-warn">{setup.error}</p>}
    {!setup.busy && unavailable && <p role="status" className="text-xs text-warn">
      Choose an available model or refresh its connection.
    </p>}
    {!setup.busy && !value && models.length === 0 && <p className="text-xs text-secondary">
      Check AI settings to choose an available model.
    </p>}
    {model?.provider === "claude-code" ? <p className="text-xs text-secondary">
      We’ll prepare a prompt for you to copy into Claude. Paste the reply here to review it.
    </p> : model && <p className="text-xs text-secondary">
      The first use of each response format sends a sample check that may use quota.
    </p>}
  </div>;
}
