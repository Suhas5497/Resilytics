import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';

interface ErrorBoundaryProps {
  children: ReactNode;
  /** Optional label shown in the fallback so users know which area failed. */
  scopeLabel?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string | null;
}

/**
 * Catches render-time crashes so a single bad payload or component bug shows a
 * recoverable message instead of white-screening the whole Decision OS.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, errorMessage: null };

  static getDerivedStateFromError(error: unknown): ErrorBoundaryState {
    const message = error instanceof Error ? error.message : 'An unexpected rendering error occurred.';
    return { hasError: true, errorMessage: message };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Surface loudly in dev tools; Sentry (when enabled) also picks this up
    // via its global error instrumentation.
    console.error('ErrorBoundary caught a rendering error:', error, info.componentStack);
  }

  private handleReset = (): void => {
    this.setState({ hasError: false, errorMessage: null });
  };

  render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const scope = this.props.scopeLabel || 'This view';

    return (
      <div className="flex min-h-[40vh] items-center justify-center p-6">
        <div className="w-full max-w-lg rounded-2xl border border-rose-500/40 bg-rose-950/30 px-5 py-4 text-rose-100">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 shrink-0">
              <AlertTriangle size={16} className="text-rose-200" />
            </div>
            <div className="min-w-0">
              <h3 className="text-base font-semibold">{scope} hit an unexpected error</h3>
              <p className="mt-2 text-sm text-rose-100/85">
                Your data is safe. Try again — if this keeps happening, refresh the page or sign in again.
              </p>
              {this.state.errorMessage && (
                <p className="mt-2 break-words text-xs text-rose-100/60">{this.state.errorMessage}</p>
              )}
              <button
                type="button"
                onClick={this.handleReset}
                className="mt-4 inline-flex items-center gap-2 rounded-lg border border-rose-400/40 bg-rose-500/10 px-3 py-1.5 text-sm font-medium text-rose-100 transition hover:bg-rose-500/20"
              >
                <RotateCcw size={14} />
                Try again
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }
}
