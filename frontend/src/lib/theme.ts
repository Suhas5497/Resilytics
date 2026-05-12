/**
 * Resilytics design system tokens.
 * Use these constants when building new components to stay consistent with
 * the existing institutional dark-card aesthetic.
 */

export const colors = {
  bg: {
    base: 'bg-slate-950',
    surface: 'bg-slate-900',
    card: 'bg-gradient-to-b from-slate-950/90 to-slate-950/65',
    overlay: 'bg-slate-950/60',
  },
  border: {
    default: 'border-slate-800',
    subtle: 'border-slate-700',
    accent: 'border-teal-500/35',
    danger: 'border-rose-500/30',
  },
  text: {
    primary: 'text-slate-50',
    secondary: 'text-slate-200',
    muted: 'text-slate-400',
    label: 'text-slate-500',
    accent: 'text-teal-300',
  },
  status: {
    live: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-100',
    sample: 'border-sky-500/30 bg-sky-500/10 text-sky-100',
    warning: 'border-amber-500/30 bg-amber-500/10 text-amber-100',
    stale: 'border-orange-500/30 bg-orange-500/10 text-orange-100',
    danger: 'border-rose-500/30 bg-rose-500/10 text-rose-100',
    neutral: 'border-slate-700 bg-slate-900/50 text-slate-300',
  },
} as const;

export const typography = {
  label: 'text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500',
  sectionLabel: 'text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500',
  body: 'text-sm text-slate-200 leading-7',
  bodyCompact: 'text-sm text-slate-200 leading-6',
  metric: 'text-[2.15rem] font-semibold tracking-tight text-slate-50 leading-tight',
  metricCompact: 'text-[1.8rem] font-semibold tracking-tight text-slate-50 leading-tight',
  note: 'text-sm text-slate-400 leading-6',
  noteCompact: 'text-xs text-slate-400 leading-5',
  pageTitle: 'text-base font-semibold text-slate-100 sm:text-lg',
  sectionTitle: 'text-sm font-semibold text-slate-100',
} as const;

export const radius = {
  card: 'rounded-[22px]',
  cardLg: 'rounded-[24px]',
  panel: 'rounded-xl',
  chip: 'rounded-full',
  button: 'rounded-xl',
  badge: 'rounded-lg',
} as const;

export const shadow = {
  card: 'shadow-[0_10px_28px_rgba(2,6,23,0.18)]',
} as const;

export const spacing = {
  cardDefault: 'p-5',
  cardCompact: 'p-4',
  section: 'space-y-6',
  sectionItems: 'space-y-5',
  sectionItemsCompact: 'space-y-3.5',
  grid: 'gap-4',
  gridLg: 'gap-6',
} as const;

export const components = {
  card: `${radius.card} border ${colors.border.default} ${colors.bg.card} ${shadow.card}`,
  cardDefault: `${radius.card} border ${colors.border.default} ${colors.bg.card} ${shadow.card} ${spacing.cardDefault}`,
  cardCompact: `${radius.card} border ${colors.border.default} ${colors.bg.card} ${shadow.card} ${spacing.cardCompact}`,
  inputBase: 'w-full rounded-xl border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 outline-none transition focus:border-teal-500',
  buttonPrimary: 'w-full rounded-xl bg-teal-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-teal-500 disabled:cursor-not-allowed disabled:opacity-70',
  buttonSecondary: 'rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-300 transition hover:border-slate-500 hover:text-white',
  buttonGhost: 'rounded-full border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-200 transition hover:border-teal-500/60 hover:text-white',
  buttonAccent: 'inline-flex items-center gap-2 rounded-full border border-teal-500/35 bg-teal-500/10 px-3 py-2 text-xs font-semibold text-teal-100 transition hover:bg-teal-500/20',
  inlineLabel: 'text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500',
} as const;
