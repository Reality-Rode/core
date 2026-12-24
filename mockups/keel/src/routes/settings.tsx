import { createFileRoute } from "@tanstack/react-router";
import * as Slider from "@radix-ui/react-slider";
import * as Switch from "@radix-ui/react-switch";
import { AppShell } from "@/components/shell";
import { PageHeader } from "@/components/ui";
import { GATE_LABEL, SCORERS, evalCases, scorerRate, type ScorerKey } from "@/lib/data";
import { pct } from "@/lib/format";
import { useUi, type Density, type NoticePrefs } from "@/lib/store";

export const Route = createFileRoute("/settings")({
  head: () => ({ meta: [{ title: "Settings · Keel" }] }),
  component: SettingsPage,
});

const MEMBERS = [
  { name: "Maya Chen", role: "Reliability", access: "Owner" },
  { name: "Jonah Adeyemi", role: "Support ops", access: "Admin" },
  { name: "Priya Nair", role: "Billing", access: "Editor" },
  { name: "Ellis Ward", role: "Platform", access: "Viewer" },
];

function SettingsPage() {
  return (
    <AppShell>
      <Settings />
    </AppShell>
  );
}

function Settings() {
  const density = useUi((s) => s.density);
  const setDensity = useUi((s) => s.setDensity);
  const gates = useUi((s) => s.gates);
  const setGate = useUi((s) => s.setGate);
  const notices = useUi((s) => s.notices);
  const setNotice = useUi((s) => s.setNotice);

  return (
    <div className="mx-auto w-full max-w-3xl px-6 py-6 md:px-8 md:py-8">
      <PageHeader
        title="Settings"
        lede="Gates, density, and who can see the fleet. Changes stay on this device."
      />
      <Section title="Appearance" body="Comfortable is the default. Compact shortens tables on the inspection screens.">
        <fieldset>
          <legend className="sr-only">Density</legend>
          {(
            [
              ["comfortable", "Comfortable", "48px rows"],
              ["compact", "Compact", "36px rows"],
            ] as const
          ).map(([id, label, hint]) => (
            <label key={id} className="mb-2 flex items-center gap-3 text-sm last:mb-0">
              <input
                type="radio"
                name="density"
                checked={density === id}
                onChange={() => setDensity(id as Density)}
              />
              <span>
                {label}
                <span className="block text-kicker text-muted">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
      </Section>
      <Section
        title="CI gates"
        body="The eval banner fails when a scored dimension drops under its gate. The measured rate is the current production suite."
      >
        <ul className="space-y-4">
          {SCORERS.map((scorer) => {
            const measured = scorerRate(evalCases, scorer.key, "current");
            return (
              <li key={scorer.key}>
                <div className="mb-1 flex items-baseline justify-between gap-3 text-sm">
                  <span>{GATE_LABEL[scorer.key]}</span>
                  <span className="num text-secondary">
                    Measured {measured == null ? "—" : pct(measured, 0)} · gate {pct(gates[scorer.key], 0)}
                  </span>
                </div>
                <Slider.Root
                  min={50}
                  max={99}
                  step={1}
                  value={[Math.round(gates[scorer.key] * 100)]}
                  onValueChange={(value) => setGate(scorer.key as ScorerKey, (value[0] ?? 80) / 100)}
                  className="relative flex h-11 touch-none items-center"
                  aria-label={`${GATE_LABEL[scorer.key]} gate`}
                >
                  <Slider.Track className="relative h-1 grow bg-border">
                    <Slider.Range className="absolute h-full bg-accent" />
                  </Slider.Track>
                  <Slider.Thumb className="block size-4 border border-accent bg-surface" />
                </Slider.Root>
              </li>
            );
          })}
        </ul>
      </Section>
      <Section title="Alerts" body="The bell only lists the kinds you leave on.">
        <ul>
          {(
            [
              ["silent", "Silent failures"],
              ["ci", "CI gate changes"],
              ["stale", "Stale knowledge"],
            ] as const
          ).map(([key, label]) => (
            <li key={key} className="flex items-center justify-between gap-3 border-b border-border py-3 last:border-b-0">
              <span className="text-sm">{label}</span>
              <Switch.Root
                checked={notices[key as keyof NoticePrefs]}
                onCheckedChange={(value) => setNotice(key, value)}
                aria-label={label}
                className="relative h-5 w-9 shrink-0 rounded-full bg-border data-[state=checked]:bg-accent"
              >
                <Switch.Thumb className="block size-4 translate-x-0.5 rounded-full bg-surface transition-transform duration-150 data-[state=checked]:translate-x-4" />
              </Switch.Root>
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Members" body="Northwind production. Access is shown for the mock; it is not editable here.">
        <ul>
          {MEMBERS.map((member) => (
            <li key={member.name} className="flex items-center justify-between gap-3 border-b border-border py-3 last:border-b-0">
              <span>
                <span className="block text-sm font-medium">{member.name}</span>
                <span className="text-kicker text-muted">{member.role}</span>
              </span>
              <span className="text-sm text-secondary">{member.access}</span>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}

function Section({ title, body, children }: { title: string; body: string; children: React.ReactNode }) {
  return (
    <section className="mb-8 border border-border bg-surface">
      <header className="border-b border-border px-4 py-3">
        <h2 className="text-sm font-medium">{title}</h2>
        <p className="mt-1 text-sm text-secondary">{body}</p>
      </header>
      <div className="px-4 py-4">{children}</div>
    </section>
  );
}
