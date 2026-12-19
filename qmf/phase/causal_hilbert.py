"""Estimacion causal de fase: endpoint-corrected Hilbert Transform (ecHT).

La transformada de Hilbert estandar es no causal: la fase en el instante t
usa muestras futuras. Schreglmann et al. (Scientific Reports, 2021)
proponen la ecHT: sobre una ventana que termina en t,

1. FFT de la ventana,
2. construir el espectro analitico (anular frecuencias negativas, x2 las positivas),
3. multiplicar por la respuesta en frecuencia de un filtro pasabanda **causal**
   (aqui Butterworth) evaluada en los bins de la FFT,
4. IFFT y tomar la fase de la **ultima muestra**.

El filtro causal concentra la distorsion de borde en el inicio de la ventana
y deja el extremo final (el presente) limpio. Solo se usan muestras pasadas,
de modo que el valor en t es legitimo para un backtest.

Se implementa en forma vectorizada: todas las ventanas deslizantes se
procesan por lotes (``chunk``) para que 200k barras tomen segundos.
"""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import signal


def causal_bandpass(x: np.ndarray, band, order: int = 2) -> np.ndarray:
    """Pasabanda Butterworth causal (``lfilter``, sin filtfilt). ``band`` en
    ciclos/barra (0 < f_lo < f_hi < 0.5)."""
    f_lo, f_hi = band
    sos = signal.butter(order, [2 * f_lo, 2 * f_hi], btype="bandpass", output="sos")
    return signal.sosfilt(sos, np.asarray(x, dtype=float))


def _butter_freq_response(n: int, band, order: int):
    f_lo, f_hi = band
    b, a = signal.butter(order, [2 * f_lo, 2 * f_hi], btype="bandpass")
    w = np.fft.fftfreq(n)                  # ciclos/muestra en [-0.5, 0.5)
    _, h = signal.freqz(b, a, worN=2 * np.pi * np.abs(w))
    return h


def echt_phase(x: np.ndarray, window: int = 128, band=(1 / 48.0, 1 / 6.0), order: int = 2,
               chunk: int = 4096, detrend: bool = True):
    """Fase y amplitud instantaneas causales de ``x`` en cada barra.

    Devuelve ``(phase, amplitude)``; las primeras ``window-1`` barras son
    ``nan``. La fase esta en (-pi, pi].
    """
    x = np.asarray(x, dtype=float)
    n = len(x)
    phase = np.full(n, np.nan)
    amp = np.full(n, np.nan)
    if n < window:
        return phase, amp
    H = _butter_freq_response(window, band, order)
    analytic_mask = np.zeros(window)
    analytic_mask[0] = 1.0
    if window % 2 == 0:
        analytic_mask[1: window // 2] = 2.0
        analytic_mask[window // 2] = 1.0
    else:
        analytic_mask[1: (window + 1) // 2] = 2.0
    Hm = H * analytic_mask
    win = sliding_window_view(x, window)   # (n-window+1, window)
    m = win.shape[0]
    for s in range(0, m, chunk):
        blk = win[s: s + chunk]
        if detrend:
            blk = blk - blk.mean(axis=1, keepdims=True)
        spec = np.fft.fft(blk, axis=1) * Hm
        z = np.fft.ifft(spec, axis=1)[:, -1]
        phase[window - 1 + s: window - 1 + s + len(z)] = np.angle(z)
        amp[window - 1 + s: window - 1 + s + len(z)] = np.abs(z)
    return phase, amp
