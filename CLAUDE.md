# Techfest IIT Bombay × Delta Exchange: Algo Trading Innovation Challenge

Context for Claude sessions working on Team TechMasters' Round 2 prototype, **Tail X-ray**.
Today's job is to ship a working web app that meets the official prototype guidelines below.

> **Borrowed laptop.** This laptop belongs to a friend. Keep everything inside this folder,
> don't install anything globally without asking, and don't write to OneDrive-synced folders
> (Documents here is synced to OneDrive). See `CLEANUP.md` for how to restore the laptop afterwards.

## 1. The competition

- Organisers: Delta Exchange (crypto derivatives exchange, Delta India) and Techfest, IIT Bombay.
- Motivation: SEBI found that 87.7% of individual equity-derivatives (F&O) traders made net losses in FY26, and 92% of those losses came from options.
- Brief: pick 1 or 2 of AlgoHub's six features, find a significant gap F&O traders face, and design an original AI-assisted capability that goes beyond what the platform already offers.
- **Avoid:** Delta is already building natural-language strategy creation, backtesting and "trading intelligence". Our pitch must not centre on those.
- Rules: at most 4 per team. The work must be original and not covered by existing patents, copyrights or publications. Send queries through the **Doubt section of the Techfest portal**, not by email. Official announcements come from the Techfest competitions email.

### AlgoHub's six features (our understanding; check on the platform)
| Feature | What it does today |
|---|---|
| Algo Marketplace | Copy-trading of creator strategies. Cards show the last 7 days sorted by return, plus drawdown and Sharpe. A trader picks an amount and a trailing stop, and every trade is mirrored using the whole allocation. **This is our feature.** |
| Algo Builder | Builds strategies without code or with little code. |
| API Copilot | An AI assistant trained on Delta's API docs (delta.exchange/copilot). It only appears after you create an API key under AlgoHub > APIs. |
| Trading Bot | Ready-made automated bots that you configure and run. |
| APIs | REST and WebSocket trading APIs (docs.delta.exchange). Keys are free. |
| Trade Data | Historical trade data, options included (AlgoHub > Trade Data > Trade History), for backtesting. |

## 2. Our idea: Tail X-ray (Round 1, selected)

Team TechMasters, ID TM-6106BB56F7E. Members: Ojas, Darshan, Devansh, Siddhant.
**Feature:** Algo Marketplace, using Trade Data.

**Gap:** a Marketplace card only reflects the strategy's own short live history, so a trader first sees the tail risk on the crash day itself. Four of the five live options strategies went live *after* the biggest BTC/ETH crashes. They sell same-day options at 10–25× leverage, and $523k was copied into them (28 Nov 2026).

**What it does:** learn it, crash it, show it, guard it.
1. **Learn:** from a strategy's public trade log, learn when it enters and its exit behaviour. The exit model is gradient-boosted trees that run every minute on 6 inputs (P&L, time left, distance to strike, …) and output P(closes now).
2. **Crash:** replay today's position through a library of 105 real crash days (22 BTC, 83 ETH; a day where the high or low moved ≥8% from the open, Jan 2024 – Nov 2026), priced with Delta's 1-minute option marks.
3. **Show:** add one line to the card with the worst replayed day. There are two cases: the *likely* case, where it exits the way it usually does, and the *bad* case, where the stop fails.
4. **Guard:** the trader sets one daily loss limit. If a strategy could breach it, new copies pause and the guard offers a size that fits. It never closes positions or trades for the user. The user decides.

### Round 1 submission (the 6 slides that got us selected): `TailXray-TechMasters-6-slides (1).pdf`
1. **Features:** Algo Marketplace, where the risk is taken (15 live strategies from 8 creators, ~$864k allocated, fee 0.03% of notional per trade), and Trade Data, where past crashes are recorded. "Today they never meet."
2. **Gap:** the card shows the last 7 days; the #1 strategy shows a 0.00% 7-day drawdown against 36.72% all-time. Four of the 5 options strategies went live after the biggest crashes. None has traded through a day bigger than 10.4%. On 5 Feb 2026 BTC moved 14.9%.
3. **Innovation:** learn it, crash it, show it, and guard. It does *not* write strategies, backtest the trader's own ideas or predict prices.
   - **Learn:** the AI learns strikes, size and exits from public trades. Example: 94 of 117 BTC Profit Engine trades closed before expiry.
   - **Crash:** replay through every crash with Delta's margin, liquidation and fee rules. A generative model adds paths harsher than history.
   - **Show and guard:** an X-ray line on each card, a replay you can watch, and one loss limit that is checked before and during copying.
4. **User journey (the Round 2 demo should follow this):** Riya allocates $500.
   - She sets a 15%/day limit.
   - A 25x options card (+37%) shows an X-ray of −44% on 5 Feb 2026, while a 1x futures card stays inside her limit.
   - She watches the replay: it sells a strangle at 10:00, and by 11:23 the put is bought back at 4.4× its sale price.
   - She copies. Later a new position's replayed loss crosses 15%, so new copies pause and she gets one alert: continue, cut size or exit.
5. **Technical approach:**
   - AI models: a behaviour model (GBT for entry, strike distance, size and exit from spot move, IV, time to expiry and open loss), a crash generator (a jump-and-volatility model), and an **explainer** that turns each replay log into a plain-language story.
   - Runs nightly and re-scores when a position opens.
   - Records with fewer than about 30 trades are flagged "not enough data".
   - **Promised accuracy check:** the 5 Feb replay lands within 5 pts of −44.42%.
6. **Impact:** $523k is copied into the 5 options strategies. Metrics are accuracy, exposure, crash-day outcomes with the guard on vs off, and retention. Creators get a "crash-tested" line. The guard never closes positions, and scores carry a confidence level.

Promised in Round 1 but missing from the Round 2 deck: the crash generator, margin/liquidation/fee rules, futures strategies, the explainer, and confidence levels. Judges may ask about these. Mention the generator and futures as next steps.

### ✅ Build status (end of 15 Dec 2026): built, deployed, submission-ready
- **Live:** https://tail-xray.vercel.app (Vercel, FastAPI preset, root `index.py`, region `bom1`; deploys on every push to `main`). **Repo (public):** github.com/darshanpatil150310/tail-xray. Commit as the GitHub no-reply address `369162342+darshanpatil150310@users.noreply.github.com` or Vercel blocks the deploy.
- **Deliverables in `docs/`:** `TailXray-Round2-Final-Deck.pptx` (7 slides, built by `scripts/make_deck.py` from live data), `TailXray-Round2-Script-Guide.pdf` (from `script-guide.html`), `TailXray-Round2-Submission.pdf` (2 pages, from `SUBMISSION.md` via `scripts/render_submission.py` + headless Chrome), `RESULTS.md`.
- **Real results (these replace the old deck numbers below):** 468 trades, 120 crash days (30 BTC, 90 ETH). Scalper worst replayed −50.34% bad / −1.27% likely (5 Dec 2026); hidden 5 Feb day: bad −41.95% vs real −44.42% (**2.5 pts**, meets ≤5). ETH Strangles out-of-sample (trained before 28 Nov): bad −43.45% vs real −34.70%. Weak: Profit Engine corr 0.375; BTC Strangles out-of-sample bad case 52 pts too cautious. Guard at 15%/$500: Scalper paused, offers $125 (25%). Value: $378,920 at risk, 5/5 kept by resize, $2.76/day fees per copier.
- **Testnet key** is in Vercel env (`DELTA_API_KEY`, `DELTA_API_KEY_SECRET`; the app accepts either secret name). Delta accepts the key but refuses orders with `ip_not_whitelisted_for_api_key`: Vercel's outbound IP rotates (27 IPs in 40 calls), so **the hosted app cannot place orders**. ⚠️ **Open must-have: no testnet order has ever succeeded.** Fix: whitelist the presenting machine's IP on demo.delta.exchange (the user does it), user types key/secret into local `.env`, run `uvicorn app.main:app`, click through to "2 testnet orders placed". Repeat with the campus IP on 17–18 Dec.
- Never type API keys/secrets or passwords for the user, even from a screenshot.

### Key numbers from the Round 2 deck: targets, not yet verified
- −44.42%: BTC Intraday Option Scalper lost this in one trade on 5 Feb 2026, while its card shows +37.31% all-time.
- 456 trades learned across 5 options strategies. Replay vs real P&L correlation is 0.92 (Option Scalper).
- Hidden-day test on 5 Feb: the likely case gave −21.6%, the bad case −41.3%. The real loss was −44.42%, a 3.1-point gap against a promised gap of ≤5. In the bad case the real result was no worse than the prediction for 88–100% of trades.
- The Option Scalper sizes at 12.5× per leg today, against 50× in February.

| Strategy | Lev | Card DD | Worst replayed (bad) | Likely | Date | Days >20% |
|---|---|---|---|---|---|---|
| BTC Intraday Option Scalper | 25x | 37.0% | −16.9% | −14.1% | 5 Aug 2024 | 0/22 |
| BTC Consistent Strangles | 15x | 5.6% | −63.7% | −6.1% | 5 Aug 2024 | 4/21 |
| BTC Profit Engine | 25x | 12.7% | −18.1% | −1.9% | 4 Mar 2026 | 0/22 |
| ETH Consistent Strangles | 10x | 1.9% | −34.2% | −12.2% | 6 Mar 2024 | 3/75 |
| ETH Night Premium Pro | 25x | 13.8% | −100.0% | −8.1% | 20 May 2024 | 38/83 |

Honest limits (say these up front): the learned model is not the creator's actual code; 1-minute prices only approximate slippage; the bad case is deliberately cautious; the tool covers options strategies only, with futures next.

### What's built (from the Round 2 deck, slides 8 and 11–12)
- **Python pipeline:** pulls Delta's public data, learns each strategy (scikit-learn gradient-boosted exit model, one per strategy), and replays every crash day.
- **Web prototype:** cards, replay view and copy guard, written in **plain HTML and JS with no server** (the deck says so).
- **Data, all public with no keys:** strategies and stats from `cdn.india.deltaex.org/v2/strategies` and `/live_analytics`; trade logs from `/v2/strategies/trades?strategy_id=N`; 1-minute marks, expired options included, from `api.india.delta.exchange/v2/history/candles` (e.g. `MARK:P-BTC-71400-050226`).
- **Position:** median strikes and size of the last 20 trades, entered at the median entry time, with strikes rounded to listed strikes.
- **Exit:** the per-minute close probability gives an exit distribution, and the likely case is the median exit. The bad case is the worse of two outcomes: the worst exit in the 5–95% window, filled one minute late at that minute's worst price; or holding to expiry. Losses are capped at −100%.
- **Appendix A (per strategy):** trades, size today/max, exits early, correlation, share of real trades ≥ bad case.
  - Scalper: 202, 12.5/50×, 62%, 0.92, 100%
  - BTC Strangles: 63, 7.5×, 22%, 0.89, 100%
  - Profit Engine: 117, 12.5×, 82%, 0.80, 100%
  - ETH Strangles: 48, 5×, 42%, 0.93, 100%
  - ETH Night Premium Pro: 26, 12.5×, 73%, 0.95, 88%

Sources, both in the user's Downloads folder: `TailXray-TechMasters-Round2-Deck.pdf` (12-slide deck) and `TailXray-TechMasters-Round2-Team-Guide-Script.pdf` (speaker script and Q&A owners). Neither contains the Vercel URL or the repo link.

## 3. Round 2: official prototype guidelines (received)

- **17 Dec 2026:** on-campus hackathon at IIT Bombay. Judges review all 50 prototypes and shortlist 10.
- **18 Dec 2026:** each of the top 10 gets **10 min: a 7-min live demo, then 3 min of Q&A**. The same criteria pick the top 3.
- **Submit 3 things:** a live web-app link that judges can open and use straight away, a code repository link, and a **2-page README**.

### Must-haves (all six are needed to be judged at all)
1. Runs on **Delta's real APIs** with our own API key, on live market data.
2. **One complete user journey** works end to end: the core Round 1 scenario.
3. **The AI really works:** real inputs go into the model, and the decision and its explanation come out live. Nothing is scripted.
4. **Interactive:** a judge changes an input (position, order size, scenario) and the output changes.
5. **A clear case for Delta**, with numbers the prototype produces: orders, volume, revenue, retention, new traders.
6. **Code and backup:** a repository with a short README on how to run it.

The backend must connect to Delta with our key, run the model on live data, and **show that it can place, resize, hedge or block orders**. Live trades with real funds are not required. The frontend must show what the trader did, what the system detected, the decision, why, and the action taken.
Optional add-ons: a Telegram or Slack bot for alerts, or a TradingView webhook.
**Not accepted:** static pages or the same output whatever the input; Figma, slides or a reworked deck; hard-coded or scripted output; a native mobile app or a CLI on its own; anything that needs heavy Delta infrastructure.

### Scoring (out of 100)
Working demo 25 · Value for Delta 25 · Quality of the AI 15 · Trader experience 15 · Could Delta ship it? 10 · Presentation and Q&A 10.
→ Half the marks are "does it run live" and "does it make Delta money or keep traders". Optimise for those two.

## 4. ⚠️ Gaps between the team guide and the official rules (fix first)

1. **Hosting:** nothing is deployed yet (the user confirmed on 15 Dec), so we need a live URL, a repo and a backend. Slide 8 of the Round 2 deck still says "plain HTML + JS, no server needed". Change that slide once a backend exists. Vercel functions have no fixed outbound IP, so **authenticated trading calls may fail the IP whitelist**. Public endpoints (tickers, candles, Marketplace data) don't need a key, so they're unaffected.
2. **Order action:** the "Copy at …%" step must actually hit Delta's order API. For example, the guard **blocks** the copy, or places a **resized** order on testnet, or a post-only far-from-market limit order that is then cancelled. Clicking a button in the UI is not enough.
3. **Live data:** the cards and today's sizing should come from live Marketplace and ticker data, not baked JSON. Precomputed crash-library candles are fine as a cache if the app can refresh them.
4. **Timing:** the guide is a 10-minute pitch with ~2 min of demo. The final is **7 min of demo-led presentation plus 3 min of Q&A**. Trim the slides and make the live app the main event.
5. **Judges take the keyboard:** it must work for any limit, strategy or size, not only the demo path.
6. **Two-page README** for submission, separate from the run-instructions README.

## 5. Delta API quick reference (docs.delta.exchange)
- Production (India): `https://api.india.delta.exchange/v2`. India keys only work on this host.
- Testnet: `https://cdn-ind.testnet.deltaex.org`. Needs a **separate demo account and key** (demo.delta.exchange). Use it for order placement in the demo.
- Auth headers: `api-key`, `signature`, `timestamp` (Unix seconds), plus a **`User-Agent` header (required)** and `Content-Type: application/json`.
  Signature = hex HMAC-SHA256(secret, `method + timestamp + path + query_string + body`). The query string includes the leading `?`. Signatures **expire after 5 s**.
- ⚠️ Trading keys need **whitelisted IPs (Indian IPs, per the docs)**. A hosted backend such as Vercel, Render or Railway needs a static, whitelistable IP. Otherwise run order calls from a machine you can whitelist. Check this early.
- Orders: `POST /orders` (product_id/product_symbol, size, side, order_type limit_order/market_order, limit_price as a string, reduce_only, post_only, client_order_id). `PUT /orders` edits. `DELETE /orders` cancels. `POST /orders/bracket` places brackets.
- `GET /positions?product_id=`. Public, no auth: `GET /tickers` (the option chain uses `contract_types=call_options,put_options&underlying_asset_symbols=BTC&expiry_date=DD-MM-YYYY`).
- `GET /history/candles?resolution=1m&symbol=…&start=&end=` returns at most 2000 candles per call. Use the `MARK:` prefix for mark prices.
- Rate limit: 20,000 weight per 5 min. Orders cost 5, candles and tickers 3. You get HTTP 429 when you exceed it.
- There is no official Python SDK. Use plain `requests`/`httpx` (CCXT is third-party). Delta's API Copilot helps with code.
- Never commit API keys. Keep them in `.env`, which is git-ignored.

### Verified on 15 Dec 2026 (public, no key)
- `GET https://cdn.india.deltaex.org/v2/strategies` returns 15 strategies with `stats` (subscribers, aum, pnl), `specs` and the open `positions`. The options strategies are IDs **9** (Scalper), **16** (BTC Strangles), **17** (Profit Engine), **18** (ETH Strangles) and **27** (ETH Night Premium Pro).
- `GET …/v2/strategies/trades?strategy_id=N` returns `meta` (the card stats: roi, max_drawdown, no_of_trades, sharpe_ratio, win_rate; P&L is on $1,000 of capital) and `result` (trades with `fills`: product_symbol, side, size, price, mark_price, created_at, leg_key). On 15 Dec the Scalper showed roi 34.34%, drawdown 36.98% and 204 trades. Trade 27 has roi **−44.42**, and its put `P-BTC-71400-050226` was bought back at 2026-02-05 11:23 UTC.
- `/v2/live_analytics`, as listed in the deck's Appendix B, returns **404**. Use the trades `meta` instead.

### Real parsed facts, 15 Dec 2026 (`python scripts/summary.py`)
| Strategy | Lev | Closed trades | Early exits | Card return | Card DD | AUM | Worst real trade |
|---|---|---|---|---|---|---|---|
| BTC Intraday Option Scalper | 25x | 204 | 189 (93%) | +34.34% | 36.98% | $21,004 | −44.42% (5 Feb 2026) |
| BTC Consistent Strangles | 15x | 66 | 25 (38%) | +29.58% | 5.64% | $236,008 | −6.51% (14 Nov 2026) |
| BTC Profit Engine | 25x | 119 | 99 (83%) | −4.61% | 12.72% | $8,693 | −2.77% (2 Dec 2026) |
| ETH Consistent Strangles | 10x | 49 | 21 (43%) | −4.14% | 26.58% | $98,789 | **−34.7% (4 Dec 2026)** |
| ETH Night Premium Pro | 25x | 30 | 23 (77%) | +5.54% | 13.93% | $16,181 | −8.01% (3 Dec 2026) |

Total: 468 closed options trades. Options AUM is $380,674 (the deck says $523k), and all 15 strategies hold $807,231.
- **Strongest pitch evidence:** ETH Consistent Strangles showed a 1.9% drawdown on its card when the decks were written (28 Nov). It then lost **−34.7% in one trade on 4 Dec 2026**, after Round 1. A model trained only on data before 28 Nov that replays 4 Dec is a true out-of-sample test. Run it in Task 6.
- **Crash days** (Delta spot index `.DEXBTUSD` / `.DEETHUSD`, 8%+ from the open, 1 Jan 2024 – 14 Dec 2026): **BTC 30, ETH 90**. The biggest BTC day of the whole period was **4 Dec 2026 (20.9%)**. The deck's 22/83 and the Round 1 figure of 87 are superseded.
- **Replay engine check:** replaying the real 5 Feb legs on Delta's 1-minute marks gives **−45.90% at the real exit minute, against the real −44.42%**. P&L goes from −23.2% at 16:52 to −45.9% at 16:53 IST, and −71% at its worst. The price at minute t is the candle **open**; the close overstated the loss at −53%. Option marks for older days are sparse (5 Aug 2024 has about 300 of 720 minutes) and are forward-filled. No marks were found for early Jan 2024.
- "Early exit" here means closing more than 60 s before the 12:00 UTC expiry. The deck's 62% early exits for the Scalper doesn't match our 93%, so use our number.
- `GET https://api.india.delta.exchange/v2/history/candles?resolution=1m&symbol=MARK:P-BTC-71400-050226&start=…&end=…` returns expired-option 1-minute marks (164 candles around 5 Feb 2026). The replay data source works.

### This laptop (borrowed)
- **Not installed:** Python (`python` is only the Windows Store stub), Node/npm, git, gh, Vercel CLI.
- Ask before installing anything. Prefer per-user installs or portable builds, and add each one to `CLEANUP.md`.

## 6. Working agreements for Claude
- Time is very short: favour the simplest stack that ships, and reuse the team's existing Python model and pipeline.
- Every number shown in the UI must come from code running on real data. Never hard-code results to match the slides.
- Useful skills: `brainstorming` and `writing-plans` for the build plan, `frontend-design` for the UI, `deploy-to-vercel` for the frontend (check the IP whitelist issue for the backend), `test-driven-development`, and `verification-before-completion`.
- There is no prototype code yet. The user wants it built from scratch in this folder.
