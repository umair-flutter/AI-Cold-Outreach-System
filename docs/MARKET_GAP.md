# The market gap this product fills

## Who it's for

1. **Lead-gen agencies** that run outbound for several clients and want to be paid per meeting.
2. **Founders and small sales teams** (1–20 people) who want personal cold email that books meetings,
   without paying for three or four separate tools.

## What's missing in today's tools

Teams that do personal outbound today usually stitch together three or four products:

| Job | Typical tool | The gap |
|---|---|---|
| Find leads | Apollo, ZoomInfo | Credits, and the data is only a starting point |
| Research, signals, AI first lines | Clay | Every lookup and AI step costs credits. Since March 2026 Clay bills two meters (data credits plus actions), so complex workflows get expensive fast |
| Send from warmed inboxes | Instantly, Smartlead, lemlist | No signal layer at all. Smartlead has no contact database, intent data or buying signals. Support and billing are the most common complaints |
| Client reporting | Add-on portals | About $29 per client workspace per month (Smartlead white-label), or $599–$799/month agency plans (QuickMail) |
| Pay-per-meeting billing | Spreadsheets, or a done-for-you agency | No tool links a booked meeting, proof that it was held, and the invoice amount |

**Three gaps stand out:**

1. **Signals cost extra and live in a separate tool from sending.** "Why now" timing (the company is hiring
   salespeople, just raised a round, just launched) is what lifts reply rates. Today it means paying Clay
   per lookup and then moving the data into a sending tool.
2. **Agencies can't prove results the way their clients want to pay.** Clients want to pay for meetings that
   actually happen. Agencies have to build that report by hand: meeting list, no-shows, amount due, and
   proof that each meeting came from outreach.
3. **Personalisation is English-first.** Openers for German, French or Spanish companies are written in
   English unless someone writes a custom prompt.

## How this product fills them

### 1. Free buying signals, built into research ⚡
The app already reads each prospect's homepage and About page. It now also reads the careers page and
detects:

- **Hiring for sales or growth roles** (SDR, Account Executive, Head of Growth…), found on the careers page
  only, so a sales-tool homepage pitch isn't mistaken for a job ad
- **General hiring**, **funding rounds**, **product launches**, **expansion** into new markets,
  **customer-count claims** and **awards**
- **Tech stack** from page scripts (HubSpot, Salesforce, Intercom, Stripe, Shopify, Webflow…)
- **Site language**

Each signal keeps the exact sentence it came from, so a person can check it. Leads get a 0–100 signal score.
You can filter leads to "⚡ buying signals", add only signal leads to a campaign, and use `{{signal}}` and
`{{tech_stack}}` in templates. The AI is told to open on the strongest signal, which answers "why now".

**No credits and no extra tool.** It runs on the same page fetches the research step already makes.

Tested on live sites: Supabase and Vercel were both flagged as hiring Account Executives, and python.org
for a new release announcement.

### 2. Autopilot: approve once, then it runs itself 🤖
Today someone has to click through every stage: verify, research, personalise, add to a campaign, launch,
and answer the "yes" replies fast enough. With Autopilot turned on for an approved campaign, the app
checks every 5 minutes and:

1. verifies new leads
2. researches them and writes the opener
3. enrols the leads that pass the gates (no quality flags, ICP above your minimum, optionally a buying
   signal), strongest signal first, up to a daily limit, and starts their sequence
4. (opt-in) answers clear "interested" replies in the same thread with your booking link, after a delay
   you choose so you can reply first
5. sends a daily Slack report

Humans stay in charge of what matters: the campaign must be approved before Autopilot does anything,
flagged openers wait for review, and every email still goes through the do-not-contact check, the
2-per-company limit and the bounce guard. Speed matters most on hot replies, and this tool answers them
in minutes, even at 2 a.m.

### 3. White-label client portal with pay-per-meeting billing 🤝
One private link per client workspace, with no login for the client:

- The agency's own brand name, colour and logo
- Live results: companies contacted, replies, interested, meetings booked and held
- **Every meeting with proof**: company, contact, campaign, and the prospect's own "yes" reply quoted
- **Amount due** under the agreed rule: *held meetings only* (no-shows are free) or *every booked meeting*
- No email addresses on the shared page (first name, last initial, title and company only)
- One click makes a new link (the old one stops working immediately) or turns the portal off

This replaces a paid per-client portal add-on and a billing spreadsheet, and it supports the pricing model
agencies most want to sell: pay per meeting.

### 4. Openers in the prospect's language 🌍
If a prospect's website is in German, French, Spanish, Dutch, Arabic, Japanese or one of 12 other languages,
the AI writes the first line and pain point in that language. You can turn this off per workspace.

## What it already had that competitors charge for

- Human review of 20 rendered emails before any launch, plus an automatic cliché filter for openers
- Workspaces per client, auto-pause above 3% bounces, a cap of 2 contacts per company, and a final
  do-not-contact check before every send
- SPF/DKIM/DMARC/blacklist checks every day, inbox warm-up ramp, one-click unsubscribe header
- Reply classification, out-of-office handling that delays the next email, and referrals turned into new leads
- HubSpot and Slack hand-off, plus Calendly and Cal.com meeting tracking
- Self-hosted: your data, your keys, no per-seat pricing

## Positioning

> **Clay-level research and buying signals, Instantly-style sending, an autopilot that answers hot
> leads, and a client portal that bills per held meeting, in one self-hosted app, with no credits.**

## Pricing idea

| Plan | For | Price idea |
|---|---|---|
| Founder | 1 workspace, own inboxes | $49/month |
| Agency | Unlimited client workspaces + client portal | $199/month |
| Performance | Agencies charge their clients per held meeting, and the portal shows the bill | The agency sets the price, e.g. $150–$300 per held meeting |

## Sources

- Instantly vs Smartlead user feedback (vendor-published, so biased): https://instantly.ai/blog/instantly-smartlead-user-feedback/
- Smartlead review, "no contact database, no intent data, no buying signals": https://stacksheriff.com/tools/smartlead-review/
- Instantly reviews, support and billing complaints: https://tomba.io/blog/instantly-reviews
- Clay's 2026 two-meter pricing: https://www.tooljunction.io/blog/clay-pricing-2026-plans-credits-costs and https://www.zeliq.com/blog/clay-pricing
- White-label portal pricing (Smartlead $29 per client, QuickMail $599–$799): https://prospeo.io/s/white-label-sales-automation and https://quickmail.com/client-reporting-tools
- Pay-per-held-meeting service model: https://www.sortlist.com/agency/outboundwell

*Competitor prices change often. Check each vendor's pricing page before using these numbers in sales material.*
