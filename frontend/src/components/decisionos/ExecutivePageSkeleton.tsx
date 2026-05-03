interface ExecutivePageSkeletonProps {
  title: string;
  subtitle: string;
  metricCount?: number;
}

export function ExecutivePageSkeleton({
  title,
  subtitle,
  metricCount = 4,
}: ExecutivePageSkeletonProps) {
  return (
    <div className="space-y-6 animate-route-enter">
      <section className="institutional-card p-6 lg:p-8">
        <div className="space-y-5">
          <div className="space-y-3">
            <div className="skeleton-line h-3 w-28" />
            <div className="skeleton-line h-10 w-full max-w-xl" />
            <div className="skeleton-line h-4 w-full max-w-3xl" />
            <div className="skeleton-line h-4 w-full max-w-2xl" />
          </div>

          <div className="grid gap-4 xl:grid-cols-[1.25fr_0.75fr]">
            <div className="grid gap-4 md:grid-cols-2">
              {Array.from({ length: 4 }).map((_, index) => (
                <article key={index} className="skeleton-surface p-5">
                  <div className="space-y-3">
                    <div className="skeleton-line h-3 w-28" />
                    <div className="skeleton-line h-6 w-full max-w-[18rem]" />
                    <div className="skeleton-line h-4 w-full max-w-[15rem]" />
                  </div>
                </article>
              ))}
            </div>

            <article className="skeleton-surface p-5">
              <div className="space-y-3">
                <div className="skeleton-line h-3 w-36" />
                <div className="skeleton-line h-6 w-full max-w-[16rem]" />
                <div className="skeleton-line h-4 w-full max-w-[18rem]" />
                <div className="skeleton-line h-10 w-full max-w-[11rem]" />
              </div>
            </article>
          </div>
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: metricCount }).map((_, index) => (
          <article key={index} className="skeleton-surface p-5">
            <div className="space-y-3">
              <div className="skeleton-line h-3 w-24" />
              <div className="skeleton-line h-9 w-28" />
              <div className="skeleton-line h-4 w-full max-w-[12rem]" />
            </div>
          </article>
        ))}
      </section>

      <section className="grid gap-6 xl:grid-cols-[1.3fr_0.9fr]">
        <article className="institutional-card">
          <div className="border-b border-slate-800 px-6 py-5">
            <div className="space-y-3">
              <div className="skeleton-line h-5 w-52" />
              <div className="skeleton-line h-4 w-full max-w-md" />
            </div>
          </div>
          <div className="p-6">
            <div className="skeleton-surface h-[18rem] p-5" />
          </div>
        </article>

        <article className="institutional-card p-6">
          <div className="space-y-4">
            <div className="skeleton-line h-3 w-28" />
            <div className="skeleton-line h-6 w-full max-w-[18rem]" />
            <div className="skeleton-line h-4 w-full max-w-[17rem]" />
            <div className="skeleton-surface p-5">
              <div className="space-y-3">
                <div className="skeleton-line h-4 w-full max-w-[14rem]" />
                <div className="skeleton-line h-4 w-full max-w-[13rem]" />
                <div className="skeleton-line h-4 w-full max-w-[12rem]" />
              </div>
            </div>
          </div>
        </article>
      </section>

      <section className="rounded-2xl border border-teal-500/20 bg-teal-500/10 px-5 py-4 text-sm text-teal-100">
        <p className="font-semibold">Loading {title}</p>
        <p className="mt-2 text-teal-50/85">{subtitle}</p>
      </section>
    </div>
  );
}
