# BriefReady
## Run (Windows, Python 3.10+)
Double-click `run.bat`, then open http://127.0.0.1:5000.
For Gemini, put GEMINI_API_KEY and GEMINI_MODEL in `.env` and restart.
## Tests
`python -m unittest discover tests`
## Works
Original rule-based modules; SQLite saving with version history and reload; Python evidence check on Gemini results; Gemini review and question buttons (fallback message if unavailable).
## Limits
- Real Gemini calls have not been tested.
- Gemini review is read-only. Gemini interview answers need approval in Reply Merge, and only what the rules recognise becomes a requirement.
- The built-in modules' evidence check still runs in the browser.
- The server saves the whole project state, not separate requirement tables; no per-requirement API.
- Only the latest project reopens. Single local user, no login.
