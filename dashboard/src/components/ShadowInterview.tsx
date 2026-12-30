import { useEffect, useId, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, Check, Laptop, LoaderCircle, MessageCircle, Plus, Sparkles, Trash2, X } from "lucide-react";
import { studioRequest } from "@/lib/studioRequest";
import { providerError, resolveModel, selectionPayload, sourceLabel, type ModelSource } from "@/lib/modelSelection";
import { type AIConnectionState } from "@/components/AIConnections";
import { ModelPicker } from "@/components/ModelPicker";
import { checkInterviewDraft, isSafeLine, nextScenario, unansweredScenarios, type Preference, type Scenario } from "@/lib/shadowing";
import "./shadowInterview.css";

type ShadowInterviewProps = {
  organization: string;
  kind: "role" | "policy";
  targetId: string;
  markdown: string;
  initialBrief: string;
  connections: AIConnectionState;
  onClose: () => void;
  onApply: (preferences: Preference[]) => void;
};

const offlineScenarios = [{ id: "local", label: "On this device", available: true, local: true }];
type InterviewStep = "intro" | "question" | "review";

const triggerLimit = 160;
const preferenceLimit = 180;
const briefLimit = 500;

function needsBrief(kind: ShadowInterviewProps["kind"], targetId: string, markdown: string): boolean {
  const body = markdown.replace(/^\s*---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/, "").trim();
  const placeholder = kind === "role" ? `Role definition for ${targetId}.` : `Policy requirements for ${targetId}.`;
  const topic = targetId.toLowerCase().split(/[-_\s]+/).filter(Boolean);
  const genericWords = ["role", "policy", "new", "rule", "draft", "starter", "template", "untitled", "placeholder", "custom"];
  return (!body || body === placeholder) && topic.every((word) => genericWords.includes(word));
}

export function ShadowInterview({
  organization,
  kind,
  targetId,
  markdown,
  initialBrief,
  connections,
  onClose,
  onApply,
}: ShadowInterviewProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const request = useRef<AbortController | null>(null);
  const titleId = useId();
  const briefId = useId();
  const [step, setStep] = useState<InterviewStep>("intro");
  const [brief, setBrief] = useState(initialBrief.slice(0, briefLimit));
  const [picked, setPicked] = useState<string | null>(null);
  const [source, setSource] = useState<ModelSource>();
  const [pending, setPending] = useState(false);
  const selection = resolveModel(connections.catalog, offlineScenarios, picked, "local");
  const payload = selectionPayload(selection);
  const local = Boolean(selection.configured?.local);
  const [error, setError] = useState("");
  const [requestFailed, setRequestFailed] = useState(false);
  const [applyError, setApplyError] = useState("");
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [trail, setTrail] = useState<Scenario[]>([]);
  const [seen, setSeen] = useState<string[]>([]);
  const [position, setPosition] = useState(0);
  const [followUp, setFollowUp] = useState<Scenario["focus"]>();
  const [answers, setAnswers] = useState(new Map<string, Preference>());

  const current = trail[position];
  const briefRequired = needsBrief(kind, targetId, markdown);
  const another = nextScenario(scenarios, seen, followUp);
  const preferences = Array.from(answers.values());
  const normalizedTriggers = preferences.map(({ trigger }) => trigger.trim().replace(/\s+/g, " ").toLowerCase());
  const reviewRows = preferences.map((preference, index) => {
    const trigger = preference.trigger.trim();
    const line = preference.preference.trim();
    const triggerError = !isSafeLine(trigger, triggerLimit)
      ? "Enter a short, plain-text situation."
      : normalizedTriggers.indexOf(normalizedTriggers[index]) !== normalizedTriggers.lastIndexOf(normalizedTriggers[index])
        ? "Give each preference a different situation."
        : "";
    return { ...preference, triggerError, preferenceError: isSafeLine(line, preferenceLimit) ? "" : "Enter a short, plain-text preference." };
  });

  useEffect(() => {
    const modal = dialog.current;
    if (!modal) return;
    modal.showModal();
    return () => {
      request.current?.abort();
      modal.close();
    };
  }, []);

  useEffect(() => {
    heading.current?.focus();
  }, [step, current?.id]);

  function close() {
    request.current?.abort();
    dialog.current?.close();
    onClose();
  }

  async function start() {
    if (request.current || !payload || (!local && connections.busy)) return;
    setRequestFailed(false);
    const cleanBrief = brief.trim();
    if (!cleanBrief && briefRequired) {
      setError(`Add a short example or describe what this ${kind} should cover.`);
      return;
    }
    if (cleanBrief && !isSafeLine(cleanBrief, briefLimit)) {
      setError("Use one line of plain text for your example. Leave out links and sensitive details.");
      return;
    }

    try {
      checkInterviewDraft(markdown);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Check the draft before starting.");
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setPicked(selection.value);
    setPending(true);
    setError("");
    try {
      const result = await studioRequest<{ provider: string; scenarios: Scenario[]; source?: ModelSource }>(
        organization,
        "shadow/scenarios",
        { kind, target_id: targetId, artifact_markdown: markdown, brief: cleanBrief, ...payload },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      if (local ? result.provider !== "local" : !result.source || result.source.provider !== selection.model?.provider ||
        result.source.model !== selection.model.model) throw new Error("REFUSE_RESULT");
      const available = unansweredScenarios(markdown, result.scenarios);
      const first = nextScenario(available, []);
      if (!first) {
        setError("These decisions are already in your draft. Try another example.");
        return;
      }
      setSource(result.source);
      setScenarios(available);
      setTrail([first]);
      setSeen([first.id]);
      setStep("question");
    } catch (reason) {
      if (!controller.signal.aborted) {
        const message = reason instanceof Error ? reason.message : "";
        setRequestFailed(true);
        switch (message) {
          case "REFUSE_RESULT":
            setError("The scenarios failed validation. Try a different example or start on this device.");
            break;
          case "REFUSE_JOB_EXPIRED":
            setError("The saved scenario request expired. Start again to prepare a fresh set.");
            break;
          case "REFUSE_JOB_OFFLINE":
            setError("Studio lost contact with the scenario job. Check the local connection, then use the same example and model to try again.");
            break;
          case "REFUSE_BACKEND_BUSY":
            setError("The local Studio worker is busy. Try again when the current request finishes.");
            break;
          default:
            setError(providerError(message, selection.model?.provider) ?? (local
              ? "Couldn't prepare scenarios. Check the draft and try again."
              : "Couldn't prepare scenarios. Check the connection or try on this device."));
        }
      }
    } finally {
      if (request.current === controller) request.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  function showAnother(scenario: Scenario) {
    setPosition(trail.length);
    setTrail([...trail, scenario]);
    setSeen([...seen, scenario.id]);
    setStep("question");
  }

  function respond(preference?: string, focus?: Scenario["focus"]) {
    const id = current.id;
    const nextAnswers = new Map(answers);
    if (preference) nextAnswers.set(id, { id, trigger: answers.get(id)?.trigger ?? current.trigger, preference });
    else nextAnswers.delete(id);
    setAnswers(nextAnswers);
    setApplyError("");
    setFollowUp(focus);

    const next = nextScenario(scenarios, seen, focus);
    const previouslyShown = trail[position + 1];
    if (previouslyShown) {
      if (seen.length < 3 && !answers.has(previouslyShown.id) && next && next.focus === focus) {
        setTrail(trail.map((scenario, index) => index === position + 1 ? next : scenario));
        setSeen([...seen, next.id]);
      }
      setPosition(position + 1);
      return;
    }
    if (seen.length < 3 && next) showAnother(next);
    else setStep("review");
  }

  function updatePreference(id: string, field: "trigger" | "preference", value: string) {
    const existing = answers.get(id);
    if (!existing) return;
    setAnswers(new Map(answers).set(id, { ...existing, [field]: value }));
    setApplyError("");
  }

  function removePreference(id: string) {
    const remaining = new Map(answers);
    remaining.delete(id);
    setAnswers(remaining);
    setApplyError("");
    heading.current?.focus();
  }

  const canApply = reviewRows.length > 0 && reviewRows.every((row) => !row.triggerError && !row.preferenceError);

  function apply() {
    if (!canApply) return;
    try {
      onApply(preferences.map(({ id, trigger, preference }) => ({ id, trigger: trigger.trim(), preference: preference.trim() })));
    } catch (reason) {
      setApplyError(reason instanceof Error ? reason.message : "Couldn't add preferences. Review the draft and try again.");
    }
  }

  return (
    <dialog
      ref={dialog}
      className="shadow-interview"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); close(); }}
    >
      <header className="shadow-interview__bar">
        <div className="shadow-interview__name"><MessageCircle aria-hidden="true" size={18} /> Shadowing</div>
        <button type="button" className="shadow-interview__icon" onClick={close} aria-label="Close Shadowing">
          <X aria-hidden="true" size={21} />
        </button>
      </header>

      {step === "intro" && (
        <form className="shadow-interview__body shadow-interview__enter" onSubmit={(event) => { event.preventDefault(); void start(); }}>
          <h2 id={titleId} ref={heading} tabIndex={-1}>How would you handle it?</h2>
          <p>Talk through a few everyday decisions for this {kind}. Keep the preferences you want to add to the draft.</p>
          <fieldset disabled={pending} aria-busy={pending} className="min-w-0">
            <div className="shadow-interview__intro-field">
              <label htmlFor={briefId}>Give us a situation to start with {!briefRequired && <span>(optional)</span>}</label>
              <input
                id={briefId}
                type="text"
                value={brief}
                maxLength={briefLimit}
                aria-required={briefRequired}
                disabled={pending}
                className="disabled:opacity-50"
                placeholder={kind === "role" ? "A playtest finds a visual issue just before a demo" : "A refund request arrives just outside the usual window"}
                onChange={(event) => { setBrief(event.target.value); setError(""); }}
              />
            </div>
            <div className="mt-3 space-y-2">
              <ModelPicker setup={connections} legacy={offlineScenarios} value={selection.value}
                onChange={value => { setPicked(value); setError(""); }} disabled={pending} unavailable={selection.unavailable} failed={requestFailed && Boolean(error)} />
              {selection.model && <p className="text-xs">
                {selection.model.provider === "claude-code" ? "The prompt includes approved draft details and your example."
                  : <>Scenario generation sends approved details from the draft and your example to {sourceLabel(selection.model)}.</>} Your answers stay here.
              </p>}
              <button type="submit" className="shadow-interview__primary" disabled={pending || !payload || (!local && connections.busy)}>
                {local ? <Laptop aria-hidden="true" size={17} /> : <Sparkles aria-hidden="true" size={17} />}
                {local ? "Start on this device" : selection.model?.provider === "claude-code" ? "Ask Claude" : "Generate scenarios"} <ArrowRight aria-hidden="true" size={17} />
              </button>
            </div>
          </fieldset>
          {pending && (
            <div>
              <p className="shadow-interview__status" role="status"><LoaderCircle size={16} aria-hidden="true" /> Preparing scenarios…</p>
              {selection.model?.provider !== "claude-code" && <p className="mt-1 text-xs">If you close Shadowing, reopen it with the same example and model to reconnect.</p>}
            </div>
          )}
          {error && <p className="shadow-interview__error" role="alert">{error}</p>}
        </form>
      )}

      {step === "question" && (
        <>
          <div className="shadow-interview__body shadow-interview__enter" key={current.id}>
            <h2 id={titleId} ref={heading} tabIndex={-1}>{current.title}</h2>
            <p>{current.situation}</p>
            {source && <p className="text-xs">{source.handoff ? "" : "Scenarios by "}{sourceLabel(source)}</p>}
            <div className="shadow-interview__choices">
              {current.choices.map((choice) => (
                <button type="button" className="shadow-interview__choice" key={choice.label} onClick={() => respond(choice.preference, choice.next)}>
                  {choice.label}
                  {answers.get(current.id)?.preference === choice.preference
                    ? <Check aria-label="Saved choice" size={17} />
                    : <ArrowRight aria-hidden="true" size={17} />}
                </button>
              ))}
            </div>
            <CustomAnswer saved={answers.get(current.id)?.preference} onAnswer={respond} />
          </div>
          <footer className="shadow-interview__footer">
            <div className="shadow-interview__navigation">
              <button type="button" className="shadow-interview__text" disabled={position === 0} onClick={() => setPosition(position - 1)}>
                <ArrowLeft aria-hidden="true" size={16} /> Back
              </button>
              <button type="button" className="shadow-interview__text" onClick={() => respond()}>Skip</button>
            </div>
            <button type="button" className="shadow-interview__secondary" onClick={() => setStep("review")}>Review &amp; finish</button>
          </footer>
        </>
      )}

      {step === "review" && (
        <>
          <div className="shadow-interview__body shadow-interview__enter">
            <h2 id={titleId} ref={heading} tabIndex={-1}>Review your preferences</h2>
            {source && <p className="text-xs">{source.handoff ? "" : "Scenarios by "}{sourceLabel(source)}</p>}
            {reviewRows.length ? (
              <>
                <p>Check each example against your rules. Edit or remove anything that doesn’t fit.</p>
                <div className="shadow-interview__review-list">
                  {reviewRows.map((row) => (
                    <fieldset key={row.id} className="shadow-interview__review-card">
                      <legend>{scenarios.find(({ id }) => id === row.id)?.title}</legend>
                      <ReviewField label="Situation" value={row.trigger} maxLength={triggerLimit} error={row.triggerError}
                        onChange={(value) => updatePreference(row.id, "trigger", value)} />
                      <ReviewField label="Preference" value={row.preference} maxLength={preferenceLimit} error={row.preferenceError}
                        onChange={(value) => updatePreference(row.id, "preference", value)} />
                      <button type="button" className="shadow-interview__text shadow-interview__remove" onClick={() => removePreference(row.id)}>
                        <Trash2 aria-hidden="true" size={15} /> Remove
                      </button>
                    </fieldset>
                  ))}
                </div>
              </>
            ) : <p>You haven’t kept any preferences yet.</p>}
            {another && (
              <button type="button" className="shadow-interview__secondary shadow-interview__another" onClick={() => showAnother(another)}>
                <Plus aria-hidden="true" size={17} /> Try one more scenario
              </button>
            )}
          </div>
          <footer className="shadow-interview__footer">
            {applyError && <p className="shadow-interview__error" role="alert">{applyError}</p>}
            <button type="button" className="shadow-interview__text" onClick={() => setStep("question")}>
              <ArrowLeft aria-hidden="true" size={16} /> Back
            </button>
            {reviewRows.length ? (
              <button type="button" className="shadow-interview__primary" disabled={!canApply} onClick={apply}>
                <Check aria-hidden="true" size={17} /> Add to draft
              </button>
            ) : <button type="button" className="shadow-interview__secondary" onClick={close}>Exit Shadowing</button>}
          </footer>
        </>
      )}
    </dialog>
  );
}

function CustomAnswer({ saved, onAnswer }: { saved?: string; onAnswer: (preference: string) => void }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(saved ?? "");
  const input = useRef<HTMLInputElement>(null);
  const safe = isSafeLine(value.trim(), preferenceLimit);

  useEffect(() => {
    if (open) input.current?.focus();
  }, [open]);

  return open ? (
    <form className="shadow-interview__custom" onSubmit={(event) => { event.preventDefault(); if (safe) onAnswer(value.trim()); }}>
      <label>
        What would you do?
        <input ref={input} type="text" value={value} maxLength={preferenceLimit} onChange={(event) => setValue(event.target.value)} />
      </label>
      {value.trim() && !safe && <p className="shadow-interview__error" role="status">Use a short, plain-text answer.</p>}
      <button type="submit" className="shadow-interview__secondary" disabled={!safe}>Use my answer <ArrowRight aria-hidden="true" size={16} /></button>
    </form>
  ) : <button type="button" className="shadow-interview__text shadow-interview__custom-link" onClick={() => setOpen(true)}>Write my own answer</button>;
}

function ReviewField({ label, value, maxLength, error, onChange }: {
  label: string;
  value: string;
  maxLength: number;
  error: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="shadow-interview__review-field">
      <label htmlFor={id}>{label}</label>
      <textarea id={id} value={value} rows={2} maxLength={maxLength} aria-invalid={Boolean(error)}
        aria-describedby={error ? `${id}-error` : undefined} onChange={(event) => onChange(event.target.value)} />
      {error && <p id={`${id}-error`} className="shadow-interview__error">{error}</p>}
    </div>
  );
}
