import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")

from winner_trading.ml.features import make_features, make_labels
from winner_trading.ml.walkforward import NO_TRADE, decide, net_pnl, pick_margin


def _frame(n=400, seed=3):
    rng = np.random.default_rng(seed)
    close = 1800 + np.cumsum(rng.normal(0, 2, n))
    t = pd.date_range("2024-01-01", periods=n, freq="h")
    return pd.DataFrame(
        {"time": t, "open": close - 0.3, "high": close + 1.5, "low": close - 1.5, "close": close,
         "volume": rng.integers(100, 900, n).astype(float)}
    )  # fmt: skip


def test_features_ne_regardent_pas_le_futur():
    df = _frame()
    full = make_features(df)
    cut = df.copy()
    cut.loc[300:, ["open", "high", "low", "close"]] += 50  # on abîme le futur
    changed = make_features(cut)
    pd.testing.assert_frame_equal(full.iloc[:300], changed.iloc[:300])


def test_etiquette_entre_a_l_ouverture_suivante():
    df = _frame()
    lab = make_labels(df, 4)
    assert lab["ret"].iloc[10] == pytest.approx(df["close"].iloc[14] - df["open"].iloc[11])
    assert not lab["valid"].iloc[-1]


def test_etiquette_exclut_les_trous():
    df = _frame()
    df.loc[200:, "time"] += pd.Timedelta(days=2)
    assert not make_labels(df, 4)["valid"].iloc[199]


def test_decision_et_cout():
    p = np.array([0.7, 0.5, 0.3])
    side = decide(p, 0.1)
    assert list(side) == [1, 0, -1]
    assert list(net_pnl(side, np.array([2.0, 5.0, -2.0]), 0.4)) == pytest.approx([1.6, 0.0, 1.6])


def test_marge_aucun_trade_si_la_validation_est_perdante():
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 1, 2000)
    ret = rng.normal(0, 1, 2000)  # aucun lien entre p et ret
    assert pick_margin(p, ret, cost=0.5) == NO_TRADE
