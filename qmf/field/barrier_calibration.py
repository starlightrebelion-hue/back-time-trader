"""Correccion de colas pesadas para las probabilidades de barrera.

Motivacion
----------
``double_barrier_probs`` (ver ``barriers.py``) es una formula **cerrada para
un browniano gaussiano** con deriva. Los saltos se incorporan como varianza
adicional, pero los grados de libertad Student-t de las innovaciones
*ordinarias* (``causal_student_df``, tipicamente nu ~ 5-8 en M5) nunca entran
en esa formula.

Esto importa mucho en este motor porque las barreras (1 ATR de stop, 1.5 ATR
de objetivo) son del orden de **una sola sigma de barra** de distancia
(ATR/sigma_barra ~= 1.6 en los datos de prueba). Con barreras tan cercanas al
tamano de un solo paso, la probabilidad de tocarlas en pocas barras depende
fuertemente de la forma de la cola de la innovacion, no solo de su varianza:
un salto Student-t moderado (sin llegar a calificar como "salto" de
Lee-Mykland) puede atravesar una barrera que un paso gaussiano de la misma
varianza casi nunca atravesaria. El efecto es sistematico: subestima el
stop (la barrera mas cercana) y sobreestima la supervivencia (timeout).

Solucion: una tabla de correccion calibrada por Monte Carlo
-------------------------------------------------------------
Para una posicion larga con barreras ``-a`` y ``+b = rr*a`` (``rr`` fijo, el
ratio ``target_atr/stop_atr`` de la estrategia), horizonte ``H`` y grados de
libertad ``nu``, se define

    a_norm = a / (sigma * sqrt(H))                    (distancia en "sigmas a horizonte")

y se calibra, sobre una grilla de ``(nu, a_norm)`` con deriva nula,

    r_tp(nu, a_norm) = P_TP_MonteCarlo(Student-t_nu) / P_TP_Gaussiano
    r_sl(nu, a_norm) = P_SL_MonteCarlo(Student-t_nu) / P_SL_Gaussiano

Estos cocientes son **puramente geometricos** (no dependen de los datos: solo
de la forma de la distribucion, del horizonte y de la distancia normalizada),
de modo que la tabla se calcula una sola vez por build (segundos) con
``simulate_barrier_mc`` -- el mismo motor ya validado en
``tests/test_barriers.py`` -- y se interpola en cada barra. No introduce
look-ahead: es una propiedad fija del modelo de innovaciones, no de la serie
observada.

La correccion se aplica multiplicando ``p_tp`` y ``p_sl`` del cierre
gaussiano y renormalizando ``p_none`` por diferencia, de modo que las tres
probabilidades sigan sumando 1.

Nota de validacion (ver sesion de diagnostico): en el rango operativo tipico
de esta estrategia (nu~5-6, a_norm~0.4-0.5, barreras muy cercanas al tamano
de una sola barra) esta correccion resulta **pequena**: a esas distancias
Gaussiano y Student-t moderado casi no difieren. La causa dominante del
desajuste de calibracion observado en el arnes local resulto ser la
subdeteccion de saltos por Lee-Mykland, no la ausencia de esta correccion
(ver README.md, seccion de estado conocido). Se mantiene de todas formas
porque es correcta y importa mas con stops mas anchos (a_norm alto) o con
colas mas pesadas (nu bajo).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.interpolate import RegularGridInterpolator

from qmf.field.barriers import double_barrier_probs, simulate_barrier_mc

DEFAULT_DF_GRID = np.array([2.6, 3.0, 4.0, 5.0, 6.0, 8.0, 12.0, 20.0, 40.0])
DEFAULT_ANORM_GRID = np.array([0.1, 0.15, 0.2, 0.3, 0.4, 0.55, 0.7, 0.9, 1.1, 1.4, 1.8, 2.3, 3.0, 4.0])


@dataclass
class HeavyTailCorrection:
    df_grid: np.ndarray
    a_norm_grid: np.ndarray
    rr: float
    horizon: int
    r_tp: np.ndarray   # (len(df_grid), len(a_norm_grid))
    r_sl: np.ndarray

    def __post_init__(self):
        self._interp_tp = RegularGridInterpolator(
            (self.df_grid, self.a_norm_grid), self.r_tp, bounds_error=False, fill_value=None)
        self._interp_sl = RegularGridInterpolator(
            (self.df_grid, self.a_norm_grid), self.r_sl, bounds_error=False, fill_value=None)

    def apply(self, p_tp, p_sl, p_none, df, a_norm):
        """Aplica la correccion y renormaliza. Todo vectorizado."""
        df_c = np.clip(np.asarray(df, dtype=float), self.df_grid[0], self.df_grid[-1])
        an_c = np.clip(np.asarray(a_norm, dtype=float), self.a_norm_grid[0], self.a_norm_grid[-1])
        pts = np.stack([df_c.ravel(), an_c.ravel()], axis=1)
        rtp = np.clip(self._interp_tp(pts).reshape(df_c.shape), 0.3, 4.0)
        rsl = np.clip(self._interp_sl(pts).reshape(df_c.shape), 0.3, 4.0)
        p_tp2 = np.clip(np.asarray(p_tp, dtype=float) * rtp, 0.0, 1.0)
        p_sl2 = np.clip(np.asarray(p_sl, dtype=float) * rsl, 0.0, 1.0 - p_tp2)
        p_none2 = np.clip(1.0 - p_tp2 - p_sl2, 0.0, 1.0)
        return p_tp2, p_sl2, p_none2


def build_heavy_tail_correction(rr: float, horizon: int, df_grid=DEFAULT_DF_GRID,
                                a_norm_grid=DEFAULT_ANORM_GRID, n_paths: int = 60000,
                                seed: int = 0, discrete_correction: bool = True) -> HeavyTailCorrection:
    """Calibra la tabla de correccion para un ratio objetivo/stop ``rr`` y un
    horizonte ``horizon`` dados (sigma=1, deriva=0: resultado adimensional).
    """
    nD, nA = len(df_grid), len(a_norm_grid)
    r_tp = np.ones((nD, nA))
    r_sl = np.ones((nD, nA))
    rng_seed = seed
    for i, df in enumerate(df_grid):
        for j, a_norm in enumerate(a_norm_grid):
            b_norm = rr * a_norm
            g_tp, g_sl, _ = double_barrier_probs(0.0, 1.0, a_norm, b_norm, horizon,
                                                 discrete_correction=discrete_correction)
            m_tp, m_sl, _, _ = simulate_barrier_mc(0.0, 1.0, a_norm, b_norm, horizon, df=float(df),
                                                   n_paths=n_paths, seed=rng_seed)
            rng_seed += 1
            r_tp[i, j] = m_tp / max(float(g_tp), 1e-6)
            r_sl[i, j] = m_sl / max(float(g_sl), 1e-6)
    return HeavyTailCorrection(np.asarray(df_grid, dtype=float), np.asarray(a_norm_grid, dtype=float),
                              float(rr), int(horizon), r_tp, r_sl)
