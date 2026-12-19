"""Invarianza por prefijo: construir la estrategia sobre el feed completo o
sobre un prefijo del mismo feed debe dar arrays precalculados identicos hasta
el punto de corte. Es la prueba central contra look-ahead en todo el
pipeline (field -> liquidity -> phase -> drift -> decision)."""

from types import SimpleNamespace

import numpy as np

from qmf.data.synthetic import synthetic_bars, feed_from_dataframe
from qmf.strategy_loader import load_qmf_field

qmf_field = load_qmf_field()


def _feed(n=1500, seed=3):
    return feed_from_dataframe(synthetic_bars(n=n, seed=seed))


def _slice_feed(feed, k):
    return SimpleNamespace(
        opens=feed.opens[:k], highs=feed.highs[:k], lows=feed.lows[:k],
        closes=feed.closes[:k], volumes=feed.volumes[:k],
    )


def test_precompute_prefix_invariance():
    qmf_field._CACHE.clear()
    full_feed = _feed()
    k = 900
    prefix = _slice_feed(full_feed, k)

    strat_full = qmf_field.build_qmf_field(full_feed, {})
    strat_pref = qmf_field.build_qmf_field(prefix, {})

    for stage in ("_field", "_liquidity", "_phase", "_drift", "_decision"):
        full_out = strat_full.params[stage]
        pref_out = strat_pref.params[stage]
        for key, pref_val in pref_out.items():
            a = np.asarray(full_out[key])[:k]
            b = np.asarray(pref_val)
            assert np.allclose(a, b, atol=1e-8, equal_nan=True), f"{stage}.{key} difiere (look-ahead?)"


def test_precompute_prefix_invariance_disables_regimes_too():
    qmf_field._CACHE.clear()
    full_feed = _feed(seed=5)
    k = 1000
    prefix = _slice_feed(full_feed, k)
    params = {"regimes_on": False}

    strat_full = qmf_field.build_qmf_field(full_feed, params)
    strat_pref = qmf_field.build_qmf_field(prefix, params)

    full_dec = strat_full.params["_decision"]
    pref_dec = strat_pref.params["_decision"]
    for key, pref_val in pref_dec.items():
        a = np.asarray(full_dec[key])[:k]
        b = np.asarray(pref_val)
        assert np.allclose(a, b, atol=1e-8, equal_nan=True), f"_decision.{key} difiere con regimes_on=False"
