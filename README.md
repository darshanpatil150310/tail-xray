# Tail X-ray: Team TechMasters

Delta Exchange × Techfest IIT Bombay, Algo Trading Innovation Challenge, Round 2 prototype.

**Every strategy has a worst day.** Tail X-ray learns how each Algo Marketplace options strategy behaves from its public trades. It replays today's typical position through every BTC/ETH crash day since 2024 on Delta's 1-minute option prices, and shows the worst day on the strategy card. When a trader's own daily loss limit could be broken, it pauses the copy and offers a size that fits. The resized order goes to Delta's API (testnet).

## Run it

Needs Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env           # add a Delta TESTNET API key (demo.delta.exchange)
uvicorn app.main:app --reload    # open http://127.0.0.1:8000
```

The repo ships the built library in `data/`. To rebuild it from Delta's live public data (about 15 minutes):

```
python scripts/fetch_training.py   # replays every real trade of the 5 options strategies
python scripts/build_library.py    # trains exit models, replays every crash day, writes data/store.json + docs/RESULTS.md
pytest                             # tests
```

## How it works

| Step | Code | What it does |
|---|---|---|
| Data | `xray/delta_public.py` | Delta public API: strategies, trade logs with fills, 1-minute spot index and option marks (expired options included) |
| Learn | `xray/trades.py`, `xray/profile.py`, `xray/exit_model.py`, `xray/gbt.py` | Round-trip trades → today's typical position (median of last 20). Gradient-boosted trees learn the per-minute chance the strategy closes, from 6 inputs |
| Crash | `xray/crashdays.py`, `xray/replay.py` | Days where BTC/ETH moved 8%+ from the open; minute-by-minute replay on real marks |
| Score | `xray/scorer.py` | Likely = median learned exit. Bad case = worst exit in the 5–95% window filled a minute late at the worst price, or never exiting |
| Show and guard | `xray/guard.py`, `xray/explain.py`, `xray/value.py` | Card line, plain-language replay story, pause plus resize against the trader's limit, value-for-Delta numbers |
| Act | `xray/delta_trading.py` | Signed (HMAC-SHA256) Delta testnet client: places the resized strangle as post-only limit orders, cancels after 60 s |
| Alert | `xray/notify.py` | Optional Telegram alert for every guard decision (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`) |
| App | `app/main.py`, `app/static/` | FastAPI + plain JS/SVG frontend; decision record with what the trader did, what was detected, the decision, why and the action |

## Telegram alerts (optional)

1. Create a bot with @BotFather and put its token in `.env` as `TELEGRAM_BOT_TOKEN`.
2. Send the bot any message, then run `python -m xray.notify --chat-id` and put the number in `TELEGRAM_CHAT_ID`.
3. `python -m xray.notify --test` sends a test alert. On Vercel, add the same two variables in Project Settings → Environment Variables.

Results: [docs/RESULTS.md](docs/RESULTS.md). Submission write-up: [docs/SUBMISSION.md](docs/SUBMISSION.md).

Limits: a learned model is not the creator's code. One-minute prices approximate slippage. The bad case is deliberately cautious. Options strategies only, so far.
