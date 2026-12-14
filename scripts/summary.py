"""Print parsed facts for the 5 options strategies from recorded fixtures (sanity check vs the deck)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from xray.trades import parse_meta, parse_trades  # noqa: E402

F = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
S = json.loads((F / "strategies.json").read_text())["result"]
D = {s["id"]: json.loads((F / f"trades_{s['id']}.json").read_text()) for s in S}
M = {m.id: m for m in parse_meta(S, D)}
opts = [m.id for m in M.values() if m.is_options]
total = 0
for i in opts:
    t = parse_trades(D[i]["result"], i)
    m = M[i]
    total += len(t)
    e = sum(x.closed_before_expiry for x in t)
    w = min(t, key=lambda x: x.pnl_pct)
    print(f"{m.name:28} {m.leverage:>4.0f}x trades={len(t):>3} early={e}/{len(t)} ({e/len(t):.0%}) "
          f"card={m.card_return_pct:+.2f}% dd={m.card_drawdown_pct:.2f}% aum=${m.allocated_usd:,.0f} "
          f"worst={w.pnl_pct}% on {w.entry:%d %b %Y}")
print(f"total options trades {total}; options AUM ${sum(M[i].allocated_usd for i in opts):,.0f}; "
      f"all-strategy AUM ${sum(m.allocated_usd for m in M.values()):,.0f}")
