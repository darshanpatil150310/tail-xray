# Tail X-ray: crash-test a strategy before you copy it

**Team TechMasters** (TM-6106BB56F7E): Ojas, Darshan, Devansh, Siddhant. Delta Exchange × Techfest IIT Bombay, Algo Trading Innovation Challenge, Round 2.
**Live app:** https://tail-xray.vercel.app  **Code:** https://github.com/darshanpatil150310/tail-xray  **AlgoHub features:** Algo Marketplace, using Trade Data.

## The gap

An Algo Marketplace card shows a strategy's last seven days: return, drawdown, Sharpe. Copiers lose money on crash days, and a crash day is rarely in that window. On 5 Feb 2026 one copied trade of the **BTC Intraday Option Scalper lost −44.42%**. Its card today still shows **+34.34%**. The five live options strategies sell short-dated options at 10–25× leverage, and about **$379k from 979 traders** is copied into them (live figures, 15 Dec 2026). The card can't show the day that would break the copier.

## What Tail X-ray does

1. **Learn.** From each strategy's public trade log (468 closed trades across the five), it learns today's typical position (entry time, strikes and size of the last 20 trades) and the strategy's exit behaviour. A gradient-boosted tree model per strategy scores every minute of a trade on six inputs (P&L, loss vs premium, minutes held, minutes to expiry, spot move, distance to the nearest strike) and outputs the chance it closes in that minute.
2. **Crash.** It replays that position through **120 real crash days** (30 BTC, 90 ETH: the high or low moved 8%+ from the open, 1 Jan 2024 to 14 Dec 2026), minute by minute on Delta's own 1-minute option mark prices, expired options included.
3. **Show.** One line on the card: the worst replayed day, as a *likely* case (it exits the way it usually does) and a *bad* case (the stop fills a minute late at that minute's worst price, or never fires). A plain-language replay explains each day: when it sold, which strike broke, when the trader's limit was crossed.
4. **Guard.** The trader sets one daily loss limit. If a strategy can break it, the copy is **paused and no order is sent**; the guard explains why and offers the largest size that stays inside the limit on every replayed day. If the trader accepts, the **resized order is placed through Delta's order API** (testnet: signed requests, post-only limit sells, cancelled after 60 s). The guard can also **hedge**: it buys protective options so the copy stays inside the limit (BTC Consistent Strangles at $500 and 15%: worst day −87% → −31% with the hedge, copied at 45% size). It never closes positions; the trader decides.

## Also in the live app

**Judge mode** (one click opens a ready demo account) · **confidence level** on every X-ray (from trade count and replay accuracy) · **stress test** (crash moves worse than history) · **live watch** of open positions against the limit · **money calculator** for Delta · real **accounts** saved in Postgres · **run your own strategy** through the crash library · **Telegram alerts** via webhook (`/disconnect` unlinks) · a 10-slide pitch at **tail-xray.vercel.app/deck**, all numbers live.

## The user journey (works end to end in the live app)

Riya has $500 and a 15% daily limit. All five plates turn red. She opens the Scalper: card +34.34%, X-ray **−50.34% on 5 Dec 2026**. She plays the day: it sells a 44,200 put and 44,600 call at 15:25 IST; BTC rises through the call, then at 16:00 swings back through the put, and at 16:01 her 15% limit is crossed. She clicks Copy: **paused, no order sent**, breached on 3 of 30 crash days. The guard offers **$125 (25%)**, which keeps that day at −12.6%. She accepts and the resized strangle goes to Delta's order API. Every decision is written to a **decision record** with the five things the guidelines ask for (what the trader did, what X-ray detected, the decision, why, the action taken) and, when a bot is configured, sent to the trader's **Telegram**. Judges can change the limit, amount, strategy, crash day and copy size; every output is recomputed by the backend.

## Does the AI work? Results computed by the app

| Strategy | Lev | Card drawdown | Worst replayed (bad / likely) | Replay vs real P&L corr. | Worst real trade, day hidden: real vs bad case |
|---|---|---|---|---|---|
| BTC Intraday Option Scalper | 25× | 36.98% | −50.34% / −1.27% (5 Dec 2026) | 0.89 | −44.42% vs −41.95% (2.5 pts) |
| BTC Consistent Strangles | 15× | 5.64% | −86.38% / −5.62% (5 Dec 2026) | 0.76 | −6.51% vs −19.85% |
| BTC Profit Engine | 25× | 12.72% | −58.41% / −0.49% (3 Dec 2026) | 0.38 | −2.77% vs −4.23% |
| ETH Consistent Strangles | 10× | 26.58% | −100% / −61.94% (3 Feb 2025) | 0.99 | −34.70% vs −43.45% |
| ETH Night Premium Pro | 25× | 13.93% | −100% / −100% (21 May 2024) | 0.83 | −8.01% vs −9.23% |

- **Hidden-day test:** with the Scalper's worst real day (5 Feb 2026) removed from training, the bad case was −41.95% against the real −44.42%: **2.5 points**, inside the ≤5 points promised in Round 1.
- **True out-of-sample:** trained only on days before 28 Nov 2026, ETH Consistent Strangles' bad case for 5 Dec 2026 was −43.45%; the real trade lost −34.70%.
- **Weak spots, stated up front:** Profit Engine's replays track its real trades loosely (corr. 0.38); the bad case is deliberately cautious and can sit far below the real loss (BTC Strangles out of sample: −58.84% vs −6.49% real).

## The case for Delta (numbers from the app's `/api/value`, $500 copier, 15% limit)

- **$378,920** of copied capital sits in strategies whose worst replayed day breaks a 15% limit: 100% of the options capital scored.
- **5 of 5** paused strategies stay copyable at a smaller size (15–25%), so the copier keeps trading instead of skipping the strategy or leaving after an 86% day.
- **$2.76/day** in fees (0.03% of notional per fill, at each strategy's 30-day trade rate) is still earned from one $500 copier at the resized sizes, against $0 if they leave.
- **Retention value** (`/api/value`, 1,000 copiers, 30% would quit after a crash day): about **$208,663/yr** in fees kept by keeping 300 copiers trading.
- **What we'd measure with Delta:** copiers still active 30 days after a crash day with the guard on vs off; copied volume kept; creators earning a "crash-tested" line on their card. We don't claim a revenue total we haven't measured.

## Could Delta ship it?

It uses only Delta's public endpoints (`/v2/strategies`, `/v2/strategies/trades`, `/v2/history/candles` with `MARK:` symbols, `/v2/tickers`) plus the authenticated order API. Each model is a small tree ensemble written in numpy, with no GPU and no heavy infrastructure. The crash library rebuilds nightly (about 15 min) and a strategy is re-scored when it opens a position. Today it runs as one FastAPI app with a plain JS/SVG frontend in Vercel's Mumbai region; 103 automated tests. Telegram alerts use a signed Bot API webhook. For live orders from the cloud, a small relay (``relay/``) on a fixed Indian IP forwards signed orders, since Delta requires whitelisted IPs.

## Honest limits and next steps

The learned model imitates the creator's exits; it is not their code. 1-minute marks only approximate slippage, and older option marks are sparse (missing minutes are carried forward; days with no marks are skipped and counted). Strategies with under 30 trades are marked "not enough data". Options strategies only. Delta's testnet accepts orders only from whitelisted IPs and Vercel's outbound IP changes per request, so the hosted app shows the decision and Delta's refusal; the live order runs from a whitelisted machine. **Next:** futures strategies with margin and liquidation, a crash generator harsher than history, and the guard checking each new position of an active copy.

## Against the six must-haves

| Must-have | Where it is in the app |
|---|---|
| Delta's real APIs, own key | Live card stats and prices from Delta's public API; resized orders signed with our testnet key to `POST /v2/orders` |
| One journey end to end | Set limit → X-ray → play the crash day → Copy → paused → resized order → decision record |
| The AI really works | Per-strategy exit model scores every minute of each replay on request; outputs change with every input |
| Interactive | Limit, amount, strategy, crash day and copy size are all live inputs |
| Case for Delta | `/api/value`: capital at risk, strategies kept by resizing, fees kept per copier, recomputed for each limit and amount |
| Block / resize / hedge | Each decision sends its order to Delta and writes a decision record |
| Code and backup | Public repo with a run README (Python 3.12, `uvicorn app.main:app`) and 103 tests |
