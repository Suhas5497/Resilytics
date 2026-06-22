import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { CheckCircle2, Loader2 } from 'lucide-react';

import { Panel } from '../../components/common/Panel';
import { useAuth } from '../../auth/AuthContext';
import { isApiError, request } from '../../lib/api';

export function SettingsPage() {
  const { user } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [formError, setFormError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  const changePasswordMutation = useMutation({
    mutationFn: () =>
      request('/api/v1/auth/change-password', {
        method: 'POST',
        data: { current_password: currentPassword, new_password: newPassword },
      }),
    onSuccess: () => {
      setFormError(null);
      setSuccess(true);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    },
    onError: (mutationError) => {
      setSuccess(false);
      setFormError(isApiError(mutationError) ? mutationError.message : 'Failed to update password.');
    },
  });

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    setSuccess(false);

    if (newPassword !== confirmPassword) {
      setFormError('New password and confirmation do not match.');
      return;
    }
    if (newPassword.length < 8 || !/[A-Z]/.test(newPassword) || !/\d/.test(newPassword)) {
      setFormError('New password must be at least 8 characters and include an uppercase letter and a number.');
      return;
    }

    setFormError(null);
    changePasswordMutation.mutate();
  };

  return (
    <div className="space-y-6">
      <Panel title="Account" subtitle="Manage your Resilytics sign-in details">
        <div className="grid gap-2 text-sm text-slate-300 sm:grid-cols-2">
          <div>
            <p className="text-xs uppercase tracking-wide text-slate-500">Name</p>
            <p className="mt-1 text-slate-100">{user?.full_name || '—'}</p>
          </div>
          <div>
            <p className="text-xs uppercase tracking-wide text-slate-500">Email</p>
            <p className="mt-1 text-slate-100">{user?.email || '—'}</p>
          </div>
          <div>
            <p className="text-xs uppercase tracking-wide text-slate-500">Role</p>
            <p className="mt-1 capitalize text-slate-100">{user?.role || '—'}</p>
          </div>
        </div>
      </Panel>

      <Panel title="Change Password" subtitle="Requires your current password">
        <form onSubmit={handleSubmit} className="grid max-w-md gap-3">
          {formError && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
              {formError}
            </div>
          )}
          {success && (
            <div className="flex items-center gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
              <CheckCircle2 size={14} />
              Password updated. Existing sessions remain valid until they expire.
            </div>
          )}

          <label className="text-xs text-slate-400">
            Current password
            <input
              type="password"
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
              required
              autoComplete="current-password"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
            />
          </label>

          <label className="text-xs text-slate-400">
            New password
            <input
              type="password"
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              required
              minLength={8}
              autoComplete="new-password"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
            />
          </label>

          <label className="text-xs text-slate-400">
            Confirm new password
            <input
              type="password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              required
              minLength={8}
              autoComplete="new-password"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100"
            />
          </label>

          <p className="text-[11px] text-slate-500">At least 8 characters, including one uppercase letter and one number.</p>

          <button
            type="submit"
            disabled={changePasswordMutation.isPending}
            className="mt-1 inline-flex w-fit items-center gap-2 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-70"
          >
            {changePasswordMutation.isPending && <Loader2 size={14} className="animate-spin" />}
            Update Password
          </button>
        </form>
      </Panel>
    </div>
  );
}
