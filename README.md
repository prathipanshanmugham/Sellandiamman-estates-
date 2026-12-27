# Sellandiamman Estates: website, staff app and customer portals

Real-estate services from five branches (Perundurai, the head office, then Erode, Kadambur, Sathyamangalam and
Namakkal). One address serves the public website, the staff app at `/erp`, the portals for tenants (`/tenant`), owners
or lessors (`/owner`), buyers (`/buyer`) and investors (`/investor`), and an address for AI agents (`/api/mcp`).

- Server: FastAPI and MongoDB. Screens: React (Create React App) and Tailwind. Caddy in front, everything in Docker.
- To put it on a server: [DEPLOYMENT.md](DEPLOYMENT.md). What changed: [WHATS_NEW.md](WHATS_NEW.md).
  AI agents: [docs/AI_AGENTS.md](docs/AI_AGENTS.md).

## What is in it

**Website**: home page (sections chosen in the website editor), search with filters and a map, a page for every listing
(photos, facts, brochure, questions and visits), short stays with free dates and the exact price, a page for every town
and locality, saved listings side by side, guides, "tell us what you look for", "list your property" with photos and the
place on a map, services, contact, legal pages. Every page is also served with its text, data and schema.org facts, so it
shows at once and search engines and AI assistants can read it.

**Staff app** (`/erp`), in the order of the menu:

| Part | What it holds |
|---|---|
| Today | To-do list for each role, calendar, tasks, approvals |
| Sales | Enquiries, site visits, deals (offers, commission, shares, invoice), customers |
| Properties | Properties (check, authorise, publish), owners, agreements for stamp paper (Word, PDF), documents |
| Rentals | Rent and bills due, leases (deposit, handover, renewal), owner payouts and monthly statements |
| Care | Service requests from customers, repairs and vendors |
| Short stays | Calendar, bookings, homes and platforms (Airbnb, Booking.com and others through iCal), figures |
| Money | Invoices, expenses, ledger, investors and projects, business figures, company health, reports, calculators |
| Website | Website editor, guides (Insights), campaigns |
| Company | Team chart, branches and places, users and roles, passwords (vault), AI agents, settings, activity log |

**Customer portals** (`/login`, one sign-in page for each kind of customer; staff make the logins):
tenants see rent, EB, water and other bills, receipts and the deposit, pay by UPI or bank and raise requests; owners see
rent received, monthly statements, bills, repairs and stays; buyers follow their purchase; investors see holdings, payouts
and statements. Everyone has their papers, their requests and their account.

**Staff sign-in** is in the footer of the website (`/erp/login`).

## Where things are

```
backend/server.py            starts the app (uvicorn server:app)
backend/app/
  main.py                    puts the parts together: routes, start-up, health
  core/                      sign-in, roles and permissions, branches, dates, files, images, messages, settings, cache
  domain/                    the rules, without database or web: rent, commission, stays, returns, health score, listings
  services/                  the work: leases and bills, invoices and ledger, statements, stays, investors, search pages
  api/staff | portal | public   the addresses the screens call, one file for each subject
  documents/                 PDFs and Word files
  ai/                        AI agents and the MCP address
  jobs/                      reminders (hourly) and calendar sync (every 15 minutes)
  setup/                     indexes, migrations, sample data
backend/tests/               tests against the running server, and of the rules

frontend/src/
  App.js                     every address and what it needs
  shared/                    calls to the server, sign-in, forms, tables, dates and money, map, logo
  site/  signin/  portal/  staff/   the four parts; every page is its own small file, loaded when it is opened
  demo/                      the hosted preview (recorded answers instead of a server)
deploy/                      Caddy and nginx set-up, web image      scripts/  backup, restore, logo
```

A page never asks the database; a service never knows about the web; a rule never knows about either. The staff screens,
the portals, the AI agents and the PDFs all use the same services, so a figure is worked out in one place.

## Roles (checked on the server; r = read, w = write, a = approve, e = export, p = publish)

| Role | Key access |
|---|---|
| Super Administrator | Everything incl. users, settings, audit |
| Owner / Director | All business modules incl. approvals and finance; users/settings read |
| Branch / Operations Manager | Leads, customers, properties (verify/publish), deals, leases, maintenance, short-stay, agreements, CMS, CEO dashboard; finance read; own branch only |
| Sales / Brokerage Agent | Own assigned leads, deals, properties only; no finance |
| Property Manager | Own leases, maintenance, documents; properties read |
| Finance / Accountant | Finance read/write/export, investors, CEO dashboard, reports |
| Marketing | Publish listings, CMS and Insights, campaigns; internal address/notes/owner hidden |
| Short-Stay Operations | Bookings, cleaning tasks, maintenance; sees check-in instructions |
| Read-Only Auditor | Read and export reports and audit log, no writes |
| Owner / Lessor (portal) | Only their own records, through `/api/portal/*` and `/api/my/*` |
| Investor (portal) | Only their own holdings, payouts and shared documents, through `/api/investor/*` and `/api/my/*` |
| Tenant (portal) | Only their own leases, bills, receipts and requests, through `/api/tenant/*` and `/api/my/*` |
| Buyer / Client (portal) | Only their own enquiries, deals, visits and requests, through `/api/buyer/*` and `/api/my/*` |

Full table: `PERMS` in `backend/app/core/roles.py`. The administrator and the director see every saved password; branch
managers, accountants, marketing and the short-stay team may add some; the auditor and customers never see the vault.

Staff with branches on their account see only those branches. Directors and administrators see all and can pick one
(sent as `X-Branch`). A record outside someone's reach answers 404; a refused action answers 403 and is written in the
activity log. A change of a commission, a refund and a reversal in the ledger need a second person with approve rights.

## Money rules

- Six separate ledgers: `company`, `owner_funds`, `deposits`, `commission_payable`, `shortstay_owner`, `investor_funds`.
  Every entry carries its branch. Only paid invoices and settled management and short-stay fees are company income.
- An entry is never changed; a mistake is reversed, by a second person.
- Payments, rent, bills, payouts and every form carry a key of their own (`X-Once`, `idempotency_key`), so a second click
  or a lost connection never saves anything twice.
- Rent, bills and deposits follow the lease and the calendar of India. A settled statement never changes; what comes in
  late goes into the next one. Payouts are never automatic: staff write down the bank reference.
- The nights of a stay are kept one by one with a unique index, so two people cannot book the same dates.
- GST is off until your accountant sets the rate. Money has two decimals and is rounded at every step.

## Working on it

```bash
cd backend && pip install -r requirements-dev.txt && cp .env.example .env    # MONGO_URL=mongomock://local needs no database
uvicorn server:app --port 8001 --reload                                      # SEED_DEMO=true makes sample data
cd frontend && yarn install && yarn start                                    # sends /api to :8001
cd backend && python -m pytest tests -q                                      # needs the server above, with VAULT_KEY set
```

Sample people (never on the live server): `ADMIN_EMAIL`, and `director@`, `branch.manager@`, `sales.agent@`,
`property.manager@`, `accountant@`, `marketing@`, `shortstay.ops@`, `auditor@`, `tenant@`, `owner@`, `buyer@`,
`investor@demo.sellandiamman.test`, with `DEMO_PASSWORD`.

**Preview without a server**: `demo/export.py` starts the app with sample data, goes through every page as every kind of
person and records the answers; `yarn build:preview` and `demo/package.py` turn that into one page. It also reports every
call that failed on the way, so it is a quick check of the whole app.

## Keeping data

Customers and enquiries: download what is held or erase it on request (customer page), or three years after the last
contact. Consent is kept with its history. Money records: eight years (ask your accountant). KYC papers only when needed.

## What needs your own accounts

- **Email** (SMTP): password links and messages to staff. Without it, links are shown on the screen to be sent by hand.
- **WhatsApp**: links that open a chat with your number. No automatic messages.
- **Cloudflare Turnstile**: an "I am human" check on the website's forms, if you want one.
- **Maps**: OpenStreetMap; with many visitors use a map provider with a key.
- **Booking platforms**: calendars go both ways through iCal. Names, phones and amounts are not in those calendars, so
  staff add them. No channel manager and no online payments.
- **Accounts and GST**: CSV files for your accountant.

## Good to know

One backend process: reminders and visitor limits live in its memory. Legal pages and agreements are drafts for your
lawyer, stamp duty figures are estimates to confirm with the sub-registrar. The website shows about where a property is,
never the exact spot.

The logo (grey S, red A, wordmark) is traced from your artwork by `scripts/brand/build_brand.py`, which writes
`frontend/src/shared/brand/mark.js`, `backend/app/documents/brand.py` and every icon in `frontend/public`.
