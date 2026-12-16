# Handoff: Tail X-ray, everything a new session needs

Last updated 17 Dec 2026 (night before the final). Read this first, then `CLAUDE.md` for the deep technical history.
**The user writes in Hindi/Hinglish; always reply in English** (also in `~/.claude/CLAUDE.md`).

## 1. The competition in one screen

- **Delta Exchange × Techfest IIT Bombay, Algo Trading Innovation Challenge.** Problem statement: `C:\Users\Admin\Downloads\Delta_Exchange_PS___compressed_F3kRses.pdf`. Page: https://techfest.org/competitions/Algo
- Brief: pick 1–2 of AlgoHub's six features (Algo Marketplace, Algo Builder, API Copilot, Trading Bot, APIs, Trade Data), find a real F&O trader gap, build an original AI-assisted capability. **Avoid** centring on natural-language strategy creation, backtesting or "trading intelligence" (Delta is building those).
- PS stretch goals (we meet all three, say so): one unified solution across both features; guardrails when the AI is wrong (human in the loop); explainability.
- **Team TechMasters, TM-6106BB56F7E:** Ojas, Darshan, Devansh, Siddhant. Round 1 won (6 slides, selected into the top 50).
- **Round 2 guidelines** (Google Doc, public: https://docs.google.com/document/d/1tBszlq-1kTPt95PYyk2cUDGcriXxHclwswdzmeByUU4 — read it via `/mobilebasic`):
  - **17 Dec:** on-campus hackathon; judges review all 50 prototypes and shortlist 10. **18 Dec:** top 10 get **10 min each: 7-min live demo + 3-min Q&A**. Same criteria at both stages.
  - Submit 3 things: **live web-app link**, **code repo link**, **2-page README**.
  - Six must-haves (all needed to be judged): (1) runs on Delta's real APIs with our own key on live data; (2) one complete user journey end to end (the Round 1 scenario); (3) the AI really works, nothing scripted; (4) interactive, judge changes inputs and output changes; (5) clear case for Delta with numbers the prototype produces; (6) repo with a short README.
  - Backend must connect with our key, run the model on live data, and **show it can place, resize, hedge or block orders** (real funds not required). Frontend shows what the trader did, what was detected, the decision, why, and the action.
  - Not accepted: static pages, Figma/slides, hard-coded output, mobile app or CLI alone, heavy Delta infra.
  - **Scoring /100:** Working demo 25 · Value for Delta 25 · Quality of AI 15 · Trader experience 15 · Could Delta ship it 10 · Presentation & Q&A 10.
  - Judges may take the keyboard. Delta gives a point of contact for API questions during the hackathon.

## 2. Our product: Tail X-ray (Algo Marketplace × Trade Data)

Gap: a Marketplace card's return/drawdown/Sharpe come from the strategy's short live history, so the copier first meets the tail on the crash day. Product: **learn it, crash it, show it, guard it** — learn exits from public trade logs (per-strategy gradient-boosted exit model), replay today's position through 120 real crash days on Delta's 1-minute option marks, show the worst replayed day on the card (likely vs bad case), and a guard that pauses a copy that could break the trader's daily limit and offers a size that fits, then sends the resized order to Delta's testnet order API. Never closes positions; the trader decides.

## 3. Where things stand

| Item | State |
|---|---|
| Live app | https://tail-xray.vercel.app (Vercel, FastAPI, root `index.py`, region `bom1`; redeploys on push to `main`). Checked working 17 Dec 00:36 IST. |
| Repo | github.com/darshanpatil150310/tail-xray, **public**. Commit as `369162342+darshanpatil150310@users.noreply.github.com` or Vercel blocks the deploy. |
| Final deck | `docs/TailXray-Round2-Final-Deck.pptx`, 7 slides, built by `scripts/make_deck.py` from live data |
| **Script & guide (v2, current)** | `docs/script-guide.html` → `docs/TailXray-Round2-Script-Guide.pdf`. 7-min version, same 4 speakers as the old guide, changed lines highlighted. |
| Old team script (superseded) | `Downloads/TailXray-TechMasters-Round2-Team-Guide-Script.pdf` and the 12-slide `Downloads/TailXray-TechMasters-Round2-Deck.pdf`: 10-min, offline demo, **old numbers**. Don't use. |
| 2-page README | `docs/TailXray-Round2-Submission.pdf` (source `docs/SUBMISSION.md`) |
| Results | `docs/RESULTS.md` (build of 14 Dec 21:31 UTC); 66 tests passing at last run |

### Numbers (from the app; the old ones are retired)
468 trades; 120 crash days (30 BTC, 90 ETH; overnight strategies replay crash day + next morning, so ETH plates say "of 155"). Scalper: card +34.34%, worst real trade −44.42% (5 Feb 2026), worst replayed −50.34% bad / −1.27% likely (5 Dec 2026), breaks 15% on 3 of 30 days, guard at 15%/$500 offers **$125**. Hidden 5 Feb: bad −41.95% vs real −44.42% = **2.5 pts** (promised ≤5). ETH Strangles out-of-sample (trained pre-28 Nov): bad −43.45% vs real −34.70%. BTC Strangles card DD 5.64% vs worst replayed −86.38%. Corr 0.38 (Profit Engine, weak) to 0.99. $378,920 copied by 979 traders; $2.76/day fees per resized $500 copier.
**Retired, never say:** 456, 105, 22/83, −41.3%, 3.1 pts, 0.92, $523k, +37%, −16.9%, −63.7%, 62% early exits.

### Speaker split (final, 18 Dec)
Ojas 0:00–0:30 open, 6:40–7:00 close, Q&A router · Darshan 0:30–1:40 slides 2–3 · Devansh 1:40–4:40 live demo + 4:40–5:20 slide 5 (accuracy) · Siddhant 5:20–6:40 slides 6–7 (value, ship, limits).

## 4. Still to do, in order

1. **⚠️ Get one real testnet order through (open must-have, never succeeded yet).** Delta accepts our key but refuses orders unless from a whitelisted IP; Vercel's IP rotates, so only a local run can place one.
   - On the presenting laptop + network: open https://api.ipify.org.
   - **The user** adds that IP to the API key's whitelist on demo.delta.exchange; wait ~5 min.
   - **The user** types key and secret into `.env` (copy `.env.example`). **Claude never types keys, secrets or passwords**, even from a screenshot.
   - `python -m venv .venv` → `.venv\Scripts\activate` → `pip install -r requirements-dev.txt` → `uvicorn app.main:app` → http://127.0.0.1:8000.
   - Limit 15%, $500 → BTC Intraday Option Scalper → Copy → "Copy $125 instead". Guard log must say **"2 testnet orders placed"** (auto-cancelled after 60 s). Repeat whitelist with the venue/hotspot IP.
2. Rehearse the v2 script twice with a timer (7:00 hard stop). Rebuild the deck first if card stats changed (`scripts/make_deck.py`).
3. Submit live link, repo link and 2-page PDF on the Techfest portal (if not already done for 17 Dec judging).
4. Decide whether `CLAUDE.md` and `CLEANUP.md` stay in the public repo (internal notes; undecided).
5. Round 3 / after the final: not planned yet. The user will give context.

## 5. This computer (17 Dec)

- Project folder: `C:\Users\Admin\Documents\IIT_BOM DeltaExch\tail-xray`. It came from a GitHub **zip download, so it has no `.git`**: to commit, either install Git (`winget install --id Git.Git -e`, ask first) and re-clone, or copy changed files into a fresh clone.
- **Not installed here:** git. Python not yet checked.
- Claude's in-app browser has tabs open for GitHub and Vercel sign-in (the user signs in themselves), the guidelines doc and the live app.

## 6. Decisions already made (don't reopen)

- Stack: FastAPI, plain JS/SVG frontend, numpy gradient-boosted trees (`xray/gbt.py`).
- Hosting: Vercel, region `bom1`.
- Every number shown comes from code running on real data. Never hard-code to match slides.
- Guard never closes positions; it pauses new copies and offers a size. Testnet only, no real funds.
- Privacy: no user email or personal details into external services.
- The old Delta key was exposed in a screenshot and rotated. Never reuse it.
- Borrowed laptop (asus) cleanup steps are in `CLEANUP.md`.
