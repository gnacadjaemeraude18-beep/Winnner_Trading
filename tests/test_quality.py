from datetime import datetime, timedelta, timezone

from winner_trading.data import Candle
from winner_trading.quality import check_quality

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)  # lundi 00:00


def c(hours, close=100.0, high=None, low=None, open_=None):
    return Candle(
        time=T0 + timedelta(hours=hours),
        open=open_ if open_ is not None else close,
        high=high if high is not None else close + 1,
        low=low if low is not None else close - 1,
        close=close,
    )


def test_clean_data_is_ok():
    r = check_quality([c(i) for i in range(10)])
    assert r.ok and r.count == 10


def test_detects_duplicates_and_disorder():
    r = check_quality([c(0), c(1), c(1), c(0)])
    assert r.duplicates >= 1 and r.unsorted == 1 and not r.ok


def test_detects_invalid_ohlc():
    r = check_quality([c(0), c(1, high=90, low=95), c(2, close=-5, low=-6)])
    assert len(r.invalid_ohlc) == 2 and not r.ok


def test_detects_outlier_jump():
    r = check_quality([c(0, 100), c(1, 100), c(2, 150)])
    assert len(r.outliers) == 1 and not r.ok


def test_abnormal_gap_is_flagged():
    r = check_quality([c(0), c(1), c(5)])
    assert len(r.gaps) == 1 and not r.ok


def test_weekend_gap_is_not_an_error():
    friday_22h = (4 * 24) + 22  # vendredi 22:00
    sunday_22h = (6 * 24) + 22
    r = check_quality([c(friday_22h), c(sunday_22h)])
    assert r.gaps == [] and r.market_closures == 1 and r.ok


def test_summary_mentions_status():
    assert "OK" in check_quality([c(0), c(1)]).summary()
    assert "À CORRIGER" in check_quality([c(0), c(5)]).summary()
