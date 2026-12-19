"""Esperanza matematica, tamano y eleccion de direccion.

    EV (en unidades R) = P_TP * RR - P_SL - C + P_0 * R_0

* ``RR``  = distancia al objetivo / distancia al stop.
* ``C``   = costos en unidades R (spread + comision + slippage / distancia al stop).
* ``R_0`` = resultado esperado (en R) de las operaciones que vencen por tiempo
  sin tocar barreras. Por defecto se usa la media de la densidad terminal
  truncada al corredor (puede fijarse a 0 para ser conservador).
"""

from __future__ import annotations

import numpy as np


def expected_value_r(p_tp, p_sl, p_none, rr, cost_r=0.0, r_none=0.0):
    p_tp = np.asarray(p_tp, dtype=float)
    p_sl = np.asarray(p_sl, dtype=float)
    p_none = np.asarray(p_none, dtype=float)
    return p_tp * np.asarray(rr, dtype=float) - p_sl - np.asarray(cost_r, dtype=float) + p_none * np.asarray(r_none, dtype=float)


def kelly_fraction(p_tp, p_sl, rr, fraction: float = 0.25, cap: float = 0.02):
    """Fraccion de Kelly (binaria TP/SL, ignorando timeouts) escalada y acotada.

    f* = (p b - q) / b con b = RR, p = P_TP/(P_TP+P_SL), q = 1-p.
    """
    p_tp = np.asarray(p_tp, dtype=float)
    p_sl = np.asarray(p_sl, dtype=float)
    tot = np.maximum(p_tp + p_sl, 1e-12)
    p = p_tp / tot
    b = np.maximum(np.asarray(rr, dtype=float), 1e-9)
    f = (p * b - (1 - p)) / b
    return np.clip(f * fraction, 0.0, cap)


def choose_direction(ev_long, ev_short, min_ev: float, allow_short: bool = True):
    """Devuelve +1 (largo), -1 (corto) o 0 (nada) por barra."""
    ev_long = np.asarray(ev_long, dtype=float)
    ev_short = np.asarray(ev_short, dtype=float)
    if not allow_short:
        ev_short = np.full_like(ev_short, -np.inf)
    best = np.where(ev_long >= ev_short, 1, -1)
    best_ev = np.maximum(ev_long, ev_short)
    return np.where(best_ev >= min_ev, best, 0)
