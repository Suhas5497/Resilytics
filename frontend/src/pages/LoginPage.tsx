import { useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { ArrowRight, Lock, ShieldCheck, Sparkles } from 'lucide-react';

import { useAuth } from '../auth/AuthContext';
import { getDemoCredentialHint, isDemoWorkspaceEnabled, shouldShowDemoCredentials } from '../auth/demoCredentials';
import { isApiError } from '../lib/api';
import { BrandMark } from '../components/branding/BrandMark';
import { BrandLogo } from '../components/branding/BrandLogo';

export function LoginPage() {
  const navigate = useNavigate();
  const { login, loginToDemo, isAuthenticated, isLoading } = useAuth();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const demoEnabled = isDemoWorkspaceEnabled();
  const showDemoCredentials = demoEnabled && shouldShowDemoCredentials();
  const demoCredentialHint = getDemoCredentialHint();

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    try {
      await login(email.trim(), password);
      navigate('/dashboard', { replace: true });
    } catch (authError) {
      setError(isApiError(authError) ? authError.message : 'Unable to authenticate.');
    }
  };

  const onDemoLogin = async () => {
    setError(null);

    try {
      await loginToDemo();
      navigate('/dashboard', { replace: true });
    } catch (authError) {
      setError(isApiError(authError) ? authError.message : 'Unable to open the demo workspace.');
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-gradient-to-br from-slate-950 via-slate-900 to-teal-950 lg:flex-row">
      <section className="relative overflow-hidden px-7 pb-10 pt-12 lg:w-1/2 lg:px-16 lg:pt-20">
        <div className="pointer-events-none absolute inset-0 opacity-30">
          <div className="absolute -right-16 -top-16 h-64 w-64 rounded-full bg-teal-500/30 blur-3xl" />
          <div className="absolute -bottom-20 left-10 h-72 w-72 rounded-full bg-cyan-400/20 blur-3xl" />
        </div>

        <div className="relative animate-fade-in-up">
          <div className="mb-5 inline-flex items-center gap-2 rounded-xl border border-slate-700/70 bg-slate-900/55 px-3 py-2">
            <BrandMark variant="premium-mono-light" size={22} />
            <BrandLogo variant="premium-mono-light" width={132} />
          </div>

          <div className="inline-flex items-center gap-2 rounded-full border border-teal-400/40 bg-teal-500/10 px-3 py-1 text-xs font-medium text-teal-200">
            <ShieldCheck size={14} />
            <span>Enterprise AI Platform</span>
          </div>

          <h1 className="mt-8 text-4xl font-extrabold tracking-tight text-slate-100 sm:text-5xl">
            Resilytics
          </h1>
          <p className="mt-4 max-w-xl text-lg text-slate-300">
            Decision intelligence for founders, CFOs, and strategy teams operating under structural risk.
          </p>

          <div className="mt-10 grid gap-3 text-sm text-slate-300 sm:grid-cols-3">
            <div className="rounded-xl border border-slate-700 bg-slate-900/45 p-3">
              <p className="font-semibold text-slate-100">Business Health</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">Current operating posture and structural resilience.</p>
            </div>
            <div className="rounded-xl border border-slate-700 bg-slate-900/45 p-3">
              <p className="font-semibold text-slate-100">Shock Simulation</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">Stress-test downside events before they arrive.</p>
            </div>
            <div className="rounded-xl border border-slate-700 bg-slate-900/45 p-3">
              <p className="font-semibold text-slate-100">Decision Guidance</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">Translate evidence into risk-aware strategic actions.</p>
            </div>
          </div>

          <div className="mt-10 rounded-xl border border-slate-700 bg-slate-900/50 p-4 text-xs text-slate-400">
            <p className="font-semibold text-slate-200">Security and privacy</p>
            <p className="mt-1">
              Token-based session, role controls, and auditable decision operations.
            </p>
          </div>
        </div>
      </section>

      <section className="flex flex-1 items-center justify-center px-7 pb-12 pt-4 sm:px-10 lg:w-1/2 lg:px-16">
        <form
          onSubmit={onSubmit}
          className="w-full max-w-md animate-fade-in-up rounded-2xl border border-slate-700 bg-slate-800/95 p-8 shadow-2xl backdrop-blur"
        >
          <div className="mb-6">
            <h2 className="text-2xl font-semibold text-slate-100">Welcome Back</h2>
            <p className="mt-1 text-sm text-slate-400">Sign in to your Resilytics account</p>
            <div className="mt-4 rounded-xl border border-slate-700 bg-slate-900/60 p-3 text-xs leading-5 text-slate-400">
              Role comes from your account. Admin accounts can preview admin, analyst, and executive views after sign-in.
              Analyst accounts can preview analyst and executive views. The view changes navigation, not permissions.
            </div>
          </div>

          <label className="mb-2 block text-sm text-slate-300" htmlFor="email">
            Email
          </label>
          <input
            id="email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            className="mb-4 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-3 text-sm text-slate-100 outline-none ring-teal-400 transition focus:ring"
            required
          />

          <label className="mb-2 block text-sm text-slate-300" htmlFor="password">
            Password
          </label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            className="mb-6 w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-3 text-sm text-slate-100 outline-none ring-teal-400 transition focus:ring"
            required
          />

          <button
            type="submit"
            disabled={isLoading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-teal-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-70"
          >
            <Lock size={15} />
            <span>{isLoading ? 'Signing in...' : 'Sign In'}</span>
          </button>

          {demoEnabled ? (
            <div className="mt-3 rounded-xl border border-teal-500/20 bg-teal-500/10 p-4">
              <div className="flex items-start gap-3">
                <span className="mt-0.5 rounded-lg border border-teal-400/25 bg-teal-500/10 p-2 text-teal-200">
                  <Sparkles size={15} />
                </span>
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-teal-50">Try Demo Workspace</p>
                  <p className="mt-1 text-xs leading-5 text-teal-50/80">
                    Enter a guided sample environment that demonstrates the full Decision OS without exposing credentials or
                    mixing sample analysis with live company data.
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={onDemoLogin}
                disabled={isLoading}
                className="mt-4 flex w-full items-center justify-center gap-2 rounded-lg border border-slate-600 bg-slate-900 px-4 py-3 text-sm font-semibold text-slate-100 transition hover:border-teal-400/60 hover:text-teal-200 disabled:cursor-not-allowed disabled:opacity-70"
              >
                <span>{isLoading ? 'Opening demo...' : 'Open Demo Workspace'}</span>
                <ArrowRight size={15} />
              </button>
            </div>
          ) : null}

          {error && <p className="mt-4 text-sm text-rose-400">{error}</p>}

          <p className="mt-5 text-center text-sm text-slate-400">
            Don't have an account?{' '}
            <Link to="/register" className="font-medium text-teal-400 hover:text-teal-300 transition">
              Sign Up
            </Link>
          </p>

          {showDemoCredentials ? (
            <div className="mt-6 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-100">
              Dev-only demo access hint:{' '}
              <span className="font-semibold text-slate-100">{demoCredentialHint || 'Configure VITE_DEMO_CREDENTIAL_HINT locally.'}</span>
            </div>
          ) : null}
        </form>
      </section>
    </div>
  );
}
