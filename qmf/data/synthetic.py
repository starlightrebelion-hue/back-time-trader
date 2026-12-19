"""Generador sintetico de barras M5 con regimenes, saltos y flujo que
*precede* al precio. Sirve para tests, para el arnes local y para verificar
que el motor detecta estructura cuando existe (y no la inventa cuando no).

Modelo:
  * cadena de Markov de 3 regimenes (tendencia, lateral, estres) con
    volatilidades y persistencia distintas,
  * en tendencia, deriva con signo que cambia por bloques,
  * saltos de Poisson en estres,
  * un "flujo latente" f_t autorregresivo cuyo valor adelanta al retorno
    ``lead`` barras: r_t = ... + gamma * f_{t-lead}; el tick volume y la
    posicion del cierre en la barra reflejan f_t. Con gamma=0 el flujo no
    tiene valor predictivo (control).

Nota de validacion (diagnostico de calibracion): la construccion de
``high``/``low`` a partir de ``clv`` introduce una asimetria de mechas
ligada al retorno realizado de la propia barra (mecha opuesta al cierre
mas larga), pensada para simular "cacerias de stop". Es util para que el
arnes no sea ingenuo, pero puede sesgar la comparacion con la formula
analitica de barreras (gaussiana) mas de lo que ocurriria con datos reales
de mercado: no se debe tomar la calibracion exacta medida sobre estos
datos como representativa de datos reales de MT5.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd


def synthetic_bars(n: int = 20000, seed: int = 0, start: str = "2024-01-02 00:00", price0: float = 5000.0,
                   gamma: float = 0.35, lead: int = 2, sigma_base: float = 2.5e-4, minutes: int = 5):
    rng = np.random.default_rng(seed)
    # regimenes
    P = np.array([[0.985, 0.012, 0.003],
                  [0.015, 0.980, 0.005],
                  [0.020, 0.030, 0.950]])
    vol_mult = np.array([1.0, 0.7, 2.2])
    reg = np.zeros(n, dtype=int)
    for t in range(1, n):
        reg[t] = rng.choice(3, p=P[reg[t - 1]])
    # deriva por bloques en tendencia
    drift_sign = np.sign(rng.standard_normal(n // 300 + 1))
    drift = np.repeat(drift_sign, 300)[:n] * 0.15 * sigma_base * (reg == 0)
    # flujo latente AR(1)
    f = np.zeros(n)
    for t in range(1, n):
        f[t] = 0.85 * f[t - 1] + rng.standard_normal() * np.sqrt(1 - 0.85 ** 2)
    f_lag = np.roll(f, lead)
    f_lag[:lead] = 0.0
    eps = rng.standard_t(5, size=n) * np.sqrt(3 / 5)
    jumps = (rng.random(n) < 0.03 * (reg == 2)) * rng.normal(0, 6 * sigma_base, size=n)
    sig = sigma_base * vol_mult[reg]
    r = drift + sig * (np.sqrt(1 - gamma ** 2) * eps + gamma * f_lag) + jumps
    logp = np.log(price0) + np.cumsum(r)
    close = np.exp(logp)
    open_ = np.roll(close, 1)
    open_[0] = price0
    # rango intrabarra y posicion del cierre coherente con el flujo actual
    rng_ = np.abs(rng.standard_normal(n)) * sig * close * 1.2 + np.abs(close - open_) * 0.2
    clv = np.tanh(0.8 * f + 0.5 * r / np.maximum(sig, 1e-12))
    high = np.maximum(open_, close) + rng_ * (1 - clv) / 2
    low = np.minimum(open_, close) - rng_ * (1 + clv) / 2
    vol = np.round(200 * vol_mult[reg] * np.exp(0.3 * rng.standard_normal(n)) * (1 + 0.5 * np.abs(f))).astype(int)
    times = pd.date_range(start, periods=n, freq=f"{minutes}min")
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                       "tick_volume": vol, "real_volume": 0, "spread": 5, "regime": reg, "flow": f},
                      index=times)
    df.index.name = "time"
    return df


def feed_from_dataframe(df: pd.DataFrame):
    """Objeto ``feed`` minimo compatible con la estrategia (closes/highs/lows/
    opens/volumes/times como arrays)."""
    return SimpleNamespace(
        opens=df["open"].to_numpy(float), highs=df["high"].to_numpy(float), lows=df["low"].to_numpy(float),
        closes=df["close"].to_numpy(float), volumes=df["tick_volume"].to_numpy(float),
        times=df.index.to_numpy(), spreads=df["spread"].to_numpy(float) if "spread" in df else None,
    )
