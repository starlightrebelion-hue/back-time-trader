"""Presion de flujo de ordenes a partir de barras M5 (o de ticks agregados).

Sin libro de ordenes (caso CFD en MT5) no existe OFI al estilo
Cont-Kukanov-Stoikov. Se usan dos proxies con respaldo empirico:

* **BVC** (Bulk Volume Classification, Easley, Lopez de Prado & O'Hara 2012):
  la fraccion compradora del volumen de la barra es Phi(dP / sigma_dP), con
  Phi la normal estandar. OFI_bar = V (2 Phi(z) - 1).
* **CLV** (close location value) cuando no hay volumen: la posicion del
  cierre dentro del rango, ponderada por rango/ATR.

La presion normalizada es Pi_t = OFI_t / (D_t + eps), con D_t un proxy de
profundidad: volumen que historicamente hace falta para mover el precio un
ATR (mediana causal de V / |dP|). Cuando el flujo externo por barra
proviene de ticks (``qmf.data.ticks_to_bars``) se usa directamente.
"""

from __future__ import annotations

import numpy as np
from scipy import stats

from qmf.field.volatility import ewma_mean, ewma_var


def causal_zscore(x: np.ndarray, lam: float = 0.995, floor: float = 1e-12) -> np.ndarray:
    """z-score con media y varianza EWMA *predictivas* (sin mirar la barra actual)."""
    x = np.asarray(x, dtype=float)
    m = ewma_mean(x, lam, predictive=True)
    v = ewma_var(x - m, lam)
    return (x - m) / np.sqrt(np.maximum(v, floor))


def bvc_order_flow(opens, closes, highs, lows, volume, atr, lam_sigma: float = 0.97) -> np.ndarray:
    """Flujo neto por barra (positivo = presion compradora) en unidades de volumen.

    Si ``volume`` es nulo en todas las barras, se usa el CLV ponderado por el
    rango relativo al ATR como medida sin unidades.
    """
    o = np.asarray(opens, dtype=float)
    c = np.asarray(closes, dtype=float)
    h = np.asarray(highs, dtype=float)
    l = np.asarray(lows, dtype=float)
    v = np.asarray(volume, dtype=float)
    dp = c - o
    sig_dp = np.sqrt(ewma_var(dp, lam_sigma))
    z = dp / np.maximum(sig_dp, 1e-12)
    frac_buy = stats.norm.cdf(z)
    if np.all(v <= 0):
        rng = np.maximum(h - l, 1e-12)
        clv = ((c - l) - (h - c)) / rng
        return clv * rng / np.maximum(np.asarray(atr, dtype=float), 1e-12)
    return v * (2.0 * frac_buy - 1.0)


def depth_proxy(volume, closes, atr, window: int = 144) -> np.ndarray:
    """Profundidad proxy: mediana causal (ventana) de V / (|dP|/ATR + eps).

    Interpreta cuanto volumen absorbe el mercado por ATR de desplazamiento.
    """
    v = np.asarray(volume, dtype=float)
    c = np.asarray(closes, dtype=float)
    a = np.maximum(np.asarray(atr, dtype=float), 1e-12)
    n = len(c)
    dp = np.zeros(n)
    dp[1:] = np.abs(np.diff(c)) / a[1:]
    ratio = v / (dp + 0.05)
    out = np.empty(n)
    # mediana movil causal; O(n*window) con numpy sobre ventanas deslizantes
    from numpy.lib.stride_tricks import sliding_window_view

    if n <= window:
        for i in range(n):
            out[i] = np.median(ratio[: i + 1])
        return np.maximum(out, 1e-9)
    head = np.array([np.median(ratio[: i + 1]) for i in range(window - 1)])
    sw = sliding_window_view(ratio, window)
    out[: window - 1] = head
    out[window - 1:] = np.median(sw, axis=1)
    return np.maximum(out, 1e-9)


def pressure(ofi, depth, smooth_lam: float = 0.8) -> np.ndarray:
    """Pi_t = EWMA(OFI)_t / (D_t + eps); devuelve el z-score causal."""
    ofi_s = ewma_mean(np.asarray(ofi, dtype=float), smooth_lam, predictive=False)
    pi = ofi_s / (np.asarray(depth, dtype=float) + 1e-9)
    return causal_zscore(pi)
