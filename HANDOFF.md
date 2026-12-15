# Handoff: pick up Tail X-ray on a new computer

Written 15 Dec 2026, end of the build session on the borrowed laptop. Read this, then `CLAUDE.md`.

## Start here (for the human)

1. Unzip this folder somewhere **not** synced to OneDrive (for example `C:\Users\<you>\tail-xray`).
2. Install Python 3.12 and Git if the computer doesn't have them.
3. Open the folder in Claude Code (desktop app → Code → open folder), signed in with the same account.
4. Paste this as the first message:

> Read HANDOFF.md and CLAUDE.md in this folder. We're continuing the Tail X-ray Round 2 build for the Delta × Techfest IIT Bombay final (17–18 Dec 2026). Set up the Python environment, run the tests, then help me get one real Delta testnet order placed from this computer, which is the last open must-have.

## Set up (Claude can run these)

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest -m "not network"            # expect 66 passed
copy .env.example .env             # the HUMAN types the testnet key and secret into .env
uvicorn app.main:app               # http://127.0.0.1:8000
```

`data/cache/` (raw Delta downloads) is not in the zip; the app doesn't need it. `scripts/fetch_training.py` and `scripts/build_library.py` rebuild everything from Delta's live data in about 15 minutes if needed.

The folder includes git history, and `origin` points at github.com/darshanpatil150310/tail-xray. Commit as `369162342+darshanpatil150310@users.noreply.github.com` (`git config user.email` in this repo), or Vercel blocks the deploy. The first `git push` on a new computer asks the user to sign in to GitHub.

## Where things stand

| Item | State |
|---|---|
| Live app | https://tail-xray.vercel.app (redeploys on every push to `main`) |
| Repo | github.com/darshanpatil150310/tail-xray, **public** |
| Pitch deck | `docs/TailXray-Round2-Final-Deck.pptx`, 7 slides, built by `scripts/make_deck.py` from live data |
| Script guide | `docs/TailXray-Round2-Script-Guide.pdf` (source `docs/script-guide.html`): run of show, word-for-word script, demo clicks, checklist, Q&A |
| 2-page README | `docs/TailXray-Round2-Submission.pdf` (source `docs/SUBMISSION.md`, rendered by `scripts/render_submission.py` + headless Chrome) |
| Tests | 66 passing |
| Real results | `docs/RESULTS.md` and CLAUDE.md "Build status" |

## Still to do, in order

1. **Get a real testnet order through. This is a must-have that hasn't been met yet.** Delta accepts our key but refuses orders unless they come from a whitelisted IP. Vercel's IP rotates, so the hosted app can't place them.
   - Find this computer's IP: open https://api.ipify.org.
   - **The user** adds it to the API key's IP whitelist on demo.delta.exchange and waits about 5 minutes.
   - **The user** types the key and secret into `.env`. Claude never types keys, secrets or passwords, even from a screenshot.
   - Run the app locally: limit 15%, amount $500 → BTC Intraday Option Scalper → Copy → "Copy $125 instead". The guard log must say **"2 testnet orders placed"**. They're cancelled automatically after 60 s.
   - On 17–18 Dec, repeat the whitelist step with the campus or hotspot IP.
2. Decide whether `CLAUDE.md` and `CLEANUP.md` should stay in the public repo. They're internal notes; the user hasn't decided.
3. Fill in team names in the script guide's role table, then rehearse (7 min demo + 3 min Q&A).
4. Submit the live link, the repo link and the 2-page PDF through the Techfest portal.

## Decisions already made (don't reopen)

- **Stack:** FastAPI, plain JS/SVG frontend, numpy gradient-boosted trees (`xray/gbt.py`; scikit-learn was blocked on the old laptop).
- **Hosting:** Vercel, FastAPI preset, root `index.py`, region `bom1`.
- **Numbers:** every number shown comes from code running on real data. The old deck figures (−41.3%, 3.1 pts, 0.92, 22/83 days, $523k) are retired.
- **Guard:** it never closes positions; it pauses new copies and offers a size. Testnet only, no real funds.
- **Privacy:** don't put the user's email or personal details into external services.
- The old Delta key was exposed in a chat screenshot and has been rotated. Never reuse it.

## The borrowed laptop

Follow `CLEANUP.md` on the asus laptop before returning it: remove the project folder and Python, uninstall Git, set the default browser back to Edge, delete the `git:https://github.com` saved credential, and sign out of GitHub, Vercel and Delta in the browsers.
