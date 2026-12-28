# BriefReady

Turns vague client messages into verified, evidence-backed project requirements, structured questions, human-in-the-loop approvals, 10-section developer build prompts, and locked client sign-off records.

**Core rule:** *AI proposes, Python checks, only human approval changes the brief.* Client quotes are verified against saved sources, vague statements are flagged instead of guessed, and no prices, hours, pages, or deadlines are ever invented.

---

## Project Overview & Architecture

```
briefready/
├── app.py                  # Flask server, session/CSRF/rate-limit middleware, REST routes, SQLite CRUD
├── ai.py                   # Unified Gemini REST service (timeouts, retries, caching, key redaction, status tracking)
├── checks.py               # Python validation layer (quote checks, conflict detection, deduplication, 10-section prompt & Evidence-Lock)
├── store.py                # Parameterized SQLite layer + safe additive schema migrations & backfills
├── check_gemini.py         # Standalone CLI diagnostic script (--health, --extract, --prompt-check)
├── serve.py                # Production Gunicorn WSGI entry point
├── Procfile                # Railway process definition (--workers 1 --threads 8 --timeout 120)
├── requirements.txt        # Python runtime dependencies (Flask>=3.0,<4; gunicorn>=22 on non-Windows)
├── run.bat                 # Windows helper script to create .venv, install dependencies, and run app.py
├── static/
│   ├── index.html          # Main 3-pane workspace shell (Auth, Topbar, Left nav, Right split panel, Estimate & Interview views)
│   ├── backend.js          # Client state controller (Requirements, Questions, Approvals, Build Prompt, Client Sign-off, Gemini UI)
│   ├── client.html         # Accountless client confirmation page (/c/<token>, /s/<token>, /cr/<token>)
│   ├── client.js           # Safe DOM builder for client questions, sign-off confirmation & receipt, and change requests
│   └── styles.css          # Theme variables (Dark/Light), 3-pane split layout, status badges, underlines, and 390px mobile rules
└── tests/
    ├── base.py             # Isolated temporary SQLite fixture per test with mocked ai.call
    ├── test_app.py         # Auth, CSRF, isolation, quote checks, approvals, links
    ├── test_signoff.py     # Sign-off expiry, revocation, single submission, No->Approvals
    ├── test_advanced.py    # Multimodal extraction, Scope Guard, Change Requests, Smart Questions, profile registration
    ├── test_gemini.py      # Phase 1 error taxonomy, retries, list-JSON tolerance, live status verification, Basic Mode
    ├── test_phase2.py      # Phase 2 read-only Requirements, status colors, deduplication, Not needed, reapproval
    ├── test_phase3.py      # Phase 3 10-section prompt, DRAFT detection, signed-off baseline, Evidence-Lock
    ├── test_phase4.py      # Phase 4 Client Sign-off UI streamlining and Changed after sign-off tracking
    ├── test_phase5.py      # Phase 5 navigation chrome, Message tab highlights/XSS safety, INR zero defaults, 390px CSS
    └── test_phase6_security.py # Phase 6 legacy DB migrations, cross-user route isolation, anti-spoofing, key redaction, Railway config
```

---

## Technologies & Setup

- **Backend:** Python 3.10+, Flask 3.x, Werkzeug security & ProxyFix
- **Frontend:** Vanilla HTML5, CSS3, ES2020 JavaScript (zero third-party JS frameworks)
- **Database:** SQLite with parameterized queries (`store.py`)
- **AI Engine:** Google Gemini REST API (`gemini-2.5-flash` configured via `.env`)
- **Production WSGI:** Gunicorn (single-worker threaded model on Railway)

### Setup on Windows (PowerShell, Python 3.10+)

```powershell
cd path\to\briefready
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env   # Set GEMINI_API_KEY, GEMINI_MODEL, DEMO_PASSWORD, SECRET_KEY
.\.venv\Scripts\python app.py
```

Open `http://127.0.0.1:5000` (or double-click `run.bat`).

### Setup on macOS / Linux (Python 3.10+)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env with GEMINI_API_KEY, GEMINI_MODEL, DEMO_PASSWORD, SECRET_KEY
python app.py
```

---

## Environment Variables & Gemini Configuration

Configure in `.env` (never committed) or Railway Environment Variables:

| Variable | Purpose | Default / Example |
|---|---|---|
| `GEMINI_API_KEY` | Google Gemini API key | Required for AI mode; omitted/empty activates Basic Mode |
| `GEMINI_MODEL` | Gemini model ID | `gemini-2.5-flash` |
| `SECRET_KEY` | Flask session signing secret | Auto-generated `.secret_key` locally if unset |
| `DEMO_PASSWORD` | Demo account login password (`demo`) | `demo1234` (fallback when unset locally; set empty string `""` in production if disabling demo) |
| `DB_PATH` | Explicit SQLite database file path | Overrides default `briefready.db` / volume path |
| `RAILWAY_VOLUME_MOUNT_PATH` | Persistent Railway volume mount folder | e.g. `/data` -> `/data/briefready.db` |
| `PORT` | HTTP bind port | `5000` |
| `COOKIE_SECURE` | Force `Secure` session cookies | Automatically `True` when `RAILWAY_ENVIRONMENT_ID` is present |

### Gemini Diagnostic CLI (`check_gemini.py`)

```powershell
.\.venv\Scripts\python check_gemini.py --health
.\.venv\Scripts\python check_gemini.py --extract "Build a bakery website with online ordering."
```

Gemini status is marked **Connected** only after a real API call succeeds (`POST /api/gemini/test` or live feature call). Temporary `429`/`500`/`502`/`503`/`504`/timeout errors retry once; invalid keys, bad models, quotas, timeouts, and malformed JSON fail safely into **Basic Mode** without losing projects, messages, answers, or approvals, and expose **Retry Gemini**. API keys are masked in logs and errors via `ai.sanitize_text()`.

---

## Database Migrations & Railway Deployment

### Safe Schema Migrations (`store.py`)

Existing databases (including single-user or pre-Round-3 `briefready.db` files) are upgraded in place using idempotent `PRAGMA table_info` + `ALTER TABLE ADD COLUMN` statements followed by safe `WHERE ... IS NULL` backfills:

- `users`: `first_name`, `last_name`, `age`, `dob`, `address`, `email`
- `projects`: `owner_id`, `name`, `ai_cache`, `not_needed_slots` (defaults `[]`)
- `answers`: `contributor`, `entry_role`
- `queue_items`: `decided_by`, `ref`, `note`, `origin_type`, `contributor`, `linked_sources` (`[]`), `revision` (`1`), `supersedes_id`

Pre-existing unowned rows (`owner_id IS NULL`) are preserved in SQLite without deletion and hidden from all user accounts.

### Railway Configuration

- `Procfile`: `web: gunicorn serve:app --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:$PORT`
- Keep **`--workers 1`** so in-memory rate limiters and runtime Gemini connection status remain consistent, and attach a persistent **Railway Volume** (e.g. `/data`) so `RAILWAY_VOLUME_MOUNT_PATH/briefready.db` survives redeploys.
- **Deployment verification note:** Railway environment configuration (`Procfile`, `serve.py`, `default_db()`, and `COOKIE_SECURE`) was inspected and unit-tested (`test_phase6_security.py`), while live deployment on Railway infrastructure was **not tested** from this local machine.

---

## Features & Round 3 Workflow

1. **Requirements (Read-only Ledger):** Live counters (`Confirmed`, `Waiting for approval`, `Need answer`), grouped into `P1 — Must Have`, `P2 — Important`, and collapsed `P3 — Optional`. Color-coded statuses (`Green` = client message, `Blue` = client answer, `Purple` = developer entry, `Orange` = waiting, `Red` = unclear/conflict/missing). Unique requirements link multiple sources (`linked_sources`) instead of cloning duplicates. Expandable rows show evidence, contributor, dates, approver, and revision history.
2. **Questions (Single Answering Hub):** Context-aware generation (up to 8 prioritized `P1`–`P3` questions with selectable suggestions), deduplicating already approved/answered topics, moving irrelevant open questions to a restorable **Not needed** list, and providing one **Create client link** flow with status/revocation. All answers enter **Approvals**.
3. **Approvals:** Accept, Edit, or Reject with provenance (`source`, `contributor`, `original`, `edited`, `approver`, `revision`, history). Material edits on already approved items preserve the previous version and queue a new revision for reapproval.
4. **Build Prompt:** Generates a complete **10-section** developer-ready specification strictly from approved requirements, using the latest signed-off copy as the strongest baseline (`[Signed-Off Baseline]`), blocking when nothing is approved (redirecting to Approvals), marking `[DRAFT]` when Goal/Pages/Features are missing, enforcing Python **Evidence-Lock** (template fallback if truncated or missing approved items), and separating optional AI suggestions.
5. **Client Sign-off:** Dedicated single-card Client Sign-off workflow (`Create link (7-day expiry)`, `Copy link`, `Revoke`, status history, `localhost`/`127.0.0.1` reachability warning, confirmation-record disclaimer). Client responses lock a dated receipt, return `No` items to Approvals, prevent duplicate submissions, preserve historical sign-offs, and flag subsequent edits as **Changed after sign-off**.
6. **UI, Navigation & Right Split Panel:** Removed left-panel `Summary & Checks`, top/bottom `History` & `Login/Switch` nav buttons, and `"New chat"` label. Added far-right mirrored panel toggle (`#rpToggleBtn`) opening `Message`, `Brief`, `Summary`, `Readiness` (with **Deep Sanity Check** and **History** inside Readiness). Right panel stays closed by default and opens after successful client message analysis. **Message** tab safely escapes supplied client HTML/JS, displays clickable color-coded underlines (`u-green`, `u-orange`, `u-red`), separates Client Answers (`Blue`) and Developer Entries (`Purple`) with dates, and lists missing topics under **Not mentioned**. **Estimate & Quote** defaults to `₹` with `0` hours/rates until entered by the developer.

---

## Pre-Round-3 Baseline vs Round 3 Additions

### Existed Before Round 3 (Commit `2c4c15b`)
- Flask + SQLite auth/sessions, registration profile fields, demo user, basic rate limiting, CSRF headers.
- Initial single-call Gemini extraction/wording helpers, rule-based extractor (`extract`), quote checks, conflict detection, Scope Guard, Change Requests, Possible Readings, Sanity Check, Guided Interview, Decisions, Estimate & Quote (`$` default, seeded rows), Build Prompt, Sign-off, Client Links, task export, and 3-pane ChatGPT/Claude-inspired CSS layout.

### Added / Modified in Round 3 (`dev/round3`)
- **Phase 1 (`e47e61f`):** Unified `ai.py` Gemini client, error classification, limited transient retries, JSON list tolerance, `check_gemini.py`, `/api/gemini/status` & `/api/gemini/test`, live connection verification & auto-recovery, Retry/Basic Mode recovery UI.
- **Phase 2 (`e4d50d1`):** Schema additions (`not_needed_slots`, `origin_type`, `contributor`, `linked_sources`, `revision`, `supersedes_id`), read-only Requirements with 3 counters & P1/P2/P3 groups, source deduplication, Questions hub (`questions-batch` max 8, `Not needed`, client link), material-edit reapproval preserving versions.
- **Phase 3 (`38b302b`, `7ccac4e`):** 10-section Build Prompt generator, empty-approval block redirecting to Approvals, signed-off baseline preference, `[DRAFT]` labeling, Python Evidence-Lock + template fallback, separated optional AI suggestions.
- **Phase 4 (`fb6f6b1`):** Streamlined single Client Sign-off card (removed question links/reminders/answer-check controls), explicit `expires_at`, `Changed after sign-off` tracking across views, `localhost`/`127.0.0.1` warning.
- **Phase 5 (`465f55c`):** Removed `Summary & Checks`, topbar `History`/`Login-Switch`/`New chat`; added mirrored right-panel toggle; reordered tabs (`Message`, `Brief`, `Summary`, `Readiness`) with `Deep Sanity Check` & `History` inside Readiness; upgraded escaped/clickable Message tab (Green/Orange/Red underlines + Blue Client Answers + Purple Developer Entries + Not mentioned); changed Estimate defaults to `₹` and `0` hours/rate; hardened `390px` mobile overlay & stacked requirement rows.
- **Phase 6 (`c2a17f5`):** Fixed residual `$`/`40` fallbacks in `scope_check_route` / `make_change_request` to `₹`/`0`, verified legacy migration preservation, full multi-user isolation, anti-spoofing, API key non-exposure, and Railway config.

---

## Tests & Verification Status

Run full automated tests on Windows (PowerShell):

```powershell
$env:GEMINI_RETRY_DELAY = "0"
.\.venv\Scripts\python -m unittest discover -s tests -v
```

| Suite / Check | Result | Notes |
|---|---|---|
| Automated unit & regression suite (`tests/*.py`, 66 tests, mocked AI) | **Passed (66/66)** | Covers Phases 1–6, accounts, CSRF, isolation, quote verification, reapproval, Evidence-Lock, sign-off locks, migrations, and HTML/CSS assertions |
| JavaScript syntax (`node --check` on `backend.js`, `client.js`, inline `index.html` script) | **Passed** | Zero syntax errors |
| Live Gemini demonstrations (Phase 8: Bakery Website & School Management App, `gemini-2.5-flash`) | **Passed** | Connected (862 ms), extracted verified quotes, identified 14–15 missing topics, generated 8 hybrid `P1`–`P3` questions, accepted requirements, produced Evidence-Locked 10-section `[DRAFT]` prompts with zero invented facts |
| Live browser Chrome rendering (Desktop + `390px` mobile viewport) | **Not tested** | Headless Chrome DevTools (`DevToolsActivePort`) unavailable on test host; responsive CSS/layout verified via static & DOM assertions in `tests/test_phase5.py` |
| Live Railway cloud deploy & Gunicorn process test | **Not tested** | Verified `Procfile`, `serve.py`, `default_db()`, and `COOKIE_SECURE` via configuration & unit tests only |

---

## AI Tools Used
- **Google Gemini API (`gemini-2.5-flash`):** Powers live requirement extraction, smart context-aware questions, feasibility sanity checks, possible readings, and Evidence-Locked 10-section Build Prompts.
- **AI Coding Assistants (Claude / Gemini in Antigravity):** Assisted with Round 1–3 implementation, refactoring, security auditing, and test authoring.

---

## Known Limitations
- Pre-Round-1 single-user legacy rows (`owner_id NULL`) remain preserved in SQLite and invisible to individual user accounts.
- One initial client message per project; subsequent client updates should be added through Reply Merge or Questions.
- Quote verification proves substring presence in the recorded source, not semantic perfection — always review items in Approvals.
- Shared `demo` account is intentionally visible to anyone using the demo credentials; use **Reset demo data** to reset sample state.
- Rate limits and runtime Gemini health state are held in memory per worker process (keep `Procfile` at `--workers 1`).
- Interactive Google/email verification and password-reset flows are not implemented.

---

## Round 3 Changed Files (`git diff --stat main..dev/round3`)
- `ai.py`, `app.py`, `check_gemini.py`, `checks.py`, `store.py`
- `static/index.html`, `static/backend.js`, `static/styles.css`
- `tests/test_advanced.py`, `tests/test_gemini.py`, `tests/test_phase2.py`, `tests/test_phase3.py`, `tests/test_phase4.py`, `tests/test_phase5.py`, `tests/test_phase6_security.py`
- `README.md`
