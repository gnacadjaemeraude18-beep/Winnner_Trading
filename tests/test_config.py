import pytest
import yaml

from winner_trading.config import LIVE_CONFIRMATION, ConfigError, load_config, resolve_env


def write(tmp_path, env, **extra):
    cfg = {"mode": env, "symbol": "XAUUSD", "risk": {"risk_per_trade": 0.01, "max_risk_per_trade": 0.02}}
    cfg.update(extra)
    (tmp_path / f"config.{env}.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")


def test_default_environment_is_paper(monkeypatch):
    monkeypatch.delenv("WT_ENV", raising=False)
    assert resolve_env() == "paper"


def test_env_var_selects_environment(monkeypatch):
    monkeypatch.setenv("WT_ENV", "backtest")
    assert resolve_env() == "backtest"


def test_unknown_environment_refused():
    with pytest.raises(ConfigError):
        resolve_env("prod")


def test_loads_paper(tmp_path):
    write(tmp_path, "paper")
    assert load_config("paper", tmp_path)["mode"] == "paper"


def test_mode_must_match_file(tmp_path):
    write(tmp_path, "paper", mode="live")
    with pytest.raises(ConfigError):
        load_config("paper", tmp_path)


def test_risk_cannot_exceed_cap(tmp_path):
    write(tmp_path, "paper", risk={"risk_per_trade": 0.05, "max_risk_per_trade": 0.02})
    with pytest.raises(ConfigError):
        load_config("paper", tmp_path)


def test_live_needs_both_flags(tmp_path, monkeypatch):
    monkeypatch.delenv("WT_ALLOW_LIVE", raising=False)
    write(tmp_path, "live")
    with pytest.raises(ConfigError):
        load_config("live", tmp_path)
    write(tmp_path, "live", live_confirmation=LIVE_CONFIRMATION)
    with pytest.raises(ConfigError):  # variable d'environnement absente
        load_config("live", tmp_path)
    monkeypatch.setenv("WT_ALLOW_LIVE", "1")
    assert load_config("live", tmp_path)["mode"] == "live"


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_config("paper", tmp_path)
