import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { readTheme } from "./lib/theme";
import "./styles.css";

document.documentElement.dataset.theme = readTheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* Last resort for failures in the shell itself. */}
    <ErrorBoundary name="The dashboard">
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
