# Deploying Resilytics

Your site deploys **automatically from GitHub**. You do not run any Vercel or
Railway command yourself — you just push your code to GitHub, and both platforms
rebuild on their own.

- **Frontend** (resilytics.in) → Vercel, rebuilds on every push to `main`.
- **Backend + worker** → Railway, rebuilds on every push to `main`.

So "deploy" = "push to GitHub". That's it.

---

## Deploy in 3 commands

Open **PowerShell** (or Git Bash) and run:

```powershell
cd "E:\Academic Year\resilytics"
git add -A
git commit -m "Describe what changed here"
git push origin main
```

That's the whole deploy. Vercel picks it up in ~1–2 minutes; Railway in ~2–4.

> Tip: before `git add -A`, run `git status` to see everything that will be
> committed. `-A` stages *all* changed files, not just today's.

---

## After you push — verify it went live

1. **Watch the build finish**
   - Frontend: vercel.com → your Resilytics project → **Deployments** (wait for "Ready").
   - Backend: railway.app → your project → the backend service → **Deployments**.

2. **See the new frontend (favicon + UI)**
   The browser caches the old favicon and assets hard. To be sure you're looking
   at the new build, do ONE of these:
   - Open resilytics.in in an **Incognito window** (Ctrl+Shift+N), or
   - **Hard refresh**: Ctrl+Shift+R.

   If the tab icon is still the old blue "R", it's cached — incognito will show
   the real one.

3. **Backend health check**
   Visit `https://<your-backend>.up.railway.app/health/live` — it should return OK.

---

## Two settings that live on the platform, not in code

These are **not** deployed by `git push` — you set them once in the dashboard:

- **Gemini API key** — Railway → backend service → **Variables** →
  set `GEMINI_API_KEY` (and make sure `LLM_ENABLED=true`). Save; Railway redeploys.
  Without this, the AI copilot falls back to deterministic answers in production.
- **Any other secrets** (`JWT_SECRET_KEY`, `DB_*`, `INTERNAL_API_KEY`) — same place.

---

## If something looks wrong after deploy

- **Old UI still showing** → it's browser cache (see step 2) or the build hasn't
  finished yet (see step 1). It is almost never a code problem.
- **Frontend can't reach backend** → check `VITE_API_BASE_URL`. On Railway it's
  set in `railway.frontend.toml`; on Vercel it's an Environment Variable in the
  project settings. It must point at your live backend URL.
- **Backend build fails** → check the Railway build logs; a missing Python package
  means it needs adding to `backend/requirements.txt`, then push again.

---

## Rolling back

If a deploy breaks something:
- **Vercel**: Deployments → find the last good one → **Promote to Production**.
- **Railway**: Deployments → the last good build → **Redeploy**.

No code change needed to roll back.
