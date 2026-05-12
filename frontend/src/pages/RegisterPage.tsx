import { useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { Eye, EyeOff, ShieldCheck, UserPlus } from 'lucide-react';

import { useAuth } from '../auth/AuthContext';
import { isApiError } from '../lib/api';
import { BrandLogo } from '../components/branding/BrandLogo';
import { BrandMark } from '../components/branding/BrandMark';

interface FieldErrors {
  full_name?: string;
  email?: string;
  company_name?: string;
  password?: string;
  confirm_password?: string;
}

function validateForm(fields: {
  full_name: string;
  email: string;
  company_name: string;
  password: string;
  confirm_password: string;
}): FieldErrors {
  const errors: FieldErrors = {};

  if (!fields.full_name.trim()) {
    errors.full_name = 'Full name is required.';
  }

  if (!fields.email.trim()) {
    errors.email = 'Email is required.';
  } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(fields.email.trim())) {
    errors.email = 'Enter a valid email address.';
  }

  if (!fields.company_name.trim()) {
    errors.company_name = 'Company name is required.';
  } else if (fields.company_name.trim().length < 2) {
    errors.company_name = 'Company name must be at least 2 characters.';
  }

  if (!fields.password) {
    errors.password = 'Password is required.';
  } else if (fields.password.length < 8) {
    errors.password = 'Password must be at least 8 characters.';
  } else if (!/[A-Z]/.test(fields.password)) {
    errors.password = 'Password must contain at least one uppercase letter.';
  } else if (!/\d/.test(fields.password)) {
    errors.password = 'Password must contain at least one number.';
  }

  if (!fields.confirm_password) {
    errors.confirm_password = 'Please confirm your password.';
  } else if (fields.password && fields.confirm_password !== fields.password) {
    errors.confirm_password = 'Passwords do not match.';
  }

  return errors;
}

export function RegisterPage() {
  const navigate = useNavigate();
  const { register, isAuthenticated, isLoading } = useAuth();

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [companyName, setCompanyName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [globalError, setGlobalError] = useState<string | null>(null);

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setGlobalError(null);

    const errors = validateForm({
      full_name: fullName,
      email,
      company_name: companyName,
      password,
      confirm_password: confirmPassword,
    });

    if (Object.keys(errors).length > 0) {
      setFieldErrors(errors);
      return;
    }
    setFieldErrors({});

    try {
      await register({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
        company_name: companyName.trim(),
      });
      navigate('/dashboard', { replace: true });
    } catch (err) {
      const message = isApiError(err) ? err.message : 'Registration failed. Please try again.';
      if (message.toLowerCase().includes('email')) {
        setFieldErrors({ email: message });
      } else if (message.toLowerCase().includes('password')) {
        setFieldErrors({ password: message });
      } else {
        setGlobalError(message);
      }
    }
  };

  const inputClass =
    'w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-3 text-sm text-slate-100 outline-none ring-teal-400 transition focus:ring';
  const errorClass = 'mt-1 text-xs text-rose-400';
  const labelClass = 'mb-1.5 block text-sm text-slate-300';

  return (
    <div className="flex min-h-screen flex-col bg-gradient-to-br from-slate-950 via-slate-900 to-teal-950 lg:flex-row">
      {/* ── Left panel ── */}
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
            Start Your Free Account
          </h1>
          <p className="mt-4 max-w-xl text-lg text-slate-300">
            Upload your sales data and get business-health verdicts, downside forecasts, and ranked strategic actions in minutes.
          </p>

          <div className="mt-10 grid gap-3 text-sm text-slate-300 sm:grid-cols-3">
            <div className="rounded-xl border border-slate-700 bg-slate-900/45 p-3">
              <p className="font-semibold text-slate-100">1. Upload Data</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">Drop your CSV. We handle schema mapping automatically.</p>
            </div>
            <div className="rounded-xl border border-slate-700 bg-slate-900/45 p-3">
              <p className="font-semibold text-slate-100">2. Get Analysis</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">Risk indices, RDI score, and drift signals computed instantly.</p>
            </div>
            <div className="rounded-xl border border-slate-700 bg-slate-900/45 p-3">
              <p className="font-semibold text-slate-100">3. Act</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">Ranked decisions and shock simulations before you commit spend.</p>
            </div>
          </div>

          <div className="mt-10 rounded-xl border border-slate-700 bg-slate-900/50 p-4 text-xs text-slate-400">
            <p className="font-semibold text-slate-200">Security and privacy</p>
            <p className="mt-1">
              Token-based session, role controls, and tenant-isolated data. Your company data is never shared.
            </p>
          </div>
        </div>
      </section>

      {/* ── Right panel — Registration form ── */}
      <section className="flex flex-1 items-center justify-center px-7 pb-12 pt-4 sm:px-10 lg:w-1/2 lg:px-16">
        <form
          onSubmit={onSubmit}
          noValidate
          className="w-full max-w-md animate-fade-in-up rounded-2xl border border-slate-700 bg-slate-800/95 p-8 shadow-2xl backdrop-blur"
        >
          <div className="mb-6">
            <h2 className="text-2xl font-semibold text-slate-100">Create Your Account</h2>
            <p className="mt-1 text-sm text-slate-400">
              Start free — no credit card required
            </p>
          </div>

          {globalError ? (
            <div className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
              {globalError}
            </div>
          ) : null}

          {/* Full Name */}
          <div className="mb-4">
            <label className={labelClass} htmlFor="full_name">Full Name</label>
            <input
              id="full_name"
              type="text"
              autoComplete="name"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className={inputClass}
              placeholder="Jane Smith"
            />
            {fieldErrors.full_name ? <p className={errorClass}>{fieldErrors.full_name}</p> : null}
          </div>

          {/* Email */}
          <div className="mb-4">
            <label className={labelClass} htmlFor="email">Work Email</label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className={inputClass}
              placeholder="jane@company.com"
            />
            {fieldErrors.email ? <p className={errorClass}>{fieldErrors.email}</p> : null}
          </div>

          {/* Company Name */}
          <div className="mb-4">
            <label className={labelClass} htmlFor="company_name">Company Name</label>
            <input
              id="company_name"
              type="text"
              autoComplete="organization"
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              className={inputClass}
              placeholder="Acme Corp"
            />
            {fieldErrors.company_name ? <p className={errorClass}>{fieldErrors.company_name}</p> : null}
          </div>

          {/* Password */}
          <div className="mb-4">
            <label className={labelClass} htmlFor="password">Password</label>
            <div className="relative">
              <input
                id="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className={`${inputClass} pr-10`}
                placeholder="Min 8 chars, 1 uppercase, 1 number"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {fieldErrors.password ? <p className={errorClass}>{fieldErrors.password}</p> : null}
          </div>

          {/* Confirm Password */}
          <div className="mb-6">
            <label className={labelClass} htmlFor="confirm_password">Confirm Password</label>
            <div className="relative">
              <input
                id="confirm_password"
                type={showConfirmPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                className={`${inputClass} pr-10`}
                placeholder="Repeat your password"
              />
              <button
                type="button"
                onClick={() => setShowConfirmPassword((v) => !v)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-200"
                aria-label={showConfirmPassword ? 'Hide password' : 'Show password'}
              >
                {showConfirmPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {fieldErrors.confirm_password ? <p className={errorClass}>{fieldErrors.confirm_password}</p> : null}
          </div>

          <button
            type="submit"
            disabled={isLoading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-teal-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-70"
          >
            {isLoading ? (
              <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
            ) : (
              <UserPlus size={15} />
            )}
            <span>{isLoading ? 'Creating account…' : 'Create Account'}</span>
          </button>

          <p className="mt-5 text-center text-sm text-slate-400">
            Already have an account?{' '}
            <Link to="/login" className="font-medium text-teal-400 hover:text-teal-300 transition">
              Sign In
            </Link>
          </p>
        </form>
      </section>
    </div>
  );
}
