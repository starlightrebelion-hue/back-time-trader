"""Arnes local de backtest (sin el framework real): simula apertura/cierre de
ordenes sobre un feed usando una ``StrategyDefinition``, para validar la
estrategia fuera de PYEABridge/Thinker.

Replica solo lo imprescindible de un motor de ordenes:

* fill en el **open de la barra siguiente** a la barra de senal,
* chequeo de TP/SL intrabarra, **incluyendo la propia barra de fill**
  (ver nota en :func:`run_backtest`: una version anterior arrancaba el
  chequeo recien en la barra siguiente al fill y subestimaba los toques
  tempranos),
* ambiguedad TP/SL en la misma barra resuelta a favor del SL (peor caso),
* salida por tiempo (``horizon``) o por ``exit_signal``,
* costo fijo en unidades R.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import List, Optional

import numpy as np


@dataclass
class _Position:
    is_long: bool
    entry_px: float
    sl_px: float
    tp_px: float
    entry_bar: int
    horizon: int


@dataclass
class Trade:
    is_long: bool
    entry_bar: int
    exit_bar: int
    entry_px: float
    exit_px: float
    outcome: str  # "tp" | "sl" | "timeout" | "exit_signal"
    r_multiple: float


class _StateView:
    def __init__(self, is_long: bool):
        self.is_long = is_long
        self.long = is_long


def _prefix(feed, k: int):
    return SimpleNamespace(
        opens=feed.opens[:k], highs=feed.highs[:k], lows=feed.lows[:k], closes=feed.closes[:k],
        volumes=feed.volumes[:k],
        times=feed.times[:k] if getattr(feed, "times", None) is not None else None,
    )


def _check_barrier(feed, pos: _Position, start_bar: int, end_bar: int):
    """Chequea TP/SL en las barras ``[start_bar, end_bar]`` (inclusive).
    Si ambas barreras caen en la misma barra se asume que el SL se toca
    primero (peor caso, para no sobreestimar el resultado)."""
    for b in range(start_bar, end_bar + 1):
        hi = float(feed.highs[b])
        lo = float(feed.lows[b])
        if pos.is_long:
            hit_sl = lo <= pos.sl_px
            hit_tp = hi >= pos.tp_px
        else:
            hit_sl = hi >= pos.sl_px
            hit_tp = lo <= pos.tp_px
        if hit_sl:
            return "sl", b
        if hit_tp:
            return "tp", b
    return None, end_bar


def _close(pos: _Position, exit_bar: int, outcome: str, feed, cost_r: float, exit_px: Optional[float] = None) -> Trade:
    stop_dist = abs(pos.entry_px - pos.sl_px)
    target_dist = abs(pos.tp_px - pos.entry_px)
    if outcome == "sl":
        exit_px = pos.sl_px
        r = -1.0
    elif outcome == "tp":
        exit_px = pos.tp_px
        r = target_dist / max(stop_dist, 1e-12)
    else:
        exit_px = exit_px if exit_px is not None else float(feed.closes[exit_bar])
        raw = (exit_px - pos.entry_px) if pos.is_long else (pos.entry_px - exit_px)
        r = raw / max(stop_dist, 1e-12)
    r -= cost_r
    return Trade(pos.is_long, pos.entry_bar, exit_bar, pos.entry_px, exit_px, outcome, r)


def run_backtest(feed, strategy, cost_r: float = 0.0) -> List[Trade]:
    n = len(feed.closes)
    trades: List[Trade] = []
    pos: Optional[_Position] = None
    i = 0
    while i < n - 1:
        if pos is None:
            visible = _prefix(feed, i + 1)
            ok = all(f(visible, strategy.params) for f in strategy.filters)
            entry = strategy.entry_signal(visible, strategy.params) if ok else None
            if entry is not None:
                fill_bar = i + 1
                fill_px = float(feed.opens[fill_bar])
                pos = _Position(entry.is_long, fill_px, entry.sl_px, entry.tp_px, fill_bar,
                                int(strategy.params.get("horizon", 24)))
                hit, hit_bar = _check_barrier(feed, pos, fill_bar, fill_bar)
                if hit is not None:
                    trades.append(_close(pos, hit_bar, hit, feed, cost_r))
                    pos = None
                    i = hit_bar
                    continue
            i += 1
            continue

        j = i + 1
        hit, hit_bar = _check_barrier(feed, pos, j, j)
        if hit is not None:
            trades.append(_close(pos, hit_bar, hit, feed, cost_r))
            pos = None
            i = hit_bar
            continue

        visible = _prefix(feed, j + 1)
        state = _StateView(pos.is_long)
        if strategy.exit_signal is not None and strategy.exit_signal(visible, state, strategy.params):
            trades.append(_close(pos, j, "exit_signal", feed, cost_r, exit_px=float(feed.closes[j])))
            pos = None
            i = j
            continue

        if j - pos.entry_bar >= pos.horizon:
            trades.append(_close(pos, j, "timeout", feed, cost_r, exit_px=float(feed.closes[j])))
            pos = None
            i = j
            continue

        i = j
    return trades


def summarize(trades: List[Trade]) -> dict:
    n = len(trades)
    if n == 0:
        return {"n": 0}
    r = np.array([t.r_multiple for t in trades])
    outcomes = np.array([t.outcome for t in trades])
    return {
        "n": n,
        "win_rate": float((r > 0).mean()),
        "avg_r": float(r.mean()),
        "sum_r": float(r.sum()),
        "p_tp": float((outcomes == "tp").mean()),
        "p_sl": float((outcomes == "sl").mean()),
        "p_timeout": float((outcomes == "timeout").mean()),
        "p_exit_signal": float((outcomes == "exit_signal").mean()),
    }
