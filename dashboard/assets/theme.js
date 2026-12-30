// Runs before the styles and app bundle, under the viewer's same-origin script policy.
try {
  if (window.localStorage.getItem("rr.theme.v1") === "light") {
    document.documentElement.dataset.theme = "light";
  }
} catch {
  // The HTML defaults to dark if storage is unavailable.
}
