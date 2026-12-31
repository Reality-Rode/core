import { useEffect, useRef, useState } from "react";
import { changePhoneAccess, loadPhoneAccess, type PhoneAccessStatus } from "@/lib/api";

const button = "rr-focus min-h-10 rounded-control border border-border bg-surface px-3 py-2 text-sm font-semibold hover:bg-page disabled:opacity-50";
const day = (value: number) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(value);

export function PhoneAccess() {
  const [status, setStatus] = useState<PhoneAccessStatus>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // An answer to an older request must not replace a newer one.
  const latest = useRef(0);
  const waiting = Boolean(status?.pairing);
  const enabled = Boolean(status?.enabled);

  useEffect(() => {
    const controller = new AbortController();
    const load = () => {
      const request = ++latest.current;
      loadPhoneAccess(controller.signal).then(next => { if (request === latest.current) setStatus(next); })
        .catch(reason => { if (!controller.signal.aborted && request === latest.current) setError(String(reason?.message ?? reason)); });
    };
    load();
    // Notice when the phone has used a code, and when the computer changes networks.
    const timer = waiting || enabled ? setInterval(load, waiting ? 2000 : 30_000) : undefined;
    return () => { controller.abort(); clearInterval(timer); };
  }, [waiting, enabled]);

  const change = async (request: Parameters<typeof changePhoneAccess>[0]) => {
    setBusy(true);
    setError("");
    latest.current += 1;
    try {
      const next = await changePhoneAccess(request);
      latest.current += 1;
      setStatus(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const open = Boolean(status?.url);
  return <section className="my-5 space-y-3 rounded-2xl border border-border bg-surface p-5 text-sm shadow-sm sm:p-6" aria-labelledby="phone-approvals">
    <h2 id="phone-approvals" className="text-base font-semibold">Approve proposals from your phone</h2>
    <p className="max-w-2xl text-secondary">Opens a separate page on your home network where a phone you connect can read, approve and reject proposals from
      every organization. The rest of the dashboard stays on this computer.</p>
    {(error || status?.error) && <p role="alert" className="text-fail">{error || status?.error}</p>}
    {status?.unsaved && <p role="alert" className="max-w-2xl text-fail">Your last change works now but could not be saved. The dashboard keeps trying. If you
      restart it before this message is gone, a phone you disconnected could get back in.</p>}
    {!status ? !error && <p role="status" className="text-secondary">Loading…</p> : <>
      {status.enabled && !open && !status.error && <p className="max-w-2xl text-secondary">{status.address
        ? `The page opens only where this computer has the address ${status.address}. It doesn’t have it right now. The page comes back when it does.`
        : status.others.length ? "Choose where to open the page." : "This computer has no address on a home network right now."}</p>}
      {open && <div>
        <p>On your phone, connected to the same Wi-Fi, open:</p>
        <p><code className="num select-all break-all text-base font-semibold">{status.url}</code></p>
        <p className="mt-1 max-w-2xl text-secondary">The first time, your phone warns that the connection isn’t private, because this computer made the
          certificate itself. Continue only on your own Wi-Fi. If the warning comes back later on the same phone, check with this page before you continue.</p>
      </div>}
      {status.enabled && status.others.length > 0 && <div className="space-y-2">
        <p className="max-w-2xl text-secondary">The page is open on one network only. {open ? "If your phone can’t reach it, choose another address of this computer:"
          : "To move it to the network you are on, choose its address:"}</p>
        <div className="flex flex-wrap gap-2">{status.others.map(address => <button key={address} type="button" className={button} disabled={busy}
          onClick={() => void change({ action: "enable", address })}>Use {address}</button>)}</div>
      </div>}
      {status.pairing && <div role="status" className="rounded-xl border border-border bg-page p-4">
        <p>Enter this code on your phone:</p>
        <p className="num my-1 text-2xl font-semibold tracking-widest">{status.pairing.code.replace(/(....)/, "$1 ")}</p>
        <p className="text-secondary">It works once, until {new Date(status.pairing.expires).toLocaleTimeString(undefined, { timeStyle: "short" })}.</p>
      </div>}
      {status.phones.length > 0 && <ul className="space-y-2" aria-label="Connected phones">
        {status.phones.map(phone => <li key={phone.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border px-3 py-2">
          <span>{phone.name} <span className="text-secondary">· connected {day(phone.connected)}, signed in until {day(phone.expires)}</span></span>
          <button type="button" className={button} disabled={busy} aria-label={`Disconnect ${phone.name}, connected ${day(phone.connected)}`}
            onClick={() => void change({ action: "disconnect", id: phone.id })}>Disconnect</button>
        </li>)}
      </ul>}
      <div className="flex flex-wrap gap-2">
        {open && <button type="button" className={button} disabled={busy} onClick={() => void change({ action: "pair" })}>
          {status.pairing ? "Get a new code" : "Connect a phone"}</button>}
        {status.enabled && status.error && <button type="button" className={button} disabled={busy} onClick={() => void change({ action: "enable" })}>Try again</button>}
        <button type="button" className={button} disabled={busy} onClick={() => void change({ action: status.enabled ? "disable" : "enable" })}>
          {status.enabled ? "Turn off phone approvals" : "Turn on phone approvals"}</button>
      </div>
    </>}
  </section>;
}
