"""Regimenes de mercado con probabilidades *suaves* y causales.

El diseno original proponia un HMM/Markov-switching. Dentro de una
estrategia que se reconstruye en cada ``build`` (y que el MCPT evalua sobre
series permutadas) ajustar un HMM por EM sobre todo el feed introduciria
look-ahead en los parametros de emision. Por eso la version operativa usa un
clasificador de estados *online* con tres estados y transiciones suaves:

    Tendencial : |z_trend| alto (EMA rapida vs lenta en unidades de sigma)
    Lateral    : z_trend bajo y volatilidad relativa normal
    Estres     : ratio de volatilidad corto/largo alto o saltos recientes

Las probabilidades se obtienen con una softmax sobre puntuaciones y se
suavizan con una media exponencial (persistencia de regimen, analogo a la
diagonal dominante de la matriz de transicion de un HMM). Un HMM calibrado
en el segmento IS del WFO puede sustituir este bloque sin tocar el resto.
"""

from __future__ import annotations

import numpy as np

from qmf.field.volatility import ewma_mean

TREND, RANGE, STRESS = 0, 1, 2


def _ema(x: np.ndarray, n: int) -> np.ndarray:
    lam = 1.0 - 2.0 / (n + 1.0)
    return ewma_mean(x, lam, predictive=False)


def soft_regimes(
    closes: np.ndarray,
    vol: np.ndarray,
    jump_flag: np.ndarray,
    fast: int = 12,
    slow: int = 72,
    vol_long: int = 288,
    persistence: float = 0.85,
    temperature: float = 1.0,
) -> np.ndarray:
    """Devuelve matriz (n, 3) con P(tendencia), P(lateral), P(estres).

    * ``vol`` es la volatilidad por barra (desvio tipico de retornos log).
    * ``jump_flag`` es la salida de :func:`lee_mykland_causal`.
    """
    c = np.asarray(closes, dtype=float)
    v = np.asarray(vol, dtype=float)
    n = len(c)
    lc = np.log(np.maximum(c, 1e-12))
    ema_f = _ema(lc, fast)
    ema_s = _ema(lc, slow)
    # pendiente normalizada: distancia entre medias en unidades de sigma * sqrt(slow)
    z_trend = (ema_f - ema_s) / np.maximum(v * np.sqrt(slow / 4.0), 1e-12)

    v_long = _ema(v, vol_long)
    vol_ratio = v / np.maximum(v_long, 1e-12)
    jump_recent = ewma_mean(np.asarray(jump_flag, dtype=float), 0.9, predictive=False)

    s_trend = np.abs(z_trend) - 1.0
    s_stress = 2.0 * (vol_ratio - 1.3) + 6.0 * jump_recent
    s_range = 0.5 - 0.5 * np.abs(z_trend) - 1.0 * (vol_ratio - 1.0)
    scores = np.stack([s_trend, s_range, s_stress], axis=1) / max(temperature, 1e-6)
    scores -= scores.max(axis=1, keepdims=True)
    p = np.exp(scores)
    p /= p.sum(axis=1, keepdims=True)

    out = np.empty_like(p)
    out[0] = p[0]
    for t in range(1, n):
        out[t] = persistence * out[t - 1] + (1 - persistence) * p[t]
    out /= out.sum(axis=1, keepdims=True)
    return out
