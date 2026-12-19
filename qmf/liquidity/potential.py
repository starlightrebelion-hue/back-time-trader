"""Paisaje de liquidez U(x): costo estimado de atravesar el nivel x.

Con barras M5 el unico rastro de la liquidez pasiva que queda es el volumen
negociado por precio. Se construye un perfil de volumen por precio con
olvido exponencial (half-life en barras): cada barra reparte su volumen
uniformemente entre sus bins [low, high]. De ese perfil se derivan, en cada
barra y de forma causal:

* ``grad``  : gradiente normalizado de U alrededor del cierre
              (masa justo arriba - masa justo abajo) / (masa total local).
              Positivo => mas liquidez por encima => resistencia a subir.
* ``wall_up``: masa relativa entre el cierre y cierre + d_target.
* ``wall_dn``: masa relativa entre el cierre y cierre - d_stop.

El perfil usa el truco de escala acumulativa para que el decaimiento sea
O(1) por barra en lugar de O(bins).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class LiquidityProfile:
    grid: np.ndarray        # precios de los bins
    bin_size: float
    halflife: float

    def __post_init__(self):
        self.raw = np.zeros(len(self.grid))
        self.scale = 1.0
        self.decay = 0.5 ** (1.0 / max(self.halflife, 1.0))
        self._lo = float(self.grid[0])

    def idx(self, price: float) -> int:
        i = int(round((price - self._lo) / self.bin_size))
        return min(max(i, 0), len(self.grid) - 1)

    def update(self, low: float, high: float, volume: float) -> None:
        """Avanza una barra: decae el perfil y agrega el volumen de [low, high]."""
        self.scale /= self.decay
        if self.scale > 1e200:
            self.raw *= 1.0 / self.scale
            self.scale = 1.0
        i0, i1 = self.idx(low), self.idx(high)
        n = i1 - i0 + 1
        self.raw[i0:i1 + 1] += (volume * self.scale) / n

    def density(self) -> np.ndarray:
        return self.raw / self.scale

    def mass_between(self, p_lo: float, p_hi: float) -> float:
        i0, i1 = self.idx(min(p_lo, p_hi)), self.idx(max(p_lo, p_hi))
        return float(self.raw[i0:i1 + 1].sum() / self.scale)


def liquidity_landscape(highs, lows, closes, volume, atr, bin_points: float,
                        halflife_bars: int = 288, band_atr: float = 1.0,
                        d_target_atr: float = 1.5, d_stop_atr: float = 1.0):
    """Recorre el feed y devuelve ``(grad, wall_up, wall_dn)`` causales.

    * ``bin_points``: ancho del bin en unidades de precio.
    * ``band_atr``: semiancho (en ATR) usado para el gradiente local.

    La grilla del perfil se ancla en niveles ABSOLUTOS de precio (multiplos
    del bin desde 0) y se dimensiona solo con el primer cierre: la
    alineacion de los bins no puede depender de datos futuros (debe ser
    prefijo-invariante, ver tests/test_causality.py). Precios fuera de la
    grilla se recortan al extremo.
    """
    h = np.asarray(highs, dtype=float)
    l = np.asarray(lows, dtype=float)
    c = np.asarray(closes, dtype=float)
    v = np.asarray(volume, dtype=float)
    a = np.asarray(atr, dtype=float)
    n = len(c)
    if np.all(v <= 0):
        v = np.ones(n)
    c0 = float(c[0])
    lo = 0.0
    hi = max(2.5 * c0, c0 + 2000 * bin_points)
    grid = np.arange(lo, hi + bin_points, bin_points)
    prof = LiquidityProfile(grid, bin_points, halflife_bars)

    grad = np.zeros(n)
    wall_up = np.zeros(n)
    wall_dn = np.zeros(n)
    eps = 1e-12
    for i in range(n):
        # perfil con informacion hasta la barra i-1 (predictivo) -> leer antes de actualizar
        if i > 0:
            band = max(band_atr * a[i], bin_points)
            m_up = prof.mass_between(c[i], c[i] + band)
            m_dn = prof.mass_between(c[i] - band, c[i])
            grad[i] = (m_up - m_dn) / (m_up + m_dn + eps)
            tot = prof.mass_between(c[i] - 3 * band, c[i] + 3 * band) + eps
            wall_up[i] = prof.mass_between(c[i], c[i] + d_target_atr * a[i]) / tot
            wall_dn[i] = prof.mass_between(c[i] - d_stop_atr * a[i], c[i]) / tot
        prof.update(l[i], h[i], v[i])
    return grad, wall_up, wall_dn
