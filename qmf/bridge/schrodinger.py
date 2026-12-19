"""Puente de Schrodinger discreto (tiempo y estado) con saltos.

Formulacion
-----------
Sea una grilla de log-precios ``x_1..x_G`` y un **proceso de referencia**
markoviano con nucleo de transicion ``K(x, y)`` por barra (difusion Student-t
+ saltos, sin deriva: el "mercado neutral"). Dadas la ley inicial ``mu_0``
(delta en el precio actual) y una ley terminal ``mu_H`` en el horizonte (la
densidad predictiva de QMF-01, o un escenario "que pasaria si"), el puente de
Schrodinger es la ley de trayectorias mas cercana en entropia relativa al
proceso de referencia con esas dos marginales.

En tiempo discreto la solucion es un *h-transform de Doob*: existen
potenciales ``phi`` (inicial) y ``psi`` (terminal) tales que

    P^*(x_0..x_H) = phi(x_0) K(x_0,x_1) ... K(x_{H-1},x_H) psi(x_H)

y las transiciones del puente son

    P_t(x, y) = K(x, y) h_{t+1}(y) / h_t(x), h_t = K^{H-t} psi.

``phi`` y ``psi`` se obtienen con iteraciones de Sinkhorn / IPF sobre el
nucleo a H pasos ``K^H``. Este es exactamente el problema de transporte
optimo entropico de Hamdouche, Henry-Labordere & Pham (JMLR 2024/2026) y
De Marco, Pham & Zanni (2026) en version tabular: no requiere redes
neuronales y corre en milisegundos.

Uso en el motor de trading
--------------------------
* ``absorbing_probabilities``: probabilidad de tocar TP antes que SL dentro
  del horizonte *bajo la ley del puente*, es decir, condicionada a que la
  distribucion terminal sea la que predice el campo probabilistico. Se
  obtiene propagando la cadena del puente con estados absorbentes.
* ``sample_paths``: trayectorias para generar y clasificar escenarios
  (continuacion, reversion, consolidacion, ruptura con salto).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np
from scipy import stats


def build_reference_kernel(grid: np.ndarray, sigma: float, df: float = 6.0,
                           jump_lambda: float = 0.0, jump_scale: float = 0.0,
                           drift: float = 0.0) -> np.ndarray:
    """Nucleo de transicion K[i, j] = P(x_j | x_i) por barra.

    Difusion con innovaciones Student-t (escala ``sigma``) mezclada con un
    salto gaussiano de escala ``jump_scale`` con probabilidad ``jump_lambda``.
    Las masas que caen fuera de la grilla se renormalizan por fila
    (equivale a condicionar a permanecer en la grilla; la grilla se elige
    con +-6 sigmas de horizonte para que el efecto sea despreciable).
    """
    g = np.asarray(grid, dtype=float)
    dx = g[1] - g[0]
    diff = g[None, :] - g[:, None] - drift
    scale_t = sigma * (np.sqrt((df - 2.0) / df) if np.isfinite(df) and df > 2 else 1.0)
    if np.isfinite(df):
        dens = stats.t.pdf(diff / scale_t, df) / scale_t
    else:
        dens = stats.norm.pdf(diff / sigma) / sigma
    if jump_lambda > 0 and jump_scale > 0:
        js = np.sqrt(sigma ** 2 + jump_scale ** 2)
        jdens = stats.norm.pdf(diff / js) / js
        dens = (1 - jump_lambda) * dens + jump_lambda * jdens
    K = dens * dx
    row = K.sum(axis=1, keepdims=True)
    K = K / np.maximum(row, 1e-300)
    return K


@dataclass
class SchrodingerBridge:
    grid: np.ndarray
    K: np.ndarray             # nucleo de referencia (G x G)
    horizon: int
    mu0: np.ndarray           # ley inicial (G,)
    muH: np.ndarray           # ley terminal (G,)
    phi: np.ndarray = None
    psi: np.ndarray = None
    h: np.ndarray = None      # (H+1, G): h_t = K^{H-t} psi
    converged: bool = False
    iterations: int = 0

    @classmethod
    def solve(cls, grid, K, horizon: int, mu0, muH, iters: int = 300, tol: float = 1e-10, eps: float = 1e-300):
        grid = np.asarray(grid, dtype=float)
        K = np.asarray(K, dtype=float)
        mu0 = np.asarray(mu0, dtype=float)
        muH = np.asarray(muH, dtype=float)
        mu0 = mu0 / mu0.sum()
        muH = muH / muH.sum()
        KH = np.linalg.matrix_power(K, int(horizon))
        psi = np.ones_like(muH)
        phi = np.ones_like(mu0)
        converged = False
        it = 0
        for it in range(1, iters + 1):
            phi = mu0 / np.maximum(KH @ psi, eps)
            psi_new = muH / np.maximum(KH.T @ phi, eps)
            err = np.max(np.abs(psi_new - psi) * (muH > 0))
            psi = psi_new
            if err < tol:
                converged = True
                break
        H = int(horizon)
        h = np.empty((H + 1, len(grid)))
        h[H] = psi
        for t in range(H - 1, -1, -1):
            h[t] = K @ h[t + 1]
        return cls(grid, K, H, mu0, muH, phi, psi, h, converged, it)

    def transition(self, t: int) -> np.ndarray:
        """Matriz de transicion del puente entre t y t+1."""
        P = self.K * self.h[t + 1][None, :] / np.maximum(self.h[t][:, None], 1e-300)
        return P / np.maximum(P.sum(axis=1, keepdims=True), 1e-300)

    def marginal(self, t: int) -> np.ndarray:
        p = self.mu0.copy()
        for s in range(t):
            p = p @ self.transition(s)
        return p

    def absorbing_probabilities(self, x0: float, stop_px: float, target_px: float) -> Dict[str, float]:
        """P(target primero), P(stop primero), P(ninguno) bajo la ley del puente.

        Se propaga la masa viva barra a barra; la masa que cae en o mas alla
        de las barreras se absorbe. ``stop_px < x0 < target_px`` en
        log-precio (posicion larga); para corta, intercambiar y espejar.
        """
        g = self.grid
        alive = np.zeros(len(g))
        alive[np.argmin(np.abs(g - x0))] = 1.0
        up_mask = g >= target_px
        dn_mask = g <= stop_px
        p_tp = 0.0
        p_sl = 0.0
        for t in range(self.horizon):
            alive = alive @ self.transition(t)
            p_tp += alive[up_mask].sum()
            p_sl += alive[dn_mask].sum()
            alive[up_mask | dn_mask] = 0.0
        return {"p_tp": float(p_tp), "p_sl": float(p_sl), "p_none": float(alive.sum())}

    def sample_paths(self, n_paths: int = 1000, seed: int = 0) -> np.ndarray:
        """Trayectorias (n_paths, H+1) en log-precio muestreadas del puente."""
        rng = np.random.default_rng(seed)
        G = len(self.grid)
        idx = rng.choice(G, size=n_paths, p=self.mu0)
        paths = np.empty((n_paths, self.horizon + 1), dtype=int)
        paths[:, 0] = idx
        for t in range(self.horizon):
            P = self.transition(t)
            cdf = np.cumsum(P, axis=1)
            u = rng.random(n_paths)
            rows = cdf[idx]
            idx = np.minimum((rows < u[:, None]).sum(axis=1), G - 1)
            paths[:, t + 1] = idx
        return self.grid[paths]


def classify_scenarios(paths: np.ndarray, x0: float, sigma_h: float, jump_scale: float = 0.0) -> Dict[str, float]:
    """Clasifica trayectorias en escenarios y devuelve sus frecuencias.

    * continuacion_alcista / bajista : termina mas alla de +-0.75 sigma_h con
      excursion adversa pequena,
    * reversion : excursion inicial a un lado > 0.75 sigma_h y cierre al otro,
    * consolidacion : termina dentro de +-0.5 sigma_h,
    * ruptura_salto : algun incremento por barra supera 3 sigma_barra.
    """
    x = np.asarray(paths) - x0
    H = x.shape[1] - 1
    sig_bar = sigma_h / np.sqrt(max(H, 1))
    end = x[:, -1]
    mx = x.max(axis=1)
    mn = x.min(axis=1)
    steps = np.abs(np.diff(x, axis=1))
    jump = (steps > 3.0 * sig_bar).any(axis=1)
    cont_up = (end > 0.75 * sigma_h) & (mn > -0.75 * sigma_h)
    cont_dn = (end < -0.75 * sigma_h) & (mx < 0.75 * sigma_h)
    rev = ((mx > 0.75 * sigma_h) & (end < 0)) | ((mn < -0.75 * sigma_h) & (end > 0))
    cons = np.abs(end) <= 0.5 * sigma_h
    n = len(end)
    return {
        "continuacion_alcista": float(cont_up.mean()),
        "continuacion_bajista": float(cont_dn.mean()),
        "reversion": float(rev.mean()),
        "consolidacion": float(cons.mean()),
        "ruptura_salto": float(jump.mean()),
        "n": n,
    }
