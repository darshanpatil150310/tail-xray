# Tail X-ray Round 2 Prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A live web app where a trader sets a daily loss limit, sees each Delta Algo Marketplace options strategy's worst replayed crash day (learned from its public trades and replayed on Delta's real 1-minute option marks), watches the replay, and tries to copy. The guard then blocks the copy or resizes it, and the resized order is really placed through Delta's API on testnet.

**Architecture:**
- One Python package, `xray/`, holds the pipeline: public data client, trade parser, crash days, replay engine, exit model, X-ray scorer, guard, explainer and signed trading client.
- An offline script, `scripts/build_library.py`, trains the models and caches crash-day candles and replay minute paths in `data/`.
- A FastAPI app, `app/`, loads that store. Per request it pulls live card stats and live tickers from Delta, re-scores against the judge's inputs (limit, amount, strategy, crash day), and places or cancels testnet orders.
- A static HTML/JS frontend in `app/static/` is served by the same app, so there is one deployment.

**Tech stack:** Python 3.12, FastAPI, uvicorn, httpx, pandas, numpy, scikit-learn (HistGradientBoostingClassifier), pytest, respx (HTTP mocking). Frontend: vanilla JS and Chart.js from a CDN. Hosting: Render (decided in Task 0).

**Spec:** `CLAUDE.md` (competition rules, the Round 1 proposal, and Round 2 must-haves and scoring). Source decks: `TailXray-TechMasters-6-slides (1).pdf` (Round 1) and `TailXray-TechMasters-Round2-Deck.pdf` (its method in Appendix B).

## Global Constraints

- Every number shown in the UI comes from code running on Delta data. No hard-coded results. Deck figures (456, 0.92, −41.3%, 105, …) are **targets**; the slides get updated to whatever `build_library.py` outputs.
- Public data hosts: `https://cdn.india.deltaex.org/v2/strategies`, `/v2/live_analytics`, `/v2/strategies/trades?strategy_id=N`. Candles: `https://api.india.delta.exchange/v2/history/candles` (max 2000 per call).
- Trading host is testnet only: `https://cdn-ind.testnet.deltaex.org`. Production keys and real funds are never used.
- Send the `User-Agent: tailxray-prototype` header on every Delta request.
- Keys come only from the env vars `DELTA_API_KEY` and `DELTA_API_SECRET` (`.env`, git-ignored). Never log or return them.
- A crash day is a BTC or ETH UTC day where `max(high-open, open-low)/open >= 0.08`, from 2024-01-01 to 2026-11-30.
- Times: daily options expire at 12:00 UTC (17:30 IST). Show times in the UI in IST.
- Position template: the median strike distance (%) and median size multiple of the **last 20 trades**, entered at the median entry time, with strikes rounded to a listed strike.
- Likely case = the median exit of the model's exit distribution. Bad case = the worse of (a) the worst exit in the 5–95% exit window, filled one minute late at that minute's worst option price (candle high for a short leg), and (b) no exit, held to expiry. Losses are capped at −100% of capital.
- A strategy with fewer than 30 trades is shown as "not enough data" and never scored.
- The guard never closes positions. It either allows the copy, or pauses it and offers a smaller size (fraction = limit / |bad-case worst day|), or lets the trader go anyway.
- Marketplace fee for the value-for-Delta numbers: 0.03% of notional per trade.

## Review Focus

1. A judge sets the limit to 0%, 100% or a non-number, or the amount to 0, a negative number or $10M. Expected: a clear validation message and no crash. The limit is clamped to 1–100.
2. The judge picks a futures strategy, or one with fewer than 30 trades. Expected: a "not enough data / options only for now" card, not an error.
3. An option symbol has no candles for a crash day (the strike wasn't listed). Expected: the replay uses the nearest listed strike that has data and says so, or that day is skipped and the day count reflects it.
4. Delta's public API is down, slow or returns 429 during judging. Expected: the app serves the cached store with a visible "cached at …" label instead of failing.
5. A testnet order is rejected (bad symbol, insufficient testnet margin, expired signature, IP not whitelisted). Expected: the UI shows Delta's actual error message. The guard decision still shows and nothing pretends to have succeeded.

---

## File Structure

```
xray/__init__.py
xray/config.py          constants above (hosts, thresholds, dates, fee)
xray/delta_public.py    public GET client + disk cache (data/cache/)
xray/trades.py          trade-log parsing -> Trade, StrategyMeta
xray/crashdays.py       daily candles -> crash days
xray/options.py         option symbol build/parse, strike rounding, mark candles
xray/profile.py         position template from last 20 trades
xray/replay.py          minute-by-minute P&L path for a template on a day
xray/exit_model.py      features, training, per-minute close probability
xray/scorer.py          likely/bad case per day, worst day, accuracy checks
xray/guard.py           guard decision + resize
xray/value.py           value-for-Delta numbers
xray/explain.py         plain-language replay story
xray/delta_trading.py   signed testnet client (place/cancel/positions)
scripts/probe.py        records API fixtures into tests/fixtures/
scripts/build_library.py builds data/store.json + data/paths/*.parquet
app/main.py             FastAPI routes
app/static/index.html, app.js, style.css
tests/...               one test file per module
README.md               run instructions; docs/SUBMISSION.md = 2-page README
```

---

### Task 0: Environment, accounts, deploy decision (user and Claude together; no code)

- [ ] Install Python 3.12 per-user (python.org installer, "install for me only"), plus portable git or the GitHub Desktop flow. List both in `CLEANUP.md`.
- [ ] Create the venv `.venv` in the project folder and add `requirements.txt`: fastapi, uvicorn[standard], httpx, pandas, numpy, scikit-learn, pyarrow, python-dotenv, pytest, respx.
- [ ] `git init`, add `.gitignore` (`.venv/`, `.env`, `data/cache/`, `__pycache__/`), and create a GitHub repo for the team.
- [ ] The user creates a Delta **demo (testnet)** account and an API key with trading permission, and pastes it into `.env` themselves.
- [ ] **Whitelist test:** run `scripts/probe.py --auth` (Task 9 provides it; until then use a 10-line signed `GET /v2/positions/margined` call) from the laptop. Expected: HTTP 200. Then record whether the key's settings force an IP whitelist.
- [ ] Decide hosting. If there's no forced whitelist, use Render. If there is one: Render for the app, plus the trading calls proxied through a machine with a whitelisted IP, or run the app on a laptop behind a Cloudflare tunnel. Record the decision in `CLAUDE.md`.

> **Update (Task 1 done, 15 Dec):** `/v2/live_analytics` returns 404, so `live_analytics()` was dropped. `strategy_trades(id) -> dict` returns `{"meta": card stats, "result": trades}`, and `list_strategies()` carries subscribers and AUM in `stats`. Task 2's `parse_meta` takes `(strategies, trades_docs: dict[int, dict])`, and Task 10 uses these instead of live_analytics.

### Task 1: Public client with cache, and recorded fixtures

**Files:** Create `xray/config.py`, `xray/delta_public.py`, `scripts/probe.py`, `tests/test_delta_public.py`, `tests/fixtures/*.json`

**Interfaces produced:**
- `get_json(url: str, params: dict | None = None, cache: bool = True) -> dict`: disk cache keyed by URL+params under `data/cache/`. Retries 429 using `X-RATE-LIMIT-RESET`.
- `list_strategies() -> list[dict]`, `live_analytics() -> list[dict]`, `strategy_trades(strategy_id: int) -> list[dict]`
- `candles(symbol: str, resolution: str, start: int, end: int) -> pd.DataFrame` with columns `time` (int, UTC s), `open`, `high`, `low`, `close`. Paginates in 2000-candle windows and is sorted by time.

- [ ] Step 1: `scripts/probe.py` saves raw responses: strategies, live_analytics, trades for every options strategy, `MARK:P-BTC-71400-050226` 1m for 5 Feb 2026, BTCUSD 1d for 2024. Run it and commit the fixtures.
- [ ] Step 2: Failing tests (respx mocks serve the fixtures): `test_candles_paginates_over_2000` (a 3-day 1m request makes 3 calls and returns 4320 rows sorted, with no duplicate times); `test_cache_hit_makes_no_request`; `test_429_retries_after_reset_header`.
- [ ] Step 3: Implement. Step 4: `pytest tests/test_delta_public.py -v` passes. Step 5: Commit.

### Task 2: Trade-log parsing

**Files:** Create `xray/trades.py`, `tests/test_trades.py`

**Interfaces produced:**
- `@dataclass Leg(symbol: str, kind: Literal["call","put","future"], strike: float | None, expiry: datetime | None, side: Literal["buy","sell"], size: float)`
- `@dataclass Trade(strategy_id: int, entry: datetime, exit: datetime, legs: list[Leg], pnl_pct: float, closed_before_expiry: bool)`. `pnl_pct` is relative to strategy capital (Delta records P&L on $1,000).
- `@dataclass StrategyMeta(id: int, name: str, leverage: float, is_options: bool, underlying: str, allocated_usd: float, traders: int, card_return_pct: float, card_drawdown_pct: float)`
- `parse_trades(raw: list[dict], strategy_id: int) -> list[Trade]` groups fills into round trips. `parse_meta(strategies: list[dict], analytics: list[dict]) -> list[StrategyMeta]`

- [ ] Step 1: Failing tests on the fixtures:
  - `test_scalper_5feb_loss`: the BTC Intraday Option Scalper trade dated 2026-02-05 has `pnl_pct == pytest.approx(-44.42, abs=0.05)` and a leg with symbol `P-BTC-71400-050226`, side `sell`.
  - `test_profit_engine_early_exits`: at least 94 BTC Profit Engine trades have `closed_before_expiry`, out of at least 117.
  - `test_five_options_strategies`: `parse_meta` finds exactly the 5 named options strategies with `is_options`.
- [ ] Step 2: Look at the fixture JSON and implement the field mapping (field names are only known from the fixture). Run the tests until they pass. Commit.

### Task 3: Crash days

**Files:** Create `xray/crashdays.py`, `tests/test_crashdays.py`

**Interfaces produced:** `@dataclass CrashDay(underlying: str, date: date, move_pct: float)`, plus `find_crash_days(daily: pd.DataFrame, underlying: str, threshold: float = 0.08) -> list[CrashDay]`

- [ ] Failing tests: a synthetic frame with an open of 100, a high of 109 and a low of 95 is a crash day (9%), and one with an open of 100, a high of 107.9 and a low of 92.1 is not. On the real BTC fixture, 2026-02-05 is included with `move_pct >= 0.14`.
- [ ] Implement, pass, commit. Then run on the full 2024-01-01..2026-11-30 range and **record the actual BTC and ETH counts in `CLAUDE.md`** (this resolves the 87 vs 105 inconsistency).

### Task 4: Options helpers and replay engine

**Files:** Create `xray/options.py`, `xray/replay.py`, `tests/test_options.py`, `tests/test_replay.py`

**Interfaces produced:**
- `option_symbol(kind: str, underlying: str, strike: float, expiry: date) -> str` returns e.g. `P-BTC-71400-050226`. `parse_symbol(s) -> Leg`
- `mark_candles(symbol: str, start: int, end: int) -> pd.DataFrame` loads `MARK:{symbol}` at 1m. When the strike has no data, `nearest_listed(kind, underlying, target_strike, expiry, start, end) -> tuple[str, pd.DataFrame]` tries strikes outward in the underlying's step (BTC 200, ETH 20; verify against the fixtures) and returns the first that has candles. It raises `NoData` after 10 tries.
- `@dataclass Template(underlying, entry_minute_utc: int, put_dist_pct: float, call_dist_pct: float, size_mult: float, overnight: bool)`
- `replay_path(t: Template, day: date) -> pd.DataFrame` with columns `time`, `spot`, `pnl_pct` (short premium minus mark × size_mult, as % of capital), `put_mark`, `call_mark`, `put_high`, `call_high`, plus attrs `put_symbol`, `call_symbol`, `premium_pct`. It runs from entry to expiry (12:00 UTC; for overnight strategies, the next day's expiry).

- [ ] Failing tests:
  - `test_symbol_roundtrip`
  - `test_replay_real_5feb`: the template is the real 5 Feb trade (its own strikes and size from the Task 2 fixture). `replay_path` at the real exit minute (16:53 IST) gives `pnl_pct` within 3 points of −44.42. This checks the pricing, not the model.
  - `test_pnl_scales_with_size` (doubling `size_mult` doubles `pnl_pct`)
- [ ] Implement, pass, commit.

### Task 5: Exit model

**Files:** Create `xray/exit_model.py`, `xray/profile.py`, `tests/test_exit_model.py`, `tests/test_profile.py`

**Interfaces produced:**
- `FEATURES = ["pnl_pct", "loss_x_premium", "minutes_held", "minutes_to_expiry", "spot_move_pct", "dist_nearest_strike_pct"]`
- `build_training_rows(trades: list[Trade]) -> pd.DataFrame`: one row per minute held, using each real trade's own legs, with label `closes_now` (1 only on the real exit minute).
- `train(rows: pd.DataFrame, exclude_dates: set[date] = frozenset()) -> ExitModel`. `ExitModel.close_prob(path: pd.DataFrame) -> np.ndarray` gives a per-minute hazard. `ExitModel.exit_distribution(path) -> np.ndarray` gives the probability of exiting at each minute, summing to ≤ 1, with the remainder meaning "held to expiry".
- `template_from_trades(trades: list[Trade]) -> Template` uses the medians of the last 20 trades.

- [ ] Failing tests:
  - `test_template_uses_last_20` (synthetic trades where only the last 20 have a 0.4% distance)
  - `test_exit_distribution_sums_le_1`
  - `test_excluded_day_not_in_training`
  - `test_model_prefers_exit_at_big_loss` (synthetic rows where trades always close when `loss_x_premium > 2`: close_prob at 3 is greater than at 0.5)
- [ ] Implement with `HistGradientBoostingClassifier(class_weight="balanced")`. Pass, commit.

### Task 6: Scorer and library build (the AI result everything else uses)

**Files:** Create `xray/scorer.py`, `scripts/build_library.py`, `tests/test_scorer.py`

**Interfaces produced:**
- `@dataclass DayResult(date, underlying, likely_pct, bad_pct, likely_exit_time, bad_exit_time, put_symbol, call_symbol, note: str | None)`
- `score_day(model: ExitModel, path: pd.DataFrame) -> DayResult` implements the Global Constraints likely/bad definitions and caps at −100.
- `@dataclass StrategyXray(meta: StrategyMeta, template: Template, days: list[DayResult], worst: DayResult, n_trades: int, correlation: float, share_real_ge_bad: float, worst_real: dict, worst_real_replay: DayResult, enough_data: bool)`
- `build_xray(meta, trades) -> StrategyXray`. Correlation compares the replayed likely P&L with the real P&L over all of the strategy's real trades. The worst real trade is replayed with a model trained with `exclude_dates={that day}`.
- `scripts/build_library.py` writes `data/store.json` (all StrategyXray as JSON) and `data/paths/{strategy_id}_{date}.parquet` (the minute paths the UI replays).

- [ ] Failing tests:
  - `test_bad_case_never_better_than_likely`
  - `test_bad_case_capped_at_minus_100`
  - `test_thin_record_not_scored` (25 trades gives `enough_data=False`)
  - `test_5feb_hidden_day_gap`, marked `@pytest.mark.slow`, on real cached data: the Scalper worst-real replay is trained without 2026-02-05. It reports `bad_pct` and the gap to −44.42 and asserts the gap is ≤ 5 points (the Round 1 promise). **If it fails, tell the team. Don't tune to the answer.**
- [ ] Implement, pass, run `python scripts/build_library.py`, and commit the store. Print the real numbers table (deck slide 7 and Appendix A format) to `docs/RESULTS.md`. The team updates the slides from it.

### Task 7: Guard and value for Delta

**Files:** Create `xray/guard.py`, `xray/value.py`, `tests/test_guard.py`, `tests/test_value.py`

**Interfaces produced:**
- `@dataclass GuardDecision(action: Literal["allow","pause","not_scored"], worst_bad_pct: float, limit_pct: float, suggested_fraction: float | None, suggested_amount: float | None, reasons: list[str])`
- `check(x: StrategyXray, amount: float, limit_pct: float) -> GuardDecision`. It validates and clamps `limit_pct` to [1,100] and requires `amount > 0` and ≤ 1e7 (otherwise ValueError, which the API returns as a 422 message). `suggested_fraction = floor_to_5pct(limit_pct / abs(worst_bad_pct))`.
- `value_summary(xrays: list[StrategyXray], limit_pct: float) -> dict`, which returns:
  - `capital_over_limit_usd`: allocated capital in strategies whose bad worst day exceeds the limit
  - `share_over_limit`
  - `copies_kept_by_resize`: the count of strategies that would be paused but fit at the suggested size
  - `fee_per_resized_copy_usd`: amount × fraction × size_mult × 2 legs × 0.0003 per trade
  - `daily_fee_kept_usd`

- [ ] Failing tests:
  - `test_allow_when_worst_within_limit` (worst −16.9, limit 20 → allow)
  - `test_pause_and_resize` (worst −63.7, limit 20 → pause, fraction 0.30)
  - `test_limit_clamped`
  - `test_bad_amount_rejected`
  - `test_not_scored_for_thin`
  - `test_value_counts_capital_over_limit` (synthetic)
- [ ] Implement, pass, commit.

### Task 8: Explainer

**Files:** Create `xray/explain.py`, `tests/test_explain.py`

**Interfaces produced:** `explain(x: StrategyXray, day: DayResult, path: pd.DataFrame, limit_pct: float) -> list[str]` returns 3–5 plain sentences built only from path and DayResult values. They cover: what was sold (strikes, premium), when spot crossed a strike, when the limit broke (IST), the likely and bad exits, and the put or call buy-back multiple (mark ÷ sale price).

- [ ] Failing tests: the sentences contain the actual strike numbers from `day.put_symbol`, the IST time of the limit breach computed from the path, and "×" with the buy-back multiple to 1 decimal place. A path that never breaches the limit says the strategy stays inside the limit.
- [ ] Implement, pass, commit.

### Task 9: Signed testnet trading client

**Files:** Create `xray/delta_trading.py`, `tests/test_delta_trading.py`

**Interfaces produced:**
- `sign(secret: str, method: str, timestamp: str, path: str, query: str, body: str) -> str` returns the hex HMAC-SHA256 of `method+timestamp+path+query+body`, where `query` includes the leading `?` or is empty.
- `class TestnetClient(key, secret, base="https://cdn-ind.testnet.deltaex.org")` with:
  - `product_id(symbol) -> int`
  - `place_limit(symbol, side, size: int, limit_price: str, post_only=True, client_order_id: str) -> dict`
  - `cancel(order_id, product_id) -> dict`
  - `positions() -> list`

  On a non-2xx response it raises `DeltaError(status, body)`.
- `resized_copy_orders(x: StrategyXray, amount: float, fraction: float, live_spot: float, chain: list[dict]) -> list[dict]` picks today's real listed strikes nearest the template distances (from live `GET /v2/tickers`) and computes contract sizes. It returns order specs and does not send them.

- [ ] Failing tests:
  - `test_sign_matches_docs_example` (use the docs' signature-data example `GET1542110948/v2/orders?product_id=1&state=open` with a fixed secret; the expected hex is computed once by hand with hmac and pinned)
  - `test_timestamp_fresh` (built under 5 s before send)
  - `test_error_surfaces_delta_message` (respx 401 body gives `DeltaError` with the body)
  - `test_resized_sizes_scale_with_fraction`
- [ ] Implement. Do a manual live check: `python -m xray.delta_trading --smoke` places one post-only far-from-market order on testnet and cancels it, printing both ids. Commit.

### Task 10: API

**Files:** Create `app/main.py`, `tests/test_api.py`

**Routes (JSON):**
- `GET /api/strategies?limit_pct=20` returns cards. It uses live card stats from `live_analytics()` merged with the store and falls back to the store with `cached_at` when the call fails. Each card has the X-ray line, a red/green status against the limit, and the days-over-limit count.
- `GET /api/strategies/{id}/xray` returns the full StrategyXray, including the list of crash days.
- `GET /api/strategies/{id}/replay?date=YYYY-MM-DD&limit_pct=20&size_mult=` returns the minute path, the likely and bad exits, the limit-breach minute and the explainer sentences. When `size_mult` is given, the P&L is re-scaled and re-scored live.
- `GET /api/market` returns live BTC/ETH spot and the nearest daily-expiry strangle marks from `/v2/tickers` (proof of live data).
- `POST /api/copy {strategy_id, amount, limit_pct, fraction?, go_anyway?: bool}` runs `guard.check`.
  - With no fraction, when paused: it returns the decision and **sends no order**. The block is logged as an action.
  - With a fraction: it builds `resized_copy_orders`, places them on testnet, and returns the order ids and Delta responses. The orders are cancelled after 60 s unless `keep=true`.
- `GET /api/value?limit_pct=` returns `value_summary`.
- `GET /api/actions` returns the last 50 guard actions (an in-memory log: detected, decision, why, action) for the "what the system did" panel.

- [ ] Failing tests with TestClient, with Delta mocked by respx:
  - limit changes flip a card's status
  - a bad limit or amount returns 422 with a message
  - paused copy without a fraction calls no order endpoint
  - a fraction places 2 orders
  - a public API outage still returns cards with `cached_at`
- [ ] Implement, pass, commit.

### Task 11: Frontend (use the frontend-design skill)

**Files:** Create `app/static/index.html`, `app.js`, `style.css`

Screens, following Riya's journey:
1. Header with the "My loss limit per day" slider (1–100, default 20), the amount input, and the live BTC/ETH spot from `/api/market`.
2. Five strategy cards with live card stats and the X-ray line. They turn red or green on every slider move, which calls `/api/strategies`.
3. The strategy page has four tabs:
   - Learn: the template, trade count, early-exit share and correlation.
   - Check: the hidden 5 Feb test.
   - Crash: the list of crash days, any of which can be picked.
   - Replay: a Chart.js chart of spot with the strike lines, and P&L with the dashed limit line, likely exit, bad exit, real exit (5 Feb), play/pause, and the explainer text.
4. Copy flow: the guard modal shows the decision and reasons. The buttons are "Copy at X%" (places testnet orders and shows the order ids and Delta's response), "Go anyway" and "Cancel".
5. A "What the system did" activity panel from `/api/actions`, and a "Value for Delta" panel from `/api/value`, which updates with the limit.

- [ ] Manual verification in the browser:
  - Changing the limit, amount, strategy and crash day changes the outputs.
  - The judge path works for inputs other than the demo ones.
  - The page works at 90% zoom on a laptop screen.
  - Every number traces back to an API response (there are no literals in the JS except labels).
- [ ] Commit.

### Task 12: Deploy, READMEs, deck sync

- [ ] Deploy to the host from Task 0, with the env vars set in the host dashboard. Open the live URL in a fresh browser and run the full journey, including one real testnet order.
- [ ] `README.md`: how to run (venv, `.env`, `python scripts/build_library.py`, `uvicorn app.main:app`).
- [ ] `docs/SUBMISSION.md`: the 2-page README covering the problem, the journey, how the AI works, the results from `docs/RESULTS.md`, value for Delta with `/api/value` numbers, how Delta would ship it, and the limits.
- [ ] Update the deck with real numbers. Slide 8 changes to "FastAPI backend on Delta's APIs, testnet orders". Cut the pitch to a 7-minute demo-led version and add a Q&A answer on the Round 1 items deferred: the crash generator, margin and liquidation rules, and futures.
- [ ] Commit and push. Submit the live URL, the repo URL and the 2-page README.

---

## Team split (4 people, in parallel after Task 1)
- **Darshan:** Tasks 2, 5, 6 (data and AI). These are on the critical path.
- **Devansh:** Tasks 3, 4 (crash days, options pricing, replay).
- **Siddhant:** Tasks 7, 9, 10 (guard, value, trading client, API).
- **Ojas:** Tasks 8, 11, 12 (explainer, frontend against mocked API JSON, deploy, docs, deck).

Order: Task 0 and Task 1 first (today) → the rest in parallel → Task 6's real numbers by the end of 16 Dec → Task 12 on the morning of 17 Dec.
