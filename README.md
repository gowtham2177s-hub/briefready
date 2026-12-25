# BriefReady
Turns vague client requests into evidence-backed project briefs. AI proposes, Python checks, you approve.

## Try it
1. Sign in with **Open the demo** (shown when `DEMO_PASSWORD` is set), or create an account.
2. In **Approvals**, accept, edit or reject what was found.
3. See **Project Brief** (with the deliverables checklist), then **Build Prompt**.
4. **Client Link** sends chosen questions to a client; their answers return to Approvals.

## Setup on Windows (PowerShell, Python 3.10+)
```powershell
cd BriefReady
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env            # set GEMINI_API_KEY, GEMINI_MODEL, DEMO_PASSWORD
.\.venv\Scripts\python app.py
```
Open http://127.0.0.1:5000 (or double-click `run.bat`).

## Deploy on Railway
1. Attach a **volume** to the service (any mount path, such as `/data`). Without it, data is lost on each deploy.
2. Set variables: `SECRET_KEY` (long random text), `DEMO_PASSWORD`, `GEMINI_API_KEY`, `GEMINI_MODEL`.
3. Start command (also in `Procfile`): `gunicorn serve:app --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:$PORT`
4. Keep one worker: rate limits are held in memory.

The demo password is shown on the sign-in page on purpose. Never reuse a real password for it.

## Setup on macOS / Linux (Python 3.10+)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # set GEMINI_API_KEY, GEMINI_MODEL, DEMO_PASSWORD
python app.py
```
Open http://127.0.0.1:5000.

## Tests
```powershell
.\.venv\Scripts\python -m unittest discover -s tests -v
```
38 tests cover accounts, CSRF, project isolation, quote checks, rejected and pending exclusion, contradictions,
link expiry and revocation, sign-off receipts, estimator state persistence, file text extraction, empty/very long input,
and Gemini failure fallback. Gemini is replaced by a stand-in in automated tests.

**Not tested:** real Gemini calls in CI, Gunicorn, Railway, Windows, real phones, and browsers other than headless Chromium.

## Recent UI & Feature Upgrades
- **ChatGPT/Claude-inspired 3-pane dashboard** (`static/styles.css`, `static/index.html`, `static/backend.js`) with Dark/Light mode, collapsible left sidebar (with `⋮` project Rename/Delete menus), bottom-left account popover, and a collapsible PDF-style right split pane (`Brief`, `Summary`, `Messages`, `Readiness`, `History`).
- **Effort, Pricing & Milestones Estimator** (`Estimate & Quote` view) with currency selector (`$`, `₹`, `€`, `£`), hourly rate, buffer %, editable scope items, milestones, and optional branding in the printable Project Brief PDF.
- **Brief edit reset:** Manually edited Brief sections show **Edited · Reset** and a **Reset all** banner so you can pull newly approved items back in one click.
- **AI Status pill & File upload:** Topbar badge shows `Gemini AI: Active` vs `Rule Mode`, and the composer supports attaching `.txt`, `.md`, `.csv`, `.json`, `.docx`, and text-based `.pdf` files (up to 200 KB).
- **Improved rule extraction:** Fixed `so that` / `in order to` objective capture, clause-level intent (`maybe` no longer poisons numbers in other clauses), trailing comma trimming on budgets, Slots 6–10 inside Project Brief, stricter `Ready to Build` gate checks, and expanded Guided Interview categories (`SaaS / Web application`, `Gaming / Community platform`).
- **Styled Client Link & Sign-off pages** (`static/client.html`, `static/client.js`) with Dark/Light mode, interactive `Minimal`/`Bold`/`Corporate` previews, Date/Duration pickers, optional signer name/email, printable **Sign-off Receipt**, and 1-click invite message copy.

## Changes in this round
- Accounts, secure sessions, CSRF protection, login rate limit, per-user projects, demo account.
- Server-side Gemini engine with one retry, timeout, cache, per-user rate limit and labelled rule-based fallback.
- Approval queue with source labels, edit with original kept, and contradiction blocking.
- Build prompt, expiring and revocable client links, saved deliverables checklist.
- Fixes: data shared between visitors, stored script injection, false privacy note, negation spreading across
  clauses, missed "2-4 weeks" ranges, missed conflicting dates, interview answers shown as client quotes.

## Limitations
- Existing single-user projects stay in the database but are not shown to any account.
- A project has one client message. Analysing different text creates a new project; later replies go to Approvals.
- Quote checks prove the words were said, not that the AI read them correctly. Review every item.
- Contradictions are detected for single-value topics (deadline, budget, colour, type, objective, page count),
  include-versus-exclude, and what Gemini reports. Other conflicts can be missed.
- AI wording must cite approved items and may not add numbers, but it could still add detail. Review it.
- Client link answers are queued as typed; they are not sent to Gemini.
- No password reset or account deletion. Signing out clears this browser only.
- The demo account is shared: judges see each other's changes. Use **Reset demo data**.
- Rate limits reset when the server restarts.

## AI tools used
- Google Gemini: analysis inside the app.
- Claude (Anthropic): wrote this round's changes and tests.
- Earlier rounds: _add the tools you used_.

## Code that existed before this round
The rule-based extractor, guided interview, decision/readiness/risk views, editable brief, reply comparison,
the original page design, a basic Flask and SQLite save API with a Gemini side panel, three tests and the Round 1 deck.

## Two Readings, Proof Trail and Sign-off
- **Client Link:** a vague design word shows three previews; a vague timing word asks for a date or duration. Answers wait in Approvals.
- **Build Prompt:** generate, then click an instruction under Proof trail.
- **Client Link > Client sign-off:** creates a one-time, expiring, revocable link. This is a confirmation record, not a legal signature.
- Limits: deleting a project or resetting the demo deletes its records. Usernames that look like emails are not verified.
