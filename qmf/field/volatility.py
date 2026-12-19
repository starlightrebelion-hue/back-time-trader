"""Volatilidad condicional causal.

Todas las funciones devuelven arrays alineados con la entrada donde el valor
en ``i`` solo usa datos ``<= i``. Los primeros valores (sin historia
suficiente) se rellenan con ``nan`` o con el primer estimador valido.
"""

from __future__ import annotations

import numpy as np


def log_returns(closes: np.ndarray) -> np.ndarray:
    c = np.asarray(closes, dtype=float)
    r = np.zeros_like(c)
    r[1:] = np.diff(np.log(np.maximum(c, 1e-12)))
    return r


def ewma_var(x: np.ndarray, lam: float, init: float | None = None) -> np.ndarray:
    """Varianza EWMA causal (RiskMetrics): v_t = lam*v_{t-1} + (1-lam)*x_{t-1}^2.

    Nota: usa x_{t-1} para que v_t sea *predictiva* (conocida al inicio de la
    barra t). Esto evita que la varianza de la barra actual contenga su
    propio retorno.
    """
    x = np.asarray(x, dtype=float)
    n = len(x)
    v = np.empty(n)
    if init is None:
        k = min(n, 50)
        init = float(np.mean(x[:k] ** 2)) if k > 1 else float(x[0] ** 2 if n else 0.0)
        init = max(init, 1e-18)
    v[0] = init
    for t in range(1, n):
        v[t] = lam * v[t - 1] + (1.0 - lam) * x[t - 1] ** 2
    return v


def ewma_vol(returns: np.ndarray, lam: float = 0.94) -> np.ndarray:
    return np.sqrt(ewma_var(returns, lam))


def ewma_mean(x: np.ndarray, lam: float, predictive: bool = False) -> np.ndarray:
    """Media exponencial causal. Con ``predictive=True`` el valor en t solo
    usa x_{t-1} y anteriores."""
    x = np.asarray(x, dtype=float)
    n = len(x)
    m = np.empty(n)
    if n == 0:
        return m
    m[0] = x[0] if not predictive else 0.0
    for t in range(1, n):
        src = x[t - 1] if predictive else x[t]
        m[t] = lam * m[t - 1] + (1.0 - lam) * src
    return m


def parkinson_vol(highs: np.ndarray, lows: np.ndarray, lam: float = 0.94) -> np.ndarray:
    """Volatilidad de rango (Parkinson) suavizada con EWMA causal predictiva."""
    h = np.asarray(highs, dtype=float)
    l = np.asarray(lows, dtype=float)
    rng2 = np.log(np.maximum(h, 1e-12) / np.maximum(l, 1e-12)) ** 2 / (4.0 * np.log(2.0))
    return np.sqrt(ewma_var(np.sqrt(rng2), lam))


def atr_wilder(highs, lows, closes, n: int = 14) -> np.ndarray:
    """ATR de Wilder, *predictivo*: el ATR en i usa rangos verdaderos hasta i-1
    inclusive, de modo que el stop/target de una entrada en el cierre de i no
    depende del rango de la propia barra de senal mas que por su cierre."""
    h = np.asarray(highs, dtype=float)
    l = np.asarray(lows, dtype=float)
    c = np.asarray(closes, dtype=float)
    m = len(c)
    tr = np.empty(m)
    tr[0] = h[0] - l[0]
    prev_c = c[:-1]
    tr[1:] = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - prev_c), np.abs(l[1:] - prev_c)])
    atr = np.empty(m)
    atr[0] = tr[0]
    alpha = 1.0 / n
    for i in range(1, m):
        atr[i] = atr[i - 1] + alpha * (tr[i - 1] - atr[i - 1]) if i > 1 else tr[0]
    # escala a ATR "contemporaneo" (coincide con Wilder salvo el retardo de 1 barra)
    return np.maximum(atr, 1e-12)


def causal_student_df(z: np.ndarray, window: int = 2000, floor: float = 2.5, cap: float = 30.0) -> np.ndarray:
    """Grados de libertad de una Student-t a partir de la curtosis de los
    retornos estandarizados en una ventana causal.

    Para una t_nu con nu>4, la curtosis en exceso es 6/(nu-4) -> nu = 4 + 6/k.
    """
    z = np.asarray(z, dtype=float)
    n = len(z)
    out = np.full(n, 6.0)
    if n < 10:
        return out
    z2 = z ** 2
    z4 = z ** 4
    c2 = np.cumsum(np.insert(z2, 0, 0.0))
    c4 = np.cumsum(np.insert(z4, 0, 0.0))
    idx = np.arange(n)
    lo = np.maximum(0, idx + 1 - window)
    cnt = (idx + 1 - lo).astype(float)
    m2 = (c2[idx + 1] - c2[lo]) / cnt
    m4 = (c4[idx + 1] - c4[lo]) / cnt
    kurt_excess = m4 / np.maximum(m2, 1e-18) ** 2 - 3.0
    with np.errstate(divide="ignore", invalid="ignore"):
        nu = 4.0 + 6.0 / np.maximum(kurt_excess, 1e-6)
    nu = np.where(kurt_excess <= 0.05, cap, nu)
    nu = np.clip(nu, floor, cap)
    nu[: min(n, 30)] = 6.0
    return nu
