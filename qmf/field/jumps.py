"""Deteccion causal de saltos (Lee & Mykland, 2008) e intensidad de saltos.

Estadistico: L_i = r_i / sigma_hat_i, con sigma_hat_i^2 la variacion
bipotencia realizada de las K barras *anteriores* (robusta a saltos):

    sigma_hat_i^2 = (1/(K-2)) * sum_{j=i-K+2}^{i-1} |r_j| |r_{j-1}| / c^2, c = sqrt(2/pi)

Umbral: bajo H0 (sin saltos) el maximo de |L| sobre n observaciones sigue una
Gumbel; se declara salto si (|L_i| - C_n)/S_n > beta*, con
beta* = -ln(-ln(1-alpha)), C_n = sqrt(2 ln n)/c - (ln pi + ln ln n)/(2 c sqrt(2 ln n)),
S_n = 1/(c sqrt(2 ln n)).

El estadistico en i solo usa r_i y retornos anteriores: es causal. La
constante n se fija al tamano de la ventana K (numero de observaciones sobre
las que se controla el error familiar), independiente del futuro.
"""

from __future__ import annotations

import math

import numpy as np

_C = math.sqrt(2.0 / math.pi)


def lee_mykland_causal(returns: np.ndarray, window: int = 96, alpha: float = 0.01):
    """Devuelve ``(flag, L, threshold)``.

    ``alpha <= 0`` desactiva la deteccion (todos ``flag=False``), util para
    ablacion.
    """
    r = np.asarray(returns, dtype=float)
    n = len(r)
    L = np.zeros(n)
    flag = np.zeros(n, dtype=bool)
    if alpha <= 0 or n < window + 2:
        thr = np.inf
        return flag, L, thr

    ar = np.abs(r)
    bp = ar[1:] * ar[:-1]                      # |r_j||r_{j-1}|, indice j-1
    cbp = np.cumsum(np.insert(bp, 0, 0.0))     # cbp[k] = sum bp[:k]
    K = window
    idx = np.arange(K + 1, n)
    # suma de bp para j en [i-K+2, i-1] -> bp indices [i-K+1, i-2]
    hi = idx - 1
    lo = idx - K + 1
    s = cbp[hi] - cbp[lo]
    sig2 = s / ((K - 2) * _C ** 2)
    sig = np.sqrt(np.maximum(sig2, 1e-24))
    L[idx] = r[idx] / sig

    ln_n = math.log(K)
    Cn = math.sqrt(2 * ln_n) / _C - (math.log(math.pi) + math.log(ln_n)) / (2 * _C * math.sqrt(2 * ln_n))
    Sn = 1.0 / (_C * math.sqrt(2 * ln_n))
    beta = -math.log(-math.log(1 - alpha))
    thr = Cn + beta * Sn
    flag[idx] = np.abs(L[idx]) > thr
    return flag, L, thr


def jump_intensity(flag: np.ndarray, returns: np.ndarray, lam: float = 0.99):
    """Intensidad (prob. de salto por barra) y escala de salto, ambas EWMA
    causales *predictivas* (en i usan barras <= i-1).

    Devuelve ``(lambda_t, jump_scale_t)``: ``jump_scale`` es la media EWMA de
    |r| en barras de salto (desvio tipico del tamano del salto, aprox).
    """
    f = np.asarray(flag, dtype=float)
    r = np.abs(np.asarray(returns, dtype=float))
    n = len(f)
    lam_t = np.empty(n)
    js = np.empty(n)
    lam_t[0] = 0.01
    # mientras no se observo ningun salto, la escala es 4x la |r| media causal
    base = max(r[0], 1e-8) if n else 1e-8
    js[0] = 4.0 * base
    seen = False
    for t in range(1, n):
        lam_t[t] = lam * lam_t[t - 1] + (1 - lam) * f[t - 1]
        base = 0.98 * base + 0.02 * r[t - 1]
        if f[t - 1] > 0:
            js[t] = (0.9 * js[t - 1] + 0.1 * r[t - 1]) if seen else r[t - 1]
            seen = True
        else:
            js[t] = js[t - 1] if seen else 4.0 * base
    return np.clip(lam_t, 1e-5, 0.5), np.maximum(js, 1e-8)
