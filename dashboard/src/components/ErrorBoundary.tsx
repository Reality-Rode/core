import { Component, type ReactNode } from "react";
import { errorMessage, isModuleLoadError } from "../lib/errorBoundary";
import { AlertTriangle } from "./icons";

type Props = {
  children: ReactNode;
  /** "panel" is the compact form for one section of a page. */
  variant?: "page" | "panel";
  /** What failed, for example "Token ledger". */
  name?: string;
  /** A new value clears the error. Healthy children are never remounted. */
  resetKey?: unknown;
};
type State = { failure: { error: unknown } | null; resetKey: unknown };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { failure: null, resetKey: this.props.resetKey };

  static getDerivedStateFromError(error: unknown) {
    return { failure: { error } };
  }

  static getDerivedStateFromProps(props: Props, state: State) {
    return Object.is(props.resetKey, state.resetKey) ? null : { failure: null, resetKey: props.resetKey };
  }

  render() {
    const { failure } = this.state;
    if (!failure) return this.props.children;
    const { variant = "page", name } = this.props;
    const panel = variant === "panel";
    const reload = isModuleLoadError(failure.error);
    const fallback = <div role="alert" className={"flex items-start gap-2.5 rounded-control border border-fail/30 bg-fail-tint text-sm text-fail " + (panel ? "px-3 py-2" : "px-4 py-3")}>
      <AlertTriangle className="mt-0.5 shrink-0" size={16} aria-hidden="true" />
      <div className="min-w-0">
        <p className="font-medium">{name ?? "This page"} couldn’t be {reload ? "loaded" : "shown"}</p>
        <p className="mt-1">{reload
          ? "Check that the dashboard is still running, then reload the page. Unsaved changes will be lost."
          : "Something went wrong while displaying it."}</p>
        <button type="button" className="rr-focus mt-2 rounded-control border border-border bg-surface px-3 py-1.5 font-semibold text-fg"
          onClick={() => reload ? window.location.reload() : this.setState({ failure: null })}>
          {reload ? "Reload page" : "Try again"}
        </button>
        <details className="mt-2 text-xs"><summary className="rr-focus cursor-pointer">Technical details</summary>
          <p className="mt-1 break-words">{errorMessage(failure.error)}</p>
        </details>
      </div>
    </div>;
    return panel ? fallback : <div className="p-4 sm:p-6 md:p-8">{fallback}</div>;
  }
}
