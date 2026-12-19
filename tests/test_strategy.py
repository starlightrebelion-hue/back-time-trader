from types import SimpleNamespace

from qmf.data.synthetic import synthetic_bars, feed_from_dataframe
from qmf.strategy_loader import load_qmf_field
from tools.local_harness import run_backtest, summarize

qmf_field = load_qmf_field()


def _feed(n=1200, seed=11):
    return feed_from_dataframe(synthetic_bars(n=n, seed=seed))


def test_build_returns_well_formed_strategy():
    feed = _feed()
    strat = qmf_field.build_qmf_field(feed, {})
    assert strat.name == "qmf_field"
    n = len(feed.closes)
    for key in ("p_tp_long", "p_sl_long", "p_none_long", "direction", "size"):
        assert len(strat.params["_decision"][key]) == n


def test_entry_signal_runs_over_full_feed():
    # min_ev_r/cost_r permisivos: el objetivo es ejercitar entry_signal en
    # todo el feed, no medir si el filtro de EV dispara con los defaults
    # (eso depende del mercado, ver test_build_returns_well_formed_strategy).
    feed = _feed()
    strat = qmf_field.build_qmf_field(feed, {"min_ev_r": -1.0, "cost_r": 0.0})
    n = len(feed.closes)
    signals = 0
    for i in range(300, n):
        visible = SimpleNamespace(
            opens=feed.opens[: i + 1], highs=feed.highs[: i + 1], lows=feed.lows[: i + 1],
            closes=feed.closes[: i + 1], volumes=feed.volumes[: i + 1],
        )
        if not all(f(visible, strat.params) for f in strat.filters):
            continue
        sig = strat.entry_signal(visible, strat.params)
        if sig is not None:
            signals += 1
            assert sig.sl_px != sig.tp_px
    assert signals > 0


def test_stage_cache_reused_across_decision_only_param_change():
    feed = _feed()
    qmf_field._CACHE.clear()
    strat1 = qmf_field.build_qmf_field(feed, {"min_ev_r": 0.05})
    field1 = strat1.params["_field"]
    strat2 = qmf_field.build_qmf_field(feed, {"min_ev_r": 0.5})
    field2 = strat2.params["_field"]
    assert field1 is field2


def test_local_harness_produces_valid_trades():
    feed = _feed(n=2500, seed=21)
    strat = qmf_field.build_qmf_field(feed, {"min_ev_r": 0.0})
    trades = run_backtest(feed, strat, cost_r=0.05)
    summary = summarize(trades)
    assert isinstance(summary, dict)
    if summary["n"] > 0:
        assert 0.0 <= summary["p_tp"] <= 1.0
        assert 0.0 <= summary["p_sl"] <= 1.0
        assert 0.0 <= summary["p_timeout"] <= 1.0
