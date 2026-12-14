import pytest

from xray.guard import check, floor_to_step
from xray.value import value_summary


def sx(bad=-63.7, date="2024-08-05", enough=True, aum=100000.0, size_mult=12.5, tpd=1.0, days=None, name="S"):
    days = days if days is not None else [{"date": date, "bad_pct": bad, "likely_pct": bad / 3}]
    return {
        "meta": {"id": 1, "name": name, "allocated_usd": aum},
        "template": {"size_mult": size_mult},
        "enough_data": enough,
        "worst": {"date": date, "bad_pct": bad, "likely_pct": bad / 3} if days else None,
        "days": days,
        "trades_per_day": tpd,
    }


def test_floor_to_step():
    assert floor_to_step(0.314) == 0.30
    assert floor_to_step(0.049) == 0.0


def test_allow_when_worst_within_limit():
    d = check(sx(bad=-16.9), amount=500, limit_pct=20)
    assert d.action == "allow" and d.suggested_fraction == 1.0


def test_pause_and_resize():
    d = check(sx(bad=-63.7), amount=500, limit_pct=20)
    assert d.action == "pause"
    assert d.suggested_fraction == 0.30
    assert d.suggested_amount == 150.0
    assert d.resized_worst_pct == pytest.approx(-19.11)
    assert any("63.7" in r and "20" in r for r in d.reasons)


def test_days_over_limit_counted():
    days = [{"date": f"2024-01-0{i}", "bad_pct": b, "likely_pct": 0} for i, b in enumerate([-5, -25, -30, -10], 1)]
    d = check(sx(bad=-30, days=days), amount=500, limit_pct=20)
    assert d.days_over_limit == 2 and d.days_tested == 4


def test_limit_clamped():
    assert check(sx(bad=-16.9), 500, 0).limit_pct == 1
    assert check(sx(bad=-16.9), 500, 250).limit_pct == 100


@pytest.mark.parametrize("amount", [0, -5, 2e7, float("nan")])
def test_bad_amount_rejected(amount):
    with pytest.raises(ValueError):
        check(sx(), amount, 20)


def test_bad_limit_rejected():
    with pytest.raises(ValueError):
        check(sx(), 500, "abc")


def test_not_scored_for_thin():
    d = check(sx(enough=False), 500, 20)
    assert d.action == "not_scored" and d.suggested_fraction is None


def test_no_size_fits():
    d = check(sx(bad=-100.0), 500, 3)
    assert d.action == "pause" and d.suggested_fraction == 0.0 and d.suggested_amount == 0.0


def test_value_counts_capital_over_limit():
    strategies = [sx(bad=-63.7, aum=200000, name="A"), sx(bad=-10, aum=50000, name="B"), sx(enough=False, aum=10000, name="C")]
    v = value_summary(strategies, limit_pct=20, amount=500)
    assert v["capital_over_limit_usd"] == 200000
    assert v["scored_capital_usd"] == 250000
    assert v["share_over_limit"] == pytest.approx(0.8)
    assert v["strategies_paused"] == 1 and v["strategies_kept_by_resize"] == 1
    a = next(r for r in v["rows"] if r["name"] == "A")
    # $500 x 0.30 x 12.5 notional per leg, 2 legs, entry+exit fills, 0.03% fee, 1 trade/day
    assert a["fee_per_day_resized_usd"] == pytest.approx(500 * 0.30 * 12.5 * 2 * 2 * 0.0003)
