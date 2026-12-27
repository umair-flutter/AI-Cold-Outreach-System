# AI Cold Outreach System

Finds target companies, researches each website, writes a personal first line with AI, sends 3-step
sequences from warmed-up inboxes, stops the moment someone replies, and pushes interested leads to
HubSpot + Slack.

**Stack:** FastAPI · SQLAlchemy (Supabase/Postgres or SQLite) · Claude (default) or OpenAI ·
ZeroBounce/NeverBounce · Apollo · Instantly v2 / Smartlead / built-in SMTP · HubSpot · Slack · Next.js 15 dashboard.

> **Clay-level research and buying signals, Instantly-style sending, an autopilot that answers hot
> leads, and a client portal that bills per held meeting, in one self-hosted app, with no credits.** See [the market gap it fills](docs/MARKET_GAP.md).

## What makes it different

| | |
|---|---|
| 🤖 **Autopilot** | Approve a campaign once, then it runs itself: new leads are verified, researched, given a personal opener and enrolled (best buying signal first, daily limit, flagged openers wait for you). Interested replies get your booking link in the same thread after a delay you choose. Daily Slack report. |
| ⚡ **Free buying signals** | Research also reads the careers page and detects hiring for sales roles, funding, launches, expansion, customer counts and tech stack, each with the exact sentence as proof. Filter by signal, open emails on "why now", use `{{signal}}`. No per-lookup credits like Clay. |
| 🤝 **Client portal with pay-per-meeting billing** | One private, white-label link per client: live results, every meeting with the prospect's own reply as proof, and the amount due (held meetings only, or every booked meeting). Replaces paid per-client portal add-ons and billing spreadsheets. |
| 🌍 **Openers in the prospect's language** | German site, German first line. Works for 18 languages. |

## Screenshots

| Dashboard | Leads (signals + AI opener) |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Leads](docs/screenshots/leads.png) |
| **Campaign sequence (A/B subjects, variables)** | **Replies (AI-labelled, unified inbox)** |
| ![Campaign](docs/screenshots/campaign-detail.png) | ![Replies](docs/screenshots/inbox.png) |
| **Campaigns** | **Deliverability (SPF / DKIM / DMARC)** |
| ![Campaigns](docs/screenshots/campaigns.png) | ![Deliverability](docs/screenshots/deliverability.png) |
| **Autopilot: the campaign runs itself** | |
| ![Autopilot](docs/screenshots/autopilot.png) | |
| **Buying signals on a lead (with proof)** | **Client portal: results, proof, amount due** |
| ![Lead signals](docs/screenshots/lead-signals.png) | ![Client portal](docs/screenshots/client-portal.png) |
| **Client portal settings (white-label)** | **Meetings** |
| ![Portal settings](docs/screenshots/settings-portal.png) | ![Meetings](docs/screenshots/meetings.png) |

## Quick start (local, no API keys needed)

The backend starts in **dry-run mode**: nothing is sent and no paid API is called, but every step really runs
(website scraping, the job queue, the review flow, reply handling), so you can try the whole pipeline first.

```powershell
copy backend\.env.example backend\.env
docker compose up --build
```

Open http://localhost:3000 and sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `backend/.env`.
**Change both, plus `SECRET_KEY` and `WEBHOOK_SECRET`, before going live.**

Without Docker:

```powershell
cd backend; pip install -r requirements.txt; uvicorn app.main:app --reload
```

```powershell
cd frontend; npm install; npm run dev
```

Run tests: `cd backend; python -m pytest -q`

## How it works

1. **Import** leads from CSV (columns auto-detected, extra columns become `{{variables}}`) or Apollo search.
   Duplicates and do-not-contact addresses are skipped.
2. **Verify**: syntax, MX record, disposable, role (`info@`), and personal-email checks run first, then ZeroBounce or NeverBounce. Bad addresses are removed.
3. **Research + personalise**: scrape the homepage and About page (max 2,000 chars). The AI writes a 1–2 line
   opener that cites a real detail from the site, guesses a pain point, and scores ICP fit. A quality gate
   flags clichés ("impressive", "I came across…") and lines with no site-specific detail.
4. **Review**: a human reads 20 random fully rendered emails, edits lines or the prompt, regenerates, and **approves**.
   Launch is blocked until this happens and until a sender name, company and postal address are set.
5. **Send** via Instantly/Smartlead (finished copy is uploaded as per-lead variables) or the built-in SMTP
   sender (rotation, 30/day cap, warm-up ramp, send windows per timezone, threaded follow-ups).
6. **Replies** arrive by webhook or IMAP. Any reply stops the sequence (and colleagues at the same company).
   AI labels: interested / not now / not interested / unsubscribe / out of office / wrong person / bounce.
   Interested → HubSpot contact + note + Slack alert + task. Unsubscribe → do-not-contact list.
7. **Dashboard**: sent, opened, replied, interested, meetings, bounces, per campaign and per A/B variant.

## Features added beyond the original spec

| Area | What |
|---|---|
| Agency | Workspaces (one per client) with separate leads, inboxes, keys and reports |
| Safety | Auto-pause a campaign above 3% bounces; max 2 contacts per company; a lead is never in two live campaigns at once; final do-not-contact check right before every send |
| Deliverability | SPF / DKIM / DMARC / MX / Spamhaus checks re-run daily; inboxes on blacklisted domains pause themselves; your main domain can't be used to send; new inboxes ramp up 5/day + 5 per week; plain-text emails; one-click `List-Unsubscribe` header (Gmail/Yahoo rule) |
| Copy | Spintax `{a\|b}`, `{{var\|fallback}}`, spam-word checker, empty-variable warnings, A/B subjects with winner detection |
| Replies | Unified inbox, AI-suggested responses, manual relabel, out-of-office pushes the next step back instead of stopping, referrals become new leads, "not now" creates a task 90 days out |
| Pipeline | LinkedIn connect/message and call steps become manual tasks; booking-link click tracking; Calendly / Cal.com webhook → meetings; pay-per-meeting billing report |
| Compliance | GDPR data export and erasure (erased addresses stay suppressed), audit log, B2B-only by default, opt-outs can't be removed from the do-not-contact list |
| Reliability | DB-backed job queue (no Redis), Claude → OpenAI fallback, SSRF-safe scraper, integration keys encrypted at rest |

## Going live checklist

1. Buy 2–3 secondary domains, set SPF/DKIM/DMARC, and warm the inboxes for 2–3 weeks. Add them under
   **Deliverability** until every check is green.
2. In **Settings**, fill in the compliance fields and your offer/ICP, and paste in your API keys.
3. Set `DRY_RUN=false`, and set `PUBLIC_BASE_URL` to the API's public HTTPS URL (unsubscribe and click links use it).
4. Paste the webhook URLs from **Settings → Webhooks** into Instantly/Smartlead and Calendly/Cal.com.
5. Test on 50 companies, review the sample, then approve and launch.

**Supabase:** set `DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@db.<project>.supabase.co:5432/postgres`.
Tables are created on first start.

**AI models:** default `claude-opus-5-5` for personalisation (low effort, server-side refusal fallback enabled) and
`claude-haiku-5-5` for reply classification. Change them with `ANTHROPIC_MODEL` / `ANTHROPIC_FAST_MODEL`.

## Rules (CAN-SPAM / GDPR)

Real sender name, physical postal address and an easy unsubscribe in every email (added automatically);
B2B contacts only; honour opt-outs immediately and permanently. This tool enforces those defaults, but you are
responsible for the lists you import and the laws in your recipients' countries.
