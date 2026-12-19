"""Densidad condicional del retorno a horizonte h.

    p(r_{t+h} | F_t) = sum_k w_k * StudentT(r; mu_k, s_k, nu)

Mezcla de Student-t por regimen: cada regimen aporta su deriva (mu_k) y su
escala (s_k = sigma_k * sqrt(h), con sigma_k la volatilidad del regimen).
La contribucion de saltos se incorpora aumentando la varianza
(s^2 += lambda*h*J^2) y, opcionalmente, con asimetria via la deriva.

La "funcion de onda" del diseno, psi = sqrt(p) * exp(i*phi), tiene aqui su
amplitud; la fase phi proviene del modulo QMF-03 (no puede recuperarse de la
densidad sola).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass
class StudentTMixture:
    weights: np.ndarray   # (K,)
    locs: np.ndarray      # (K,)
    scales: np.ndarray    # (K,)
    df: float

    def __post_init__(self):
        self.weights = np.asarray(self.weights, dtype=float)
        self.weights = self.weights / self.weights.sum()
        self.locs = np.asarray(self.locs, dtype=float)
        self.scales = np.maximum(np.asarray(self.scales, dtype=float), 1e-12)

    def pdf(self, x):
        x = np.asarray(x, dtype=float)[..., None]
        return (self.weights * stats.t.pdf(x, self.df, loc=self.locs, scale=self.scales)).sum(-1)

    def cdf(self, x):
        x = np.asarray(x, dtype=float)[..., None]
        return (self.weights * stats.t.cdf(x, self.df, loc=self.locs, scale=self.scales)).sum(-1)

    def prob_above(self, x):
        return 1.0 - self.cdf(x)

    def prob_below(self, x):
        return self.cdf(x)

    def prob_between(self, lo, hi):
        return self.cdf(hi) - self.cdf(lo)

    def mean(self) -> float:
        return float((self.weights * self.locs).sum())

    def quantile(self, q, tol: float = 1e-10) -> float:
        """Cuantil por biseccion (la mezcla no tiene inversa cerrada)."""
        lo = float(np.min(self.locs - 50 * self.scales))
        hi = float(np.max(self.locs + 50 * self.scales))
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if self.cdf(mid) < q:
                lo = mid
            else:
                hi = mid
            if hi - lo < tol:
                break
        return 0.5 * (lo + hi)

    def amplitude(self, x):
        """|psi| = sqrt(p)."""
        return np.sqrt(self.pdf(x))

    def on_grid(self, grid):
        """Densidad discretizada y normalizada sobre una grilla (para QMF-04)."""
        p = self.pdf(grid)
        p = np.maximum(p, 0.0)
        s = p.sum()
        return p / s if s > 0 else np.full_like(p, 1.0 / len(p))


def regime_mixture(
    regime_probs: np.ndarray,
    sigma_bar: float,
    drift_sigma_units: float,
    horizon: int,
    df: float,
    jump_lambda: float = 0.0,
    jump_scale: float = 0.0,
    regime_vol_mult=(1.0, 0.8, 1.8),
    regime_drift_mult=(1.0, 0.3, 0.6),
) -> StudentTMixture:
    """Construye la mezcla para una barra dada.

    * ``sigma_bar``: volatilidad por barra (log-retorno).
    * ``drift_sigma_units``: deriva esperada por barra en unidades de sigma.
    * ``regime_vol_mult`` / ``regime_drift_mult``: como cada regimen escala
      la volatilidad y la deriva (tendencia, lateral, estres).
    """
    w = np.asarray(regime_probs, dtype=float)
    K = len(w)
    vm = np.asarray(regime_vol_mult[:K], dtype=float)
    dm = np.asarray(regime_drift_mult[:K], dtype=float)
    sig_k = sigma_bar * vm
    mu_k = drift_sigma_units * sigma_bar * dm * horizon
    var_k = sig_k ** 2 * horizon + jump_lambda * horizon * jump_scale ** 2
    # la varianza de una t es s^2 nu/(nu-2): ajustamos s para que la varianza coincida
    adj = np.sqrt((df - 2.0) / df) if df > 2.0 else 1.0
    s_k = np.sqrt(var_k) * adj
    return StudentTMixture(w, mu_k, s_k, df)
