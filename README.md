# Motor Claim AI: working POC

An end-to-end motor insurance claims platform: first notice of loss (FNOL) → documents → coverage → damage → fraud → triage → settlement → maker-checker approval → payment → closed. It implements the design in [sadiqgpasha89/motor-claim-ai](https://github.com/sadiqgpasha89/motor-claim-ai) as running software. All data is synthetic.

## Run it

```bash
# Docker (one command)
docker compose up --build        # http://localhost:8000  (API docs: /api/docs)

# or locally
make setup && make run           # builds the UI, serves it from FastAPI on :8000
# dev mode: (cd backend && .venv/bin/uvicorn app.main:app --reload) and (cd frontend && npm run dev)
make test                        # 51 backend tests
```

Demo logins, all with password `Demo@1234`: `policyholder@demo.in`, `handler@demo.in`, `manager@demo.in`, `finance@demo.in`, `surveyor@demo.in`, `siu@demo.in`, `auditor@demo.in`. The login page has a persona picker.

## Demo walkthrough

| Persona | Try this |
|---|---|
| Policyholder | **File a claim** (4-step wizard, attach the sample document), watch the journey rail. Customers never see fraud, agent traces or audit. |
| Handler | CLM-00003 is waiting for approval; CLM-00009 is a human-review case (expired policy). |
| Manager | Approvals queue: CLM-00005, CLM-00007 (flood total loss). Only managers can reject. |
| Surveyor / SIU | CLM-00004 (inflated garage estimate), CLM-00006 (fraud score 0.73, which only routes to a person). |
| Finance | The **Payments** queue lists every approved claim awaiting release (including auto-approved fast-track ones): release payment, then confirm the bank credit to close. |
| Manager (SLA) | Call `POST /api/v1/sla/escalations/run` (or any scheduler) to raise a manager task for each at-risk or breached claim. |
| Auditor | Audit trail with hash-chain verification. |

## Use-case library and evidence viewer

The demo ships with 61 synthetic claims across 14 categories (fast-track, glass, collision, natural calamity, vandalism, overturning, flood, fire, theft, total loss, EV, fraud signals, estimate checks and coverage questions). Each is replayed through the real pipeline at start-up, so its state is what the agents and approval rules actually produce. Browse them under **Use-case library**. Seed ids are deterministic, so serverless instances that each seed their own copy stay consistent.

Damage photos are generated PNG illustrations. Open any document from a claim to view it in the viewer (arrow keys to move, Esc to close, zoom and download). Files are served by an authenticated endpoint, `GET /claims/{id}/documents/{doc_id}/file`, which follows the same access rules as the claim.

## Architecture

- **Backend**: FastAPI, SQLAlchemy 2 (SQLite by default; set `DATABASE_URL` for Postgres), JWT auth, correlation IDs, JSON logs.
- **Frontend**: Vite, React 18, TypeScript (strict), Tailwind, TanStack Query.
- **Agents** (deterministic rules; the LLM is optional and only writes the summary): FNOL concierge (prompt-injection scan), document intelligence, coverage (TF-IDF clause retrieval, never auto-declines), damage assessment (rate card), estimate validation, fraud (advisory score, never rejects), triage, settlement (exact `Decimal`, depreciation, add-ons, constructive-total-loss), QA.
- **Governance**: 15+ state workflow; fast-track auto-approval (net ≤ ₹25,000, low risk, covered, no anomalies, identity documents machine-read) that approves but never pays: money moves only through a finance release, unless `fast_track_auto_release_payment` is switched on in the risk rules; delegation-of-authority tiers; maker cannot approve own work; fraud score can never be cited for rejection; finance-only payments with idempotency keys and a double-payment guard; SHA-256 hash-chained audit log; IRDAI-style SLA clocks with escalation tasks for at-risk and breached claims; role-based redaction; IDOR returns 404.

## Limits of this POC

Image and scanned-document OCR and vision are stubbed. Text and PDF are read for real; images are structurally validated and kept, but an RC, licence or FIR that cannot be machine-read sends the claim to a person (`DOCS_UNVERIFIED`) instead of the fast-track. Damage severity is declared by the claimant or surveyor: photos are not analysed yet. The LLM provider defaults to `none`. The login rate limiter is in-process. SQLite is the default store. Bank, SMS and WhatsApp integrations are simulated (messages are written to the database, not sent). SLA escalation runs when `POST /sla/escalations/run` is called; wire it to a scheduler to make it automatic.

## Deploy on Vercel

`vercel.json` builds the React app as static files and runs the FastAPI backend as a Python function (`api/index.py`). Set these environment variables: `ENVIRONMENT=demo`, `JWT_SECRET` (32+ random characters), `SEED_DEMO_DATA=true`, `DATABASE_URL=sqlite:////tmp/claims.db`, `UPLOAD_DIR=/tmp/uploads`. Without an external database, serverless storage is ephemeral: demo data is re-seeded on each cold start and changes are not kept.

### Persistent data on Postgres (Supabase)

Set `DATABASE_URL` to a Postgres URL (`postgresql://...`; use the **transaction pooler** string on Vercel) and `DB_SCHEMA=motorclaim`. Tables are created inside that schema, so a shared database is not touched. The first instance to start seeds the demo data once (guarded by an advisory lock); later starts and other instances reuse it. Evidence files and photos are stored in the database, so they open on any instance. To reset the demo, run `drop schema motorclaim cascade;` and restart. Seeded dates are relative to the first start, so SLA clocks age over time.
