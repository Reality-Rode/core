import { Page } from "@/components/shell";

export function SettingsPage() {
  return (
    <Page title="Settings" lede="Local dashboard. No mock tenants or billed environments.">
      <p className="text-sm text-secondary">
        Data is read from <code className="num">/data/*.json</code> produced by{" "}
        <code className="num">python -m pipeline.export_ui</code>. This app does not ship demo agents
        or traces.
      </p>
    </Page>
  );
}
