# DevAtlas

All your projects, one view. A private monitoring dashboard for
everything you build — live status, response times, incidents,
deploys, commits and a combined activity timeline, plus a local
agent that watches services running on your own laptop.

![Overview](docs/screenshots/overview.png)

## What it does

- **Status engine** — every project with a URL is probed on its
  own interval. A slow first answer gets one long wake-up retry,
  so a sleeping free-tier backend reads "Cold start — woke in
  42 s", never "down". Responses over 2 s are "Slow"; the
  threshold is shown in the UI, not hidden.
- **Overview** — live / slow / down / unverified / no-URL /
  local buckets, a status-mix bar, per-project response bars and
  sparklines, 90-day uptime strips. Every number comes from real
  check rows; a project with no data says so.
- **Project detail** — response-time graph (24 h raw points,
  7 d / 30 d hourly avg + p95 buckets) with the slow threshold
  drawn, down periods shaded, slow segments in amber, and gaps
  where nothing was measured — never drawn as zero. Deploy and
  commit sections, incident history, quick links.
- **Incidents** — open automatically after 2 consecutive down
  checks (or 3 slow), escalate slow → down, auto-resolve on
  recovery. Acknowledge / resolve by hand when you know better.
- **Activity** — one timeline across all projects: incidents,
  status flips, deploys, commits.
- **Integrations** — GitHub sync (latest commits per repo) and
  Render deploy sync. Both show honest "not configured" states
  until you add keys.
- **Local agent** — services on your laptop (n8n, wacrm, Canvix,
  DevAtlas itself…) can't be probed from outside, so a small
  stdlib-only Python agent on the laptop reports their health
  every minute. They become first-class projects: same badges,
  incidents and activity. When the laptop is off they read
  **Laptop off** — grey, never down.
- **Flap-damping** (opt-in, Settings → Monitoring) — a status
  must persist for N consecutive checks before badges and
  Activity treat it as real, so a service answering 1.9 s /
  2.1 s around the slow threshold stops flip-flopping. Off by
  default; incidents are unaffected.
- **Retention** — raw checks are kept 35 days, then rolled into
  hourly aggregates, so 90-day uptime strips keep their history
  while the checks table stays bounded.

![Project detail](docs/screenshots/rung-detail.png)

## Stack

- **Frontend:** React + Vite + TypeScript, Tailwind, Recharts
  (detail graph + Analytics only — the Overview's bars and
  sparklines are hand-rolled, so first paint stays light)
- **Backend:** FastAPI + SQLAlchemy + Alembic, in-process poller
- **Database:** PostgreSQL (Neon)
- **Design:** indigo `#5E6AD2` on slate-950, Inter + JetBrains
  Mono (self-hosted), CSS 3D / GPU-cheap motion only — no
  three.js/WebGL, no AI look

## Running it

Prerequisites: Python 3.12+, Node 20+, a PostgreSQL database.

Backend:

```powershell
cd backend
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create `.env` in the repo root (never commit it):

```
DATABASE_URL=postgresql+psycopg://…   # Neon pooled URL
SECRET_KEY=…                          # long random string; backend refuses to boot without it
DEVATLAS_OWNER_PASSWORD=…             # seeds the owner account on first boot   # owner password for backend/scripts/seed_owner.py (owner email is set in that script)
RENDER_API_KEY=…                      # optional: enables Render deploy sync            # optional; enables Render deploy sync
```

`.env.example` lists every variable, including `CORS_ORIGINS` and
`FRONTEND_URL` (both default to `http://localhost:5173`).

Then:

```powershell
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8016
```

Migrations run automatically on startup (Alembic). The poller
starts with the app — no separate worker.

Frontend:

```powershell
cd frontend
npm install
npm run dev        # http://localhost:5173, /api proxied to :8016
```

On Windows, `start-backend.bat` / `start-frontend.bat` /
`start-local-agent.bat` in the repo root start each piece.

## Local agent setup

1. In DevAtlas: **Settings → Local agent → Create agent**. The
   token is shown once — only its SHA-256 hash is stored.
2. Add the services the agent should probe (name, host, port,
   health path). Each becomes a local project, or link an
   existing local-only project. Tip: use host `localhost` for
   services bound to IPv6 `::1` (Vite does this) — `127.0.0.1`
   won't reach them.
3. On the laptop: copy `local-agent/devatlas-agent.example.json`
   to `local-agent/devatlas-agent.json`, paste the token, and
   list the same service slugs. The real config is git-ignored.
4. Run `start-local-agent.bat` (or
   `py -X utf8 local-agent/devatlas_agent.py`). The agent probes
   every 60 s, backs off when the backend is unreachable, and
   never crash-loops. `local-agent/agent.log` has its output.

To start the agent at logon, register a scheduled task
(optional, your call):

```powershell
Register-ScheduledTask -TaskName "DevAtlas Agent" `
  -Action (New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c D:\Projects\mission-control\start-local-agent.bat") `
  -Trigger (New-ScheduledTaskTrigger -AtLogOn) `
  -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries)
```

![Local agent settings](docs/screenshots/settings-agent.png)

## Render deploy sync

Deploy sections stay honestly empty until configured:

1. Create a Render API key (Render dashboard → Account Settings
   → API Keys) and put it in `.env` as `RENDER_API_KEY`.
2. In each project's **Integrations** settings, save the Render
   service ID (`srv-…`).
3. Use **Sync now** — the last 10 deploys appear on the detail
   page and in Activity.

GitHub sync needs no key for public repos (rate-limited);
link a repo URL in Edit and sync.

## Security

Email verification, login rate limiting + lockout, optional
TOTP 2FA (no SMS), HttpOnly cookie sessions with CSRF
double-submit + Origin checks, refresh-token reuse revocation,
rate limits on every sensitive endpoint, input validation,
security headers, fail-fast `SECRET_KEY`, agent tokens stored
as SHA-256 hashes only, no secrets in code or logs. The agent
report endpoint authenticates with a bearer token (no ambient
authority, so CSRF does not apply there).

## Tests

```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests/ -q
```

141 tests cover auth, the poller, incidents, integrations,
activity, the local agent, flap-damping and rollups.

## Performance

Production build, Lighthouse (simulated mobile throttling,
authenticated): Overview **93**, project detail **92**, login
**93**; Accessibility **100**, Best Practices **100** on all
three. Entry chunk 147 kB; Recharts (446 kB) loads only on the
detail page and Analytics tab. `robots.txt` disallows indexing
— this is a private dashboard.

## Status

Batches 1–8 complete: foundation, status engine, overview UI,
incidents, integrations, detail + activity, local agent, launch
polish. v1 is "done" after 7 days of own use. AI features are
planned for a later batch, after v1 monitoring is proven.
