import { Component, Fragment, type ErrorInfo, type ReactNode } from "react";

const selectionKey = () => (typeof window === "undefined" ? "" : window.location.search);

type GuardState = { error: Error | null; attempt: number; resetKey: string };

export class Guard extends Component<{ what: string; children: ReactNode }, GuardState> {
  state: GuardState = { error: null, attempt: 0, resetKey: selectionKey() };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  static getDerivedStateFromProps(_: unknown, state: GuardState): Partial<GuardState> | null {
    const now = selectionKey();
    if (now === state.resetKey) return null;
    return state.error ? { error: null, attempt: state.attempt + 1, resetKey: now } : { resetKey: now };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`FL-HOUSE: “${this.props.what}” could not be drawn.`, error, info.componentStack);
  }
  render() {
    const { error, attempt } = this.state;

    if (!error) return <Fragment key={attempt}>{this.props.children}</Fragment>;
    return (
      <div className="state error guard" role="alert">
        <p>
          <b>We couldn't draw this part of the page ({this.props.what}).</b> Everything else
          on the page still works, and nothing in the data has changed.
        </p>
        <p>
          <button
            type="button"
            className="btn sm"
            onClick={() => this.setState((s) => ({ error: null, attempt: s.attempt + 1 }))}
          >
            Try again
          </button>
        </p>
      </div>
    );
  }
}
