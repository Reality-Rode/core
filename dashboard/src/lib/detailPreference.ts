import { useCallback, useEffect, useState } from "react";

const values = new Map<string, boolean>();
const keyFor = (orgId: string) => `rr.details.v1.${orgId}`;

export function useTechnicalDetails(orgId: string): [boolean, (open: boolean) => void] {
  const key = keyFor(orgId);
  const read = () => {
    try {
      const stored = window.localStorage.getItem(key);
      if (stored === "true" || stored === "false") return stored === "true";
    } catch { /* keep a current-visit fallback */ }
    return values.get(key) ?? false;
  };
  const [open, setOpen] = useState(read);
  useEffect(() => setOpen(read()), [key]);
  const setPreference = useCallback((next: boolean) => {
    values.set(key, next);
    setOpen(next);
    try { window.localStorage.setItem(key, String(next)); } catch { /* in-memory setting still works */ }
  }, [key]);
  return [open, setPreference];
}
