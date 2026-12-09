import json

from winner_trading.__main__ import main


def test_main_fails_cleanly_without_config(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)  # pas de dossier config ici
    monkeypatch.delenv("WT_ENV", raising=False)
    assert main() == 1
    last = capsys.readouterr().err.strip().splitlines()[-1]
    assert json.loads(last)["event"] == "configuration_invalide"


def test_main_ok_with_paper_config(monkeypatch, tmp_path, capsys):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config.paper.yaml").write_text("mode: paper\nsymbol: XAUUSD\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("WT_ENV", raising=False)
    assert main() == 0
    events = [json.loads(line)["event"] for line in capsys.readouterr().err.strip().splitlines()]
    assert events == ["demarrage", "configuration_chargee"]
