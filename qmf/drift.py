"""Deriva condicional causal.

    mu_t = beta_1 M_t + beta_2 Pi_t - beta_3 dU/dx_t + beta_4 Lead_t     (en sigmas/barra)

Dos modos:

* ``"fixed"``: los beta son parametros publicos de la estrategia (el grid del
  WFO puede barrerlos).
* ``"rls"``: minimos cuadrados recursivos con olvido exponencial. En la barra
  t la regresion solo usa pares (x_s, y_s) con y_s = retorno normalizado entre
  s y s+h y s+h <= t, es decir, el objetivo ya es observable. Es la version
  online, sin look-ahead, de "estimar los beta con datos". Los beta
  aprendidos se contraen hacia los beta fijos (prior ridge).

Capa de calibracion causal (``calibrate=True``): se mantiene la regresion
online de la realidad sobre la prediccion,
``g_t = EWMA(y_hat_s y_s) / EWMA(y_hat_s^2)`` acotada a [0, 1], y la deriva
emitida es ``g_t * y_hat_t``. Si las predicciones no han tenido poder
predictivo reciente, la deriva se contrae hacia cero y la estrategia deja
de operar (antidoto contra la "maldicion del ganador" al elegir el lado de
mayor EV).
"""

from __future__ import annotations

import numpy as np


def forward_return_sigma(closes: np.ndarray, sigma: np.ndarray, h: int) -> np.ndarray:
    """y_s = (log C_{s+h} - log C_s) / (sigma_s sqrt(h)); nan en las ultimas h barras."""
    c = np.log(np.maximum(np.asarray(closes, dtype=float), 1e-12))
    s = np.asarray(sigma, dtype=float)
    n = len(c)
    y = np.full(n, np.nan)
    if n > h:
        y[: n - h] = (c[h:] - c[:-h]) / np.maximum(s[: n - h] * np.sqrt(h), 1e-12)
    return y


def rls_drift(X: np.ndarray, y_fwd: np.ndarray, h: int, beta_prior: np.ndarray,
              forget: float = 0.999, ridge: float = 50.0, clip: float = 3.0,
              calibrate: bool = True, calib_forget: float = 0.998):
    """Deriva por barra (sigmas/barra) con RLS causal retardado ``h`` barras.

    ``X`` (n, k) features ya normalizadas; ``y_fwd`` objetivo a horizonte h
    (en sigmas totales sobre h barras); ``beta_prior`` (k,).

    Devuelve ``(mu_sigma_units, betas, gain)`` con ``betas`` (n, k) y
    ``gain`` (n,) la ganancia de calibracion aplicada (1.0 si
    ``calibrate=False``).
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y_fwd, dtype=float)
    n, k = X.shape
    bp = np.asarray(beta_prior, dtype=float)
    P = np.eye(k) / ridge                 # covarianza inversa inicial (prior ridge)
    beta = bp.copy()
    betas = np.empty((n, k))
    mu = np.empty(n)
    gain_out = np.empty(n)
    raw_pred = np.zeros(n)
    sqrt_h = np.sqrt(h)
    c_xy = 0.0
    c_xx = 1e-9
    for t in range(n):
        s = t - h                          # el objetivo de la barra s ya es observable en t
        if s >= 0 and np.isfinite(y[s]) and np.all(np.isfinite(X[s])):
            xs = X[s]
            Px = P @ xs
            denom = forget + xs @ Px
            gain = Px / denom
            err = y[s] - xs @ beta
            beta = beta + gain * err
            P = (P - np.outer(gain, Px)) / forget
            if calibrate:
                yh = raw_pred[s]
                c_xy = calib_forget * c_xy + (1 - calib_forget) * yh * y[s]
                c_xx = calib_forget * c_xx + (1 - calib_forget) * yh * yh
        betas[t] = beta
        xt = X[t]
        pred = float(xt @ beta) if np.all(np.isfinite(xt)) else 0.0
        raw_pred[t] = pred
        g = float(np.clip(c_xy / max(c_xx, 1e-12), 0.0, 1.0)) if calibrate else 1.0
        gain_out[t] = g
        mu[t] = np.clip(g * pred, -clip, clip) / sqrt_h   # sigmas a horizonte -> sigmas por barra
    return mu, betas, gain_out


def fixed_drift(X: np.ndarray, beta: np.ndarray, h: int, clip: float = 3.0):
    X = np.nan_to_num(np.asarray(X, dtype=float))
    pred = X @ np.asarray(beta, dtype=float)
    return np.clip(pred, -clip, clip) / np.sqrt(h)
