"""Desfase entre componentes, coherencia y precedencia temporal.

Se comparan las fases causales (ecHT) de dos variables, tipicamente la
presion de flujo (Pi) y la velocidad del precio (retorno suavizado):

* ``phase_difference``: dphi = wrap(phi_flow - phi_price). Si el flujo va
  adelantado en el ciclo, dphi in (0, pi).
* ``phase_locking``: PLV causal = |EWMA(exp(i dphi))|, mide si la relacion de
  fase es estable (coherencia) o solo ruido.
* ``lead_signal``: sin(dphi) * PLV: positivo cuando el flujo precede al precio
  de forma coherente. Es la variable que entra al modelo de deriva.
* ``lead_lag_xcorr``: retardo (en barras) que maximiza la correlacion cruzada
  en una ventana causal; es el estimador directo de "cuanto antes" se mueve
  una variable respecto de la otra.
"""

from __future__ import annotations

import numpy as np


def wrap_phase(d: np.ndarray) -> np.ndarray:
    return (d + np.pi) % (2 * np.pi) - np.pi


def phase_difference(phi_a: np.ndarray, phi_b: np.ndarray) -> np.ndarray:
    return wrap_phase(np.asarray(phi_a) - np.asarray(phi_b))


def phase_locking(dphi: np.ndarray, lam: float = 0.95) -> np.ndarray:
    """PLV causal con olvido exponencial. ``nan`` donde la fase no esta definida."""
    d = np.asarray(dphi, dtype=float)
    n = len(d)
    out = np.full(n, np.nan)
    acc = 0.0 + 0.0j
    started = False
    for t in range(n):
        if np.isnan(d[t]):
            continue
        z = np.exp(1j * d[t])
        acc = z if not started else lam * acc + (1 - lam) * z
        started = True
        out[t] = abs(acc)
    return out


def lead_signal(dphi: np.ndarray, plv: np.ndarray) -> np.ndarray:
    d = np.asarray(dphi, dtype=float)
    p = np.asarray(plv, dtype=float)
    out = np.sin(d) * p
    return np.where(np.isnan(out), 0.0, out)


def lead_lag_xcorr(a: np.ndarray, b: np.ndarray, window: int = 256, max_lag: int = 12):
    """Para cada barra t, el retardo k in [0, max_lag] que maximiza
    corr(a_{s-k}, b_s) sobre s in ventana causal, y la correlacion asociada.

    k > 0 significa que ``a`` precede a ``b`` en k barras. Implementado con
    sumas acumuladas para ser O(n * max_lag).
    """
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    n = len(a)
    best_lag = np.zeros(n, dtype=int)
    best_corr = np.zeros(n)
    if n < window + max_lag + 2:
        return best_lag, best_corr

    def csum(x):
        return np.cumsum(np.insert(x, 0, 0.0))

    cb = csum(b)
    cb2 = csum(b * b)
    corrs = np.full((max_lag + 1, n), -np.inf)
    idx = np.arange(window + max_lag, n)
    lo = idx - window + 1
    for k in range(max_lag + 1):
        ak = np.zeros(n)
        ak[k:] = a[: n - k]                     # a desplazada k barras
        ca = csum(ak)
        ca2 = csum(ak * ak)
        cab = csum(ak * b)
        W = float(window)
        sa = ca[idx + 1] - ca[lo]
        sb = cb[idx + 1] - cb[lo]
        saa = ca2[idx + 1] - ca2[lo]
        sbb = cb2[idx + 1] - cb2[lo]
        sab = cab[idx + 1] - cab[lo]
        cov = sab / W - (sa / W) * (sb / W)
        va = saa / W - (sa / W) ** 2
        vb = sbb / W - (sb / W) ** 2
        corrs[k, idx] = cov / np.sqrt(np.maximum(va * vb, 1e-24))
    best_lag[idx] = np.argmax(corrs[:, idx], axis=0)
    best_corr[idx] = corrs[best_lag[idx], idx]
    return best_lag, best_corr
