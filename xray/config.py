"""Project-wide constants (see CLAUDE.md and the plan's Global Constraints)."""
import os
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
# On Vercel the code folder is read-only; only the temp dir is writable.
CACHE_DIR = Path(tempfile.gettempdir()) / "tailxray-cache" if os.environ.get("VERCEL") else DATA_DIR / "cache"

PUBLIC_CDN = "https://cdn.india.deltaex.org"
PUBLIC_API = "https://api.india.delta.exchange"
TESTNET_API = "https://cdn-ind.testnet.deltaex.org"
USER_AGENT = "tailxray-prototype"

MAX_CANDLES = 2000
RESOLUTION_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "1d": 86400}

CRASH_THRESHOLD = 0.08
CRASH_START = date(2024, 1, 1)
CRASH_END = date(2026, 12, 14)  # deck said Nov 2026; extended to include the 4 Dec 2026 ETH loss

# Delta's spot index (what options settle against); history from 18 Dec 2023
SPOT_INDEX = {"BTC": ".DEXBTUSD", "ETH": ".DEETHUSD"}
STRIKE_STEP = {"BTC": 200.0, "ETH": 10.0}

EXPIRY_HOUR_UTC = 12  # daily options expire 17:30 IST
TEMPLATE_LAST_N = 20
MIN_TRADES = 30
FEE_RATE = 0.0003
