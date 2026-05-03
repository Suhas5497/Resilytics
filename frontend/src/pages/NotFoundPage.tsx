import { Link } from 'react-router-dom';

export function NotFoundPage() {
  return (
    <div className="mx-auto mt-20 w-full max-w-xl rounded-2xl border border-rose-500/40 bg-rose-950/30 p-6 text-rose-100">
      <h3 className="text-xl font-semibold">Page not found</h3>
      <p className="mt-2 text-sm text-rose-200">The requested route does not exist in this build.</p>
      <Link className="mt-4 inline-flex text-sm font-semibold text-teal-300 hover:text-teal-200" to="/dashboard">
        Return to dashboard
      </Link>
    </div>
  );
}
