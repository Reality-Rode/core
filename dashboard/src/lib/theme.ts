export type Theme = "dark" | "light";

// The pre-paint script in assets/theme.js reads the same key and light value.
const THEME_KEY = "rr.theme.v1";

export function readTheme(host: Pick<Window, "localStorage"> = window): Theme {
  try {
    return host.localStorage.getItem(THEME_KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

export function saveTheme(theme: Theme, host: Pick<Window, "localStorage"> = window): void {
  try {
    host.localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Keep the updated theme on this page if storage is unavailable.
  }
}
