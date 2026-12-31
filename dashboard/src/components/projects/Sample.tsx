import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { isAuthoringAvailable } from "@/lib/api";
import { activeRun, previewTitle, SAMPLE_RULE, sampleNote, stopsSample, type Preview, type PreviewVersion, type SampleMessage, type SampleRun } from "@/lib/showcase";
import { studioRequest } from "@/lib/studioRequest";
import { primaryClass } from "./shared";

// Only the dashboard's own tabs can use this. A sample has no access to it.
const CHANNEL = "rr-sample";

const endRun = (organization: string, run: string) => {
  // The server also ends a run when another one starts, so a lost request does no harm.
  studioRequest(organization, "sample", { action: "stop", run }).catch(() => {});
};

export function useSample(organization: string, preview: Preview, version: PreviewVersion) {
  const [running, setRunning] = useState<SampleRun | null>(null);
  const [starting, setStarting] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const runButton = useRef<HTMLButtonElement>(null);
  const stopButton = useRef<HTMLButtonElement>(null);
  const channel = useRef<BroadcastChannel | null>(null);
  const attempt = useRef(0);
  const active = activeRun(running, version);
  const isSample = preview.kind === "sample";

  // Returns once the frame is gone. The server hears about it right after.
  function stop(words = "") {
    attempt.current += 1;
    flushSync(() => {
      setRunning(null);
      setStarting(false);
      setNotice(words);
    });
  }

  // However a run ends, its frame has left the page by the time this cleanup runs.
  useEffect(() => active ? () => endRun(organization, active.run) : undefined, [active, organization]);
  useEffect(() => { if (running && !active) setRunning(null); }, [running, active]);
  useEffect(() => () => {
    attempt.current += 1;
    setStarting(false);
    setNotice("");
    setError("");
  }, [version.sha, version.stored]);

  const current = useRef({ active, stop });
  useLayoutEffect(() => { current.current = { active, stop }; });
  useEffect(() => {
    if (!isSample) return;
    const leave = () => current.current.stop();
    window.addEventListener("pagehide", leave);
    const tabs = new BroadcastChannel(CHANNEL);
    channel.current = tabs;
    tabs.onmessage = event => {
      if (current.current.active && stopsSample(event.data, preview.id)) current.current.stop("Stopped, because of a change in another tab.");
    };
    return () => {
      window.removeEventListener("pagehide", leave);
      channel.current = null;
      tabs.close();
    };
  }, [isSample, preview.id]);

  // Run and Stop replace each other, so focus moves along unless it is somewhere else.
  const mounted = useRef(false);
  useLayoutEffect(() => {
    const focused = document.activeElement;
    if (mounted.current && !starting && (!focused || focused === document.body || focused instanceof HTMLDialogElement)) {
      (active ? stopButton : runButton).current?.focus();
    }
    mounted.current = true;
  }, [active, starting]);

  async function start() {
    const own = ++attempt.current;
    setStarting(true);
    setNotice("");
    setError("");
    try {
      const reply = await studioRequest<{ run: string; url: string }>(organization, "sample", { action: "run", id: preview.id, sha: version.sha });
      // Closed, removed or changed to another version in the meantime.
      if (own !== attempt.current) return endRun(organization, reply.run);
      channel.current?.postMessage({ type: "run" } satisfies SampleMessage);
      setRunning({ run: reply.run, url: reply.url, sha: version.sha });
    } catch (failure) {
      if (own === attempt.current) setError(failure instanceof Error ? failure.message : "Could not run this sample. Try again.");
    }
    if (own === attempt.current) setStarting(false);
  }

  return {
    active, starting, notice, error, runButton, stopButton, start, stop,
    removed: () => channel.current?.postMessage({ type: "removed", id: preview.id } satisfies SampleMessage),
  };
}

export function Sample({ preview, version, sample, disabled }: {
  preview: Preview; version: PreviewVersion; sample: ReturnType<typeof useSample>; disabled: boolean;
}) {
  const { active, starting, notice, error, runButton, start } = sample;
  const note = sampleNote(version, isAuthoringAvailable());
  if (note) return <p className="grid min-h-40 place-items-center rounded-control border border-border bg-page p-4 text-center text-sm text-secondary">{note}</p>;
  // The key gives every run a frame of its own.
  return <div className="flex flex-col gap-2">
    {active ? <iframe key={active.run} src={active.url} title={`Sample: ${previewTitle(preview)}`} sandbox="allow-scripts" allow="" referrerPolicy="no-referrer"
      className="h-[60dvh] w-full rounded-control border border-border bg-white" />
      : <div className="grid min-h-40 place-items-center content-center gap-3 rounded-control border border-border bg-page p-4 text-center">
        <button ref={runButton} type="button" className={primaryClass} disabled={starting || disabled} onClick={() => void start()}>
          {starting ? "Starting…" : "Run"}</button>
        <p className="text-sm text-secondary">{SAMPLE_RULE}</p>
      </div>}
    <p role="status" className="text-sm text-secondary">{notice}</p>
    {error && <p role="alert" className="text-sm text-fail">{error}</p>}
  </div>;
}
