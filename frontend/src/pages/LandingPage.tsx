import { useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Briefcase,
  Building2,
  CheckCircle2,
  LineChart,
  Radar,
  ShieldCheck,
  Target,
  Users,
} from 'lucide-react';
import logoMark from '../assets/logos/resilytics-mark.svg';
import { useAuth } from '../auth/AuthContext';
import { isDemoWorkspaceEnabled } from '../auth/demoCredentials';
import { isApiError } from '../lib/api';

interface RevealProps {
  children: ReactNode;
  delay?: number;
  className?: string;
}

function Reveal({ children, delay = 0, className }: RevealProps) {
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: 28 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-80px' }}
      transition={{ duration: 0.64, delay, ease: [0.22, 1, 0.36, 1] }}
    >
      {children}
    </motion.div>
  );
}

const navLinks = [
  { label: 'Platform', href: '#product-overview' },
  { label: 'Intelligence Stack', href: '#core-systems' },
  { label: 'Use Cases', href: '#use-case' },
  { label: 'Security', href: '#security' },
  { label: 'Pricing', href: '#subscription' },
];

const positioningPillars = ['Business health verdicts', 'Forecast guardrails', 'Risk-driver diagnosis', 'Ranked actions'];

const problemPoints = [
  'Over-concentration in limited revenue streams',
  'Volatility misinterpreted as momentum',
  'Drift signals ignored until deterioration is visible',
  'Forecasts presented without probability context',
];

const philosophyPrompts = [
  'What fails under stress?',
  'Where is structural exposure concentrated?',
  'What is the probability distribution of downside?',
  'Which strategic move reduces fragility most efficiently?',
];

const coreSystems = [
  {
    title: 'Revenue Durability Index',
    description:
      'Composite business-health score derived from growth stability variance, concentration weighting, operational volatility exposure, geographic dispersion risk, and portfolio balance.',
    statement: 'Business health is not momentum. It is decision readiness.',
    icon: Radar,
  },
  {
    title: 'Drift Surveillance Engine',
    description:
      'Continuous monitoring of distribution shifts (KL divergence), growth variance regime changes, concentration displacement, and structural risk acceleration.',
    statement: 'Instability is detected mathematically, not emotionally.',
    icon: Activity,
  },
  {
    title: 'Probabilistic Forecast Modeling',
    description:
      'Monte Carlo projection layers provide downside probability, confidence envelope range (P10-P90), and scenario stress tolerance across planning horizons.',
    statement: 'Forecasts without distribution context are optimism.',
    icon: LineChart,
  },
  {
    title: 'Strategic Optimization Engine',
    description:
      'Every recommendation is ranked by Expected Structural Gain minus Risk Exposure Multiplier to prioritize risk-adjusted structural improvement pathways.',
    statement: 'No generic suggestions. Only risk-adjusted strategy.',
    icon: Target,
  },
];

const audiences = [
  'Founders scaling beyond early traction',
  'CFOs managing concentration and downside exposure',
  'Finance and RevOps teams planning next-quarter moves',
  'Strategy leaders pressure-testing growth plans before execution',
];

const plans = [
  {
    name: 'Starter',
    price: '$299 / month | $3,228 / year',
    badge: 'Foundational visibility',
    features: [
      'Core RDI and risk-driver tracking',
      'Template scenario views',
      'Monthly snapshot cadence',
      'Executive summary export',
    ],
  },
  {
    name: 'Professional',
    price: '$699 / month | $7,548 / year',
    badge: 'Most selected',
    features: [
      'Full structural driver attribution',
      'Daily drift monitoring',
      'Scenario lab with policy ranking',
      'Governance summary exports',
    ],
  },
  {
    name: 'Advanced',
    price: '$1,499 / month | $16,188 / year',
    badge: 'Decision automation',
    features: [
      'Unlimited simulation and stress testing',
      'Decision learning-loop tracking',
      'Daily snapshot history and drift history',
      'Full governance and dataset lineage controls',
    ],
  },
  {
    name: 'Enterprise',
    price: 'Custom annual contract',
    badge: 'Custom rollout',
    features: [
      'Portfolio-level decision monitoring',
      'Custom policy controls and audit workflow',
      'Dedicated environment and advisory cadence',
      'API and board package automation',
    ],
  },
];

const microTaglines = [
  'Decision-ready, not dashboard-heavy.',
  'Probability, not projection.',
  'Know the downside before it arrives.',
  'Find the real driver before acting.',
  'Turn sales data into next-step decisions.',
];

const illustrativeSignals = [
  { label: 'Structural exposure', value: 'Elevated', tone: 'text-amber-300' },
  { label: 'Downside distribution', value: 'Wide', tone: 'text-rose-300' },
  { label: 'Primary concern', value: 'Concentration', tone: 'text-slate-100' },
  { label: 'Next executive step', value: 'Stress test', tone: 'text-teal-200' },
];

const particles = [
  { left: '7%', delay: '0s', duration: '17s' },
  { left: '14%', delay: '2s', duration: '21s' },
  { left: '22%', delay: '4s', duration: '18s' },
  { left: '33%', delay: '1.4s', duration: '20s' },
  { left: '41%', delay: '5s', duration: '19s' },
  { left: '49%', delay: '3.2s', duration: '22s' },
  { left: '58%', delay: '2.1s', duration: '18s' },
  { left: '66%', delay: '6.4s', duration: '24s' },
  { left: '74%', delay: '0.8s', duration: '19s' },
  { left: '82%', delay: '4.7s', duration: '20s' },
  { left: '90%', delay: '1.8s', duration: '23s' },
];

export function LandingPage() {
  const navigate = useNavigate();
  const { loginToDemo, isLoading } = useAuth();
  const [accessError, setAccessError] = useState<string | null>(null);
  const [isScrolled, setIsScrolled] = useState(false);
  const demoEnabled = isDemoWorkspaceEnabled();

  // The fixed header is transparent over the hero and snaps to a frosted solid
  // bar once the page scrolls, so content can't bleed through behind the nav.
  useEffect(() => {
    const onScroll = () => setIsScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const handleDemoAccess = async () => {
    if (isLoading) {
      return;
    }

    setAccessError(null);
    try {
      await loginToDemo();
      navigate('/dashboard', { replace: true });
    } catch (error) {
      setAccessError(isApiError(error) ? error.message : 'Unable to open the demo workspace.');
    }
  };

  return (
    <div className="landing-root relative min-h-screen overflow-hidden">
      <div className="landing-grid" />
      <div className="landing-orb landing-orb-top" />
      <div className="landing-orb landing-orb-bottom" />

      <div aria-hidden className="pointer-events-none absolute inset-0">
        {particles.map((particle) => (
          <span
            key={`${particle.left}-${particle.delay}`}
            className="landing-particle"
            style={{
              left: particle.left,
              animationDelay: particle.delay,
              animationDuration: particle.duration,
            }}
          />
        ))}
      </div>

      <header className={`landing-header${isScrolled ? ' landing-header-scrolled' : ''}`}>
        <nav className="landing-nav landing-nav-corners relative py-5">
          <Link to="/" className="landing-brand" aria-label="Resilytics home">
            <img src={logoMark} alt="" aria-hidden="true" className="landing-brand-mark" />
            <span className="landing-brand-wordmark">Resilytics</span>
          </Link>

          <div className="nav-shell absolute left-1/2 top-1/2 hidden -translate-x-1/2 -translate-y-1/2 items-center gap-5 lg:flex">
            {navLinks.map((item) => (
              <a key={item.label} href={item.href} className="nav-link">
                {item.label}
              </a>
            ))}
          </div>

          <div className="landing-nav-actions">
            <button type="button" className="button-secondary px-5 py-2.5" onClick={() => navigate('/login')}>
              Sign In
            </button>
            {demoEnabled ? (
              <button type="button" className="button-tertiary hidden sm:inline-flex" onClick={handleDemoAccess} disabled={isLoading}>
                {isLoading ? 'Opening Demo...' : 'Try Demo Workspace'}
              </button>
            ) : (
              <button type="button" className="button-tertiary hidden sm:inline-flex" onClick={() => navigate('/register')}>
                Get Started Free
              </button>
            )}
          </div>
        </nav>
      </header>

      <main className="relative z-10 pb-28">
        <section className="section-container relative landing-hero-section">
          <div className="hero-spotlight" />
          <div className="hero-bars" aria-hidden>
            <span className="hero-bar hero-bar-1" />
            <span className="hero-bar hero-bar-2" />
            <span className="hero-bar hero-bar-3" />
            <span className="hero-bar hero-bar-4" />
            <span className="hero-bar hero-bar-5" />
            <span className="hero-bar hero-bar-6" />
          </div>

          <div className="hero-frame landing-hero-center">
            <motion.div
              initial={{ opacity: 0, y: 24 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.8, ease: [0.22, 1, 0.36, 1] }}
              className="mx-auto max-w-5xl text-center"
            >
              <p className="mb-6 inline-flex items-center gap-2 rounded-full border border-cyan-300/30 bg-cyan-400/10 px-3 py-1 text-xs font-medium text-cyan-200">
                <ShieldCheck size={14} />
                Sales decision intelligence for founders and CFOs
              </p>

              <h1 className="font-display text-5xl font-bold leading-[1.04] text-slate-50 md:text-7xl xl:text-[5.3rem]">
                Make Better Revenue Decisions Before Growth Breaks.
              </h1>
              <p className="mx-auto mt-7 max-w-3xl text-lg leading-relaxed text-slate-300 md:text-xl">
                Resilytics turns sales, order, and pipeline data into business-health verdicts, downside forecasts, and
                ranked strategic actions.
              </p>
              <p className="mx-auto mt-4 max-w-3xl text-base leading-relaxed text-slate-400">
                Built for founders, CFOs, and strategy teams who need to decide what to do next, not review another
                analytics dashboard.
              </p>

              <div className="mt-10 flex flex-wrap justify-center gap-4">
                <button type="button" className="button-primary" onClick={() => navigate('/register')}>
                  Get Started Free
                  <ArrowRight size={16} />
                </button>
                {demoEnabled ? (
                  <button type="button" className="button-secondary" onClick={handleDemoAccess} disabled={isLoading}>
                    {isLoading ? 'Opening Demo...' : 'Try Demo Workspace'}
                  </button>
                ) : (
                  <a href="#product-overview" className="button-secondary">
                    View Product Overview
                  </a>
                )}
              </div>

              {accessError ? <p className="mt-4 text-sm text-rose-300">{accessError}</p> : null}

              <div className="mt-8 flex flex-wrap justify-center gap-2.5">
                {microTaglines.map((tagline) => (
                  <span key={tagline} className="tagline-chip">
                    {tagline}
                  </span>
                ))}
              </div>
            </motion.div>
          </div>

          <motion.aside
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.86, delay: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="glass-card landing-snapshot-card mx-auto mt-12 max-w-5xl p-6 md:p-7"
          >
            <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-slate-700/70 pb-4">
              <p className="text-xs uppercase tracking-[0.12em] text-cyan-200/80">Illustrative Decision Brief</p>
              <span className="inline-flex items-center gap-1 rounded-full border border-sky-400/25 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-100">
                <AlertTriangle size={12} />
                Sample scenario
              </span>
            </div>

            <div className="rounded-2xl border border-slate-700/80 bg-slate-950/55 p-4 text-sm leading-7 text-slate-200">
              This sample workspace demonstrates how Resilytics turns sales and operating data into a business-health verdict,
              forecast guardrails, and next-step decisions. It is intentionally illustrative and not presented as live company
              analysis.
            </div>

            <div className="mt-4 grid gap-3 md:grid-cols-4">
              {illustrativeSignals.map((signal) => (
                <article key={signal.label} className="metric-card">
                  <p className="metric-label">{signal.label}</p>
                  <p className={`metric-value ${signal.tone}`}>{signal.value}</p>
                </article>
              ))}
            </div>

            <div className="mt-4 grid gap-3 md:grid-cols-2">
              <article className="glass-card card-hover p-3.5">
                <p className="text-xs uppercase tracking-[0.08em] text-slate-400">Typical BI conclusion</p>
                <p className="mt-1 text-sm text-slate-200">Revenue trend looks stable. Maintain current plan.</p>
              </article>
              <article className="glass-card card-hover p-3.5">
                <p className="text-xs uppercase tracking-[0.08em] text-cyan-200/80">Resilytics response</p>
                <p className="mt-1 text-sm text-slate-100">
                  Customer concentration is the real issue. Stress test downside and compare mitigation strategies before
                  increasing spend or committing the operating plan.
                </p>
              </article>
            </div>

            {demoEnabled ? (
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-teal-500/20 bg-teal-500/10 px-4 py-3 text-sm text-teal-100">
                <div>
                  <p className="font-semibold text-teal-50">Try the demo workspace</p>
                  <p className="mt-1 text-teal-50/80">
                    Open the guided sample environment without exposing credentials or mixing it with live company analysis.
                  </p>
                </div>
                <button type="button" className="button-secondary px-4 py-2 text-sm" onClick={handleDemoAccess} disabled={isLoading}>
                  {isLoading ? 'Opening demo...' : 'Open Demo'}
                </button>
              </div>
            ) : null}
          </motion.aside>

          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.8, delay: 0.35 }}
            className="glass-card mt-12 grid gap-2 p-5 md:grid-cols-[1.5fr,1fr,1fr,1fr,1fr] md:items-center"
          >
            <p className="font-display text-lg font-semibold text-slate-100">Sales Decision Intelligence Platform</p>
            {positioningPillars.map((pillar) => (
              <p key={pillar} className="text-sm text-slate-300 md:text-center">
                {pillar}
              </p>
            ))}
          </motion.div>
        </section>

        <section id="product-overview" className="section-container pt-24 md:pt-32">
          <Reveal className="grid gap-8 lg:grid-cols-[1fr,1fr]">
            <article className="glass-card p-8 md:p-10">
              <p className="text-xs uppercase tracking-[0.12em] text-teal-200/90">Problem</p>
              <h2 className="mt-3 font-display text-4xl font-semibold text-slate-50">Sales Growth Can Hide Bad Decisions.</h2>
              <p className="mt-4 text-slate-300">
                Revenue expansion often hides concentration, drift, and downside risk. Most teams discover those issues after
                the plan is already wrong. Resilytics surfaces them before leadership commits.
              </p>
              <ul className="mt-6 space-y-3 text-sm text-slate-300">
                {problemPoints.map((point) => (
                  <li key={point} className="flex items-start gap-2.5">
                    <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-cyan-300" />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
            </article>

            <article className="glass-card p-8 md:p-10">
              <p className="text-xs uppercase tracking-[0.12em] text-teal-200/90">Product philosophy</p>
              <h2 className="mt-3 font-display text-4xl font-semibold text-slate-50">Measure What Breaks First.</h2>
              <p className="mt-4 text-slate-300">Traditional analytics answers what happened. Resilytics answers what leadership should decide next:</p>
              <ul className="mt-6 space-y-3 text-sm text-slate-300">
                {philosophyPrompts.map((prompt) => (
                  <li key={prompt} className="flex items-start gap-2.5">
                    <span className="mt-1 inline-block h-2 w-2 shrink-0 rounded-full bg-cyan-300" />
                    <span>{prompt}</span>
                  </li>
                ))}
              </ul>
              <p className="mt-6 text-sm font-medium text-slate-200">We do not stop at reporting revenue. We pressure-test the decisions behind it.</p>
            </article>
          </Reveal>
        </section>

        <section id="core-systems" className="section-container pt-24 md:pt-32">
          <Reveal className="mx-auto max-w-4xl text-center">
            <h2 className="font-display text-4xl font-semibold text-slate-50 md:text-5xl">Core Systems</h2>
            <p className="mt-4 text-lg text-slate-300">Four layers that convert raw data into decision-ready revenue guidance.</p>
          </Reveal>

          <div className="mt-12 grid gap-6 md:grid-cols-2">
            {coreSystems.map((system, index) => (
              <Reveal key={system.title} delay={index * 0.1}>
                <motion.article
                  whileHover={{ y: -4, scale: 1.012 }}
                  transition={{ type: 'spring', stiffness: 320, damping: 22 }}
                  className="glass-card card-hover h-full p-7"
                >
                  <div className="mb-5 inline-flex rounded-lg border border-cyan-300/30 bg-cyan-400/10 p-2 text-cyan-200">
                    <system.icon size={18} />
                  </div>
                  <h3 className="font-display text-2xl font-semibold text-slate-100">{system.title}</h3>
                  <p className="mt-3 text-sm leading-relaxed text-slate-300">{system.description}</p>
                  <p className="mt-4 border-t border-slate-700 pt-4 text-sm font-medium text-slate-100">{system.statement}</p>
                </motion.article>
              </Reveal>
            ))}
          </div>
        </section>

        <section className="section-container pt-24 md:pt-32">
          <Reveal className="glass-card p-8 md:p-10">
            <p className="text-xs uppercase tracking-[0.12em] text-teal-200/90">Differentiation</p>
            <h2 className="mt-3 font-display text-4xl font-semibold text-slate-50 md:text-5xl">
              Not Business Intelligence. Decision Intelligence.
            </h2>

            <div className="mt-8 grid gap-4 md:grid-cols-2">
              <article className="metric-card">
                <p className="metric-label">Conventional stack</p>
                <ul className="mt-2 space-y-2 text-sm text-slate-300">
                  <li>Power BI shows metrics.</li>
                  <li>ERP systems store transactions.</li>
                  <li>Forecast tools extrapolate trend lines.</li>
                </ul>
              </article>
              <article className="metric-card">
                <p className="metric-label">Resilytics layer</p>
                <p className="mt-2 text-sm text-slate-200">
                  Turns sales data into business-health verdicts, downside probabilities, and ranked actions above your ERP,
                  CRM, and BI stack.
                </p>
              </article>
            </div>
          </Reveal>
        </section>

        <section id="use-case" className="section-container pt-24 md:pt-32">
          <Reveal className="glass-card p-8 md:p-10">
            <p className="text-xs uppercase tracking-[0.12em] text-teal-200/90">Use case scenario</p>
            <h2 className="mt-3 font-display text-4xl font-semibold text-slate-50 md:text-5xl">
              What You Can Decide In Minutes
            </h2>

            <div className="mt-8 grid gap-4 lg:grid-cols-2">
              <article className="metric-card">
                <p className="metric-label">Traditional dashboard response</p>
                <p className="mt-2 text-sm text-slate-300">Growth trend stable. Continue expansion.</p>
              </article>
              <article className="metric-card">
                <p className="metric-label">Resilytics response</p>
                <p className="mt-2 text-sm text-slate-100">
                  Concentration risk is too high to scale safely. Reduce exposure, test downside scenarios, and compare the
                  top mitigation strategies before changing the plan.
                </p>
              </article>
            </div>
          </Reveal>
        </section>

        <section id="who-it-serves" className="section-container pt-24 md:pt-32">
          <Reveal className="mx-auto max-w-4xl text-center">
            <h2 className="font-display text-4xl font-semibold text-slate-50 md:text-5xl">Who It Serves</h2>
          </Reveal>
          <div className="mt-12 grid gap-4 md:grid-cols-2">
            {audiences.map((audience, index) => {
              const icons = [Building2, Briefcase, ShieldCheck, Users];
              const Icon = icons[index] ?? Users;
              return (
                <Reveal key={audience} delay={index * 0.08}>
                  <motion.article
                    whileHover={{ y: -3, scale: 1.01 }}
                    transition={{ type: 'spring', stiffness: 320, damping: 24 }}
                    className="glass-card card-hover flex items-start gap-3 p-5"
                  >
                    <span className="mt-0.5 rounded-lg border border-cyan-300/30 bg-cyan-400/10 p-2 text-cyan-200">
                      <Icon size={16} />
                    </span>
                    <p className="text-sm text-slate-200">{audience}</p>
                  </motion.article>
                </Reveal>
              );
            })}
          </div>
        </section>

        <section id="security" className="section-container pt-24 md:pt-32">
          <Reveal className="glass-card p-8 md:p-10">
            <p className="text-xs uppercase tracking-[0.12em] text-teal-200/90">Security and Trust</p>
            <h2 className="mt-3 font-display text-4xl font-semibold text-slate-50 md:text-5xl">
              Operational safeguards for trusted decisions
            </h2>

            <div className="mt-8 grid gap-4 md:grid-cols-2">
              <article className="metric-card">
                <p className="metric-label">Control layer</p>
                <ul className="mt-2 space-y-2 text-sm text-slate-300">
                  <li>Encryption in transit and at rest</li>
                  <li>Tenant-isolated data boundaries</li>
                  <li>Model and policy version audit trails</li>
                </ul>
              </article>
              <article className="metric-card">
                <p className="metric-label">Governance posture</p>
                <ul className="mt-2 space-y-2 text-sm text-slate-300">
                  <li>Role-based access controls</li>
                  <li>Security roadmap shared during pilot onboarding</li>
                  <li>Executive review-ready reporting workflows</li>
                </ul>
              </article>
            </div>
          </Reveal>
        </section>

        <section id="subscription" className="section-container pt-24 md:pt-32">
          <Reveal className="mx-auto max-w-4xl text-center">
            <p className="text-xs uppercase tracking-[0.12em] text-teal-200/90">Subscription</p>
            <h2 className="mt-3 font-display text-4xl font-semibold text-slate-50 md:text-5xl">Choose your launch fit</h2>
            <p className="mt-4 text-lg text-slate-300">
              Pricing aligned to data complexity, team cadence, and decision depth.
            </p>
          </Reveal>

          <div className="mt-12 grid gap-6 lg:grid-cols-2 xl:grid-cols-4">
            {plans.map((plan, index) => (
              <Reveal key={plan.name} delay={index * 0.1}>
                <motion.article
                  whileHover={{ y: -4, scale: 1.012 }}
                  transition={{ type: 'spring', stiffness: 320, damping: 22 }}
                  className={`glass-card card-hover h-full p-7 ${index === 1 ? 'ring-1 ring-cyan-300/35' : ''}`}
                >
                  <p className="text-xs uppercase tracking-[0.12em] text-cyan-200/80">{plan.badge}</p>
                  <h3 className="mt-2 font-display text-2xl font-semibold text-slate-100">{plan.name}</h3>
                  <p className="mt-2 text-2xl font-semibold text-slate-50">{plan.price}</p>
                  <ul className="mt-5 space-y-3 text-sm text-slate-300">
                    {plan.features.map((feature) => (
                      <li key={feature} className="flex items-start gap-2.5">
                        <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-cyan-300" />
                        <span>{feature}</span>
                      </li>
                    ))}
                  </ul>
                  <button
                    type="button"
                    className="button-secondary mt-6 w-full justify-center"
                    onClick={() => navigate('/register')}
                  >
                    Get Started Free
                  </button>
                </motion.article>
              </Reveal>
            ))}
          </div>
        </section>

        <section className="section-container pt-24 md:pt-32">
          <Reveal className="glass-card p-8 text-center md:p-12">
            <h2 className="font-display text-4xl font-semibold text-slate-50 md:text-5xl">
              Decide Before Risk Compounds.
            </h2>
            <p className="mx-auto mt-5 max-w-3xl text-lg text-slate-300">
              In stable quarters, weak signals stay hidden. In volatile ones, they get expensive. Resilytics makes
              revenue risk measurable, comparable, and actionable before you commit spend.
            </p>
            <p className="mt-5 text-lg font-semibold text-slate-100">Turn Sales Data Into Decisions.</p>
            <div className="mt-8 flex flex-wrap justify-center gap-4">
              <button
                type="button"
                className="button-primary"
                onClick={() => navigate('/register')}
              >
                Get Started Free
                <ArrowRight size={16} />
              </button>
              {demoEnabled ? (
                <button
                  type="button"
                  className="button-secondary"
                  onClick={handleDemoAccess}
                  disabled={isLoading}
                >
                  {isLoading ? 'Opening Demo...' : 'Try Demo Workspace'}
                </button>
              ) : null}
            </div>
          </Reveal>
        </section>
      </main>
    </div>
  );
}
