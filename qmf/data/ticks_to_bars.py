"""Agregacion de ticks MT5 a barras M5 con rasgos de microestructura.

Con ticks de un CFD solo hay BID/ASK (sin tamanos ni profundidad). Aun asi
se puede reconstruir un flujo de ordenes por barra mucho mas informativo que
el BVC sobre barras:

* **OFI de nivel 1 (Cont-Kukanov-Stoikov) con tamanos unitarios**: cada
  cambio de cotizacion aporta
      e_n = 1{bid_n >= bid_{n-1}} - 1{bid_n <= bid_{n-1}} - 1{ask_n <= ask_{n-1}} + 1{ask_n >= ask_{n-1}}
  (suben el bid o el ask => presion compradora; bajan => vendedora).
* **Tick rule sobre el mid**: signo del cambio de mid acumulado.
* ``spread_mean``, ``spread_max``, ``n_ticks`` (intensidad), ``rv_mid``
  (varianza realizada del mid dentro de la barra).

El resultado se alinea con el feed de barras del framework mediante
:func:`align_tick_features` y se inyecta en la estrategia como arrays
``_ext_*`` (ver ``strategies/01_qmf_field/qmf_field.py``).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def ticks_to_bars(ticks: pd.DataFrame, minutes: int = 5) -> pd.DataFrame:
    """``ticks`` indexado por tiempo con columnas ``bid, ask`` (y opcional
    ``volume``). Devuelve barras OHLC del BID (convencion MT5) mas rasgos."""
    t = ticks.sort_index()
    bid = t["bid"].to_numpy(dtype=float)
    ask = t["ask"].to_numpy(dtype=float)
    mid = 0.5 * (bid + ask)
    spread = ask - bid

    dbid = np.diff(bid, prepend=bid[0])
    dask = np.diff(ask, prepend=ask[0])
    e = (dbid >= 0).astype(float) - (dbid <= 0).astype(float) - (dask <= 0).astype(float) + (dask >= 0).astype(float)
    e[0] = 0.0
    dmid = np.diff(mid, prepend=mid[0])
    tick_sign = np.sign(dmid)

    df = pd.DataFrame({
        "bid": bid, "mid": mid, "spread": spread, "ofi_l1": e, "tick_sign": tick_sign,
        "dmid2": dmid ** 2, "volume": t["volume"].to_numpy(dtype=float) if "volume" in t else 0.0,
    }, index=t.index)
    rule = f"{minutes}min"
    g = df.resample(rule, label="left", closed="left")
    bars = pd.DataFrame({
        "open": g["bid"].first(),
        "high": g["bid"].max(),
        "low": g["bid"].min(),
        "close": g["bid"].last(),
        "tick_volume": g["bid"].count(),
        "real_volume": g["volume"].sum(),
        "spread_mean": g["spread"].mean(),
        "spread_max": g["spread"].max(),
        "ofi_l1": g["ofi_l1"].sum(),
        "tick_flow": g["tick_sign"].sum(),
        "rv_mid": g["dmid2"].sum(),
    })
    bars = bars.dropna(subset=["open"])
    bars.index.name = "time"
    return bars


def align_tick_features(bar_times, tick_bars: pd.DataFrame, columns=("ofi_l1", "tick_flow", "spread_mean", "tick_volume")):
    """Alinea rasgos de ``tick_bars`` con los tiempos del feed del framework.

    ``bar_times`` puede ser datetime64, Timestamps o epoch (s). Las barras
    del feed sin tick correspondiente reciben 0. Devuelve dict
    ``{columna: array}`` listo para ``params['_ext_<columna>']``.
    """
    bt = pd.to_datetime(np.asarray(bar_times), unit="s") if np.issubdtype(np.asarray(bar_times).dtype, np.number) else pd.to_datetime(np.asarray(bar_times))
    bt = pd.DatetimeIndex(bt)
    if bt.tz is not None:
        bt = bt.tz_localize(None)
    tb = tick_bars.copy()
    if tb.index.tz is not None:
        tb.index = tb.index.tz_localize(None)
    out = {}
    for c in columns:
        s = tb[c].reindex(bt)
        out[c] = s.fillna(0.0).to_numpy(dtype=float)
    return out
