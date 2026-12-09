import pytest

from winner_trading.risk import AccountState, Order, RiskEngine, RiskLimits


def account(**kw):
    base = {"equity": 10_000.0, "peak_equity": 10_000.0, "day_start_equity": 10_000.0, "week_start_equity": 10_000.0}
    base.update(kw)
    return AccountState(**base)


def buy(qty=10, price=100.0, stop=98.0, **kw):
    return Order("buy", qty, price, stop, **kw)


def test_valid_order_is_approved():
    d = RiskEngine().check_order(buy(), account())  # risque 20 sur 10 000 = 0,2 %
    assert d.approved and d.reasons == ()


def test_order_without_stop_is_refused():
    d = RiskEngine().check_order(buy(stop=None), account())
    assert not d.approved and "stop-loss absent" in d.reasons


def test_stop_on_wrong_side_is_refused():
    assert not RiskEngine().check_order(buy(stop=102), account()).approved
    assert not RiskEngine().check_order(Order("sell", 1, 100, 98), account()).approved


def test_risk_per_trade_cap():
    d = RiskEngine(RiskLimits(max_risk_per_trade=0.01)).check_order(buy(qty=100, stop=95), account())
    assert not d.approved and any("risque par trade" in r for r in d.reasons)


def test_exposure_cap_means_no_leverage_by_default():
    d = RiskEngine().check_order(buy(qty=100, price=100, stop=99.9), account())  # 10 000 = 1x : ok
    assert d.approved
    d = RiskEngine().check_order(buy(qty=101, price=100, stop=99.9), account())  # 1,01x : refusé
    assert not d.approved and any("exposition" in r for r in d.reasons)


def test_existing_exposure_counts():
    d = RiskEngine().check_order(buy(qty=60, stop=99.9), account(open_exposure=5_000))
    assert not d.approved


@pytest.mark.parametrize(
    "state",
    [
        {"equity": 9_600, "peak_equity": 9_600, "week_start_equity": 9_600},  # -4 % sur la journée
        {"equity": 9_300, "peak_equity": 9_300, "day_start_equity": 9_300},  # -7 % sur la semaine
        {"equity": 8_400, "day_start_equity": 8_400, "week_start_equity": 8_400},  # -16 % depuis le sommet
    ],
)
def test_loss_limits_halt_new_positions(state):
    engine = RiskEngine()
    d = engine.check_order(buy(), account(**state))
    assert not d.approved and engine.halted is not None


def test_halt_stays_until_manual_resume():
    engine = RiskEngine()
    engine.check_order(buy(), account(equity=9_600, peak_equity=9_600, week_start_equity=9_600))
    # le compte se redresse : l'arrêt reste en place
    assert not engine.check_order(buy(), account()).approved
    with pytest.raises(ValueError):
        engine.resume()
    engine.resume(confirm=True)
    assert engine.check_order(buy(), account()).approved


def test_closing_orders_are_never_blocked():
    engine = RiskEngine()
    engine.check_order(buy(), account(equity=8_000, day_start_equity=8_000, week_start_equity=8_000))
    assert engine.halted
    assert engine.check_order(Order("sell", 10, 100, closing=True), account()).approved


def test_invalid_order():
    assert not RiskEngine().check_order(Order("buy", 0, 100, 98), account()).approved
