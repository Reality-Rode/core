// Chromium, Firefox and Safari word a failed import() differently; Vite adds its
// own message when a page's stylesheet cannot be preloaded.
const MODULE_LOAD_MESSAGE = /dynamically imported module|importing a module script failed|unable to preload css|not a valid javascript mime type/i;

/** React caches a rejected lazy() import, so only reloading the page can retry it. */
export function isModuleLoadError(error: unknown): boolean {
  return MODULE_LOAD_MESSAGE.test(errorMessage(error));
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
