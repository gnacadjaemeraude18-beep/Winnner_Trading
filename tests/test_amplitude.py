from datetime import datetime, timedelta, timezone

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pandas")
pytest.importorskip("lightgbm")

from winner_trading.data import Candle
from winner_trading.live import compare_ai as cmp
from winner_trading.live.ai import Policy
from winner_trading.live.engine import EngineConfig
from winner_trading.ml.amplitude import AmplitudeModel, candles_to_frame, train_amplitude
from winner_trading.ml.features import make_features


def market(n, seed=5, drift=0.02):
    """Marche au hasard dont l'agitation dépend de l'heure (structure que le modèle doit retrouver)."""
    rng = np.random.default_rng(seed)
    t0 = datetime(2021, 1, 1, tzinfo=timezone.utc)
    out, px = [], 1800.0
    for i in range(n):
        t = t0 + timedelta(hours=i)
        sd = 4.0 if 13 <= t.hour < 17 else 1.0
        o = px
        path = o + np.cumsum(rng.normal(drift, sd / 2, 4))
        px = float(path[-1])
        out.append(Candle(t, o, float(max(o, path.max())) + 0.1, float(min(o, path.min())) - 0.1, px, float(rng.integers(100, 900))))
    return out


@pytest.fixture(scope="module")
def trained():
    cs = market(5000)
    df = candles_to_frame(cs)
    f = make_features(df)
    model, ref = train_amplitude(df, f, 4000)
    return cs, df, f, model, ref


def test_le_modele_voit_les_heures_agitees(trained):
    cs, _, f, model, _ = trained
    s = model.scores(f)[4000:]
    hours = np.array([c.time.hour for c in cs[4000:]])
    assert np.nanmean(s[hours == 12]) > np.nanmean(s[hours == 20]) + 0.3


def test_l_entrainement_ignore_tout_ce_qui_suit_la_coupure(trained):
    cs, _, _, model, _ = trained
    broken = cs[:4000] + [Candle(c.time, 9.0, 99.0, 1.0, 50.0, 1.0) for c in cs[4000:]]
    df = candles_to_frame(broken)
    other, _ = train_amplitude(df, make_features(df), 4000)
    assert other.booster.model_to_string() == model.booster.model_to_string()


def test_score_en_direct_identique_au_rejeu(trained):
    """La fenêtre de 255 bougies du moteur donne le même avis que l'historique complet."""
    cs, _, f, model, _ = trained
    full = model.scores(f)
    for i in (4100, 4555, 4999):
        window = make_features(candles_to_frame(cs[i - cmp.WARMUP + 1 : i + 1])).iloc[[-1]]
        assert model.scores(window)[0] == pytest.approx(full[i], abs=0.02)


def test_sauvegarde_et_chargement(trained, tmp_path):
    cs, _, _, model, _ = trained
    m = AmplitudeModel(model.booster, model.columns, 4, model.trained_until, Policy(0.1, 0.4))
    path = tmp_path / "x" / "m.json"
    m.save(path)
    again = AmplitudeModel.load(path)
    assert again.policy == m.policy
    assert again.advise(cs[-255:]) == m.advise(cs[-255:])


def test_historique_trop_court_ou_sans_volume_refuse(trained):
    _, df, _, _, _ = trained
    flat = df.assign(volume=0.0)
    with pytest.raises(ValueError, match="volume"):
        train_amplitude(flat, make_features(flat), 4000)


def test_reglage_neutre_si_rien_ne_gagne():
    ref = np.linspace(0, 1, 100)
    assert cmp.tune(lambda p: 1.0, ref) == (None, Policy())
    q, pol = cmp.tune(lambda p: 2.0 if p and p.block_above and not p.reduce_above else 1.0, ref)
    assert q == (None, 0.8) and pol.block_above == pytest.approx(0.8, abs=0.02)


def test_comparaison_le_futur_ne_change_pas_le_reglage(monkeypatch):
    monkeypatch.setattr(cmp, "MIN_TRAIN", 3000)
    monkeypatch.setattr(cmp, "GRID", ((0.6, 0.9),))
    # apprentissage 2021, réglage 2022, test 2023
    cs = market(365 * 48 + 1500, drift=0.03)
    cfg = EngineConfig()
    [a] = cmp.compare(cs, cfg)
    cut = 365 * 48
    altered = cs[:cut] + [Candle(c.time, c.open, c.high + 5, c.low - 5, c.close, c.volume) for c in cs[cut:]]
    [b] = cmp.compare(altered, cfg)
    assert a.year == b.year == 2023 and a.chosen == b.chosen
    s = cmp.summarize([a])
    assert set(s) == {"règle", "IA réglée", "IA fixe"} and s["règle"]["ci"] is None
    assert len(a.results["règle"]["returns"]) == 1500


def test_le_modele_donne_le_meme_avis_a_travers_le_cerveau_distant(trained):
    import threading

    from winner_trading.brain.client import RemoteAdvisor
    from winner_trading.brain.server import BrainServer

    cs, _, _, model, ref = trained
    m = AmplitudeModel(model.booster, model.columns, model.horizon, model.trained_until,
                       Policy(float(np.quantile(ref, 0.5)), float(np.quantile(ref, 0.8))))  # fmt: skip
    server = BrainServer(("127.0.0.1", 0), m, "s" * 40)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        remote = RemoteAdvisor(f"http://127.0.0.1:{server.server_address[1]}", "s" * 40, timeout=30)
        windows = [cs[i - 255 : i] for i in range(4100, 4124)]
        local = [m.advise(w) for w in windows]
        assert [remote.advise(w) for w in windows] == local
        assert len({(a.factor, a.block) for a in local}) > 1  # le test compare bien des avis différents
    finally:
        server.shutdown()
        server.server_close()
