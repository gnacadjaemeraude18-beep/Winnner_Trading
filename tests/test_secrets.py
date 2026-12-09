import pytest

from winner_trading.secrets import MissingSecretError, get_secret


def test_reads_environment(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "valeur-secrete")
    assert get_secret("LLM_API_KEY").reveal() == "valeur-secrete"


def test_value_never_in_repr_or_str(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "valeur-secrete")
    secret = get_secret("LLM_API_KEY")
    assert "valeur-secrete" not in repr(secret)
    assert "valeur-secrete" not in str(secret)
    assert "valeur-secrete" not in f"{secret}"


def test_reads_file(monkeypatch, tmp_path):
    f = tmp_path / "secret.txt"
    f.write_text("depuis-fichier\n", encoding="utf-8")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL_FILE", str(f))
    assert get_secret("DATABASE_URL").reveal() == "depuis-fichier"


def test_environment_wins_over_file(monkeypatch, tmp_path):
    f = tmp_path / "s.txt"
    f.write_text("fichier", encoding="utf-8")
    monkeypatch.setenv("REDIS_URL", "env")
    monkeypatch.setenv("REDIS_URL_FILE", str(f))
    assert get_secret("REDIS_URL").reveal() == "env"


def test_missing_required(monkeypatch):
    monkeypatch.delenv("BRIDGE_SHARED_SECRET", raising=False)
    monkeypatch.delenv("BRIDGE_SHARED_SECRET_FILE", raising=False)
    with pytest.raises(MissingSecretError, match="BRIDGE_SHARED_SECRET"):
        get_secret("BRIDGE_SHARED_SECRET")


def test_missing_optional_returns_none(monkeypatch):
    monkeypatch.delenv("X_SECRET", raising=False)
    monkeypatch.delenv("X_SECRET_FILE", raising=False)
    assert get_secret("X_SECRET", required=False) is None


def test_unreadable_file(monkeypatch, tmp_path):
    monkeypatch.delenv("Y_TOKEN", raising=False)
    monkeypatch.setenv("Y_TOKEN_FILE", str(tmp_path / "absent.txt"))
    with pytest.raises(MissingSecretError):
        get_secret("Y_TOKEN")
