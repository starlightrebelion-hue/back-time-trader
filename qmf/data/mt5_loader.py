"""Lectura de datos exportados desde MetaTrader 5.

Formatos soportados
-------------------
1. **Barras** exportadas desde *Ver -> Simbolos -> Barras -> Exportar barras*
   (o ``copy_rates_*`` de la libreria Python). Columnas nativas (separadas por
   tabulador)::

       <DATE>  <TIME>  <OPEN>  <HIGH>  <LOW>  <CLOSE>  <TICKVOL>  <VOL>  <SPREAD>

2. **Ticks** exportados desde *Ver -> Simbolos -> Ticks -> Exportar ticks*
   (o ``copy_ticks_*``)::

       <DATE>  <TIME>  <BID>  <ASK>  <LAST>  <VOLUME>  <FLAGS>

   ``<TIME>`` incluye milisegundos (``HH:MM:SS.mmm``). Para CFDs el campo
   ``LAST``/``VOLUME`` suele ser 0: el flujo se reconstruye a partir de los
   cambios de BID/ASK (ver :mod:`qmf.data.ticks_to_bars`).

3. **Terminal MT5 en vivo** mediante el paquete ``MetaTrader5`` (solo Windows).

Las tres rutas devuelven ``pandas.DataFrame`` con las mismas columnas
normalizadas en minusculas, de modo que el resto del motor es agnostico al
origen. Los tiempos quedan como ``datetime64[ns]`` *sin* zona horaria: MT5
exporta en hora del servidor del broker y la conversion es responsabilidad del
usuario (``tz`` opcional).
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Optional, Union

import numpy as np
import pandas as pd

PathLike = Union[str, Path]

_BAR_ALIASES = {
    "date": "date", "time": "time", "open": "open", "high": "high", "low": "low",
    "close": "close", "tickvol": "tick_volume", "tick_volume": "tick_volume",
    "vol": "real_volume", "volume": "real_volume", "real_volume": "real_volume",
    "spread": "spread",
}
_TICK_ALIASES = {
    "date": "date", "time": "time", "bid": "bid", "ask": "ask", "last": "last",
    "volume": "volume", "flags": "flags", "time_msc": "time_msc", "volume_real": "volume_real",
}


def _normalise_header(cols) -> list:
    out = []
    for c in cols:
        c = str(c).strip().strip("<>").strip().lower()
        out.append(c)
    return out


def _sniff_delimiter(path: PathLike) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        head = fh.read(4096)
    try:
        return csv.Sniffer().sniff(head, delimiters="\t,;").delimiter
    except csv.Error:
        return "\t"


def _combine_datetime(df: pd.DataFrame) -> pd.Series:
    if "date" in df.columns and "time" in df.columns:
        ts = pd.to_datetime(
            df["date"].astype(str).str.replace(".", "-", regex=False) + " " + df["time"].astype(str),
            errors="coerce",
        )
    elif "time" in df.columns:
        t = df["time"]
        if np.issubdtype(t.dtype, np.number):
            # epoch (segundos) tipico de copy_rates_*
            ts = pd.to_datetime(t.astype("int64"), unit="s")
        else:
            ts = pd.to_datetime(t.astype(str).str.replace(".", "-", regex=False), errors="coerce")
    else:
        raise ValueError("no se encontraron columnas de fecha/hora")
    return ts


def load_mt5_bars_csv(path: PathLike, tz: Optional[str] = None) -> pd.DataFrame:
    """Lee barras exportadas por MT5 (cualquier timeframe) y devuelve un
    DataFrame indexado por tiempo con columnas
    ``open, high, low, close, tick_volume, real_volume, spread``.
    """
    delim = _sniff_delimiter(path)
    raw = pd.read_csv(path, sep=delim, engine="python", encoding="utf-8-sig")
    raw.columns = [_BAR_ALIASES.get(c, c) for c in _normalise_header(raw.columns)]
    ts = _combine_datetime(raw)
    df = pd.DataFrame(index=pd.DatetimeIndex(ts, name="time"))
    for col in ("open", "high", "low", "close"):
        if col not in raw.columns:
            raise ValueError(f"falta la columna {col} en {path}")
        df[col] = pd.to_numeric(raw[col].values, errors="coerce")
    df["tick_volume"] = pd.to_numeric(raw.get("tick_volume", 0), errors="coerce").fillna(0).values
    df["real_volume"] = pd.to_numeric(raw.get("real_volume", 0), errors="coerce").fillna(0).values
    df["spread"] = pd.to_numeric(raw.get("spread", 0), errors="coerce").fillna(0).values
    df = df[~df.index.isna()].sort_index()
    df = df[~df.index.duplicated(keep="last")]
    if tz:
        df.index = df.index.tz_localize(tz)
    return df


def load_mt5_ticks_csv(path: PathLike, tz: Optional[str] = None) -> pd.DataFrame:
    """Lee ticks exportados por MT5. Devuelve DataFrame indexado por tiempo
    (con milisegundos) y columnas ``bid, ask, last, volume, flags``.

    Los ticks con bid o ask nulos se rellenan hacia adelante (MT5 solo escribe
    el lado que cambio cuando se exporta sin "todos los campos").
    """
    delim = _sniff_delimiter(path)
    raw = pd.read_csv(path, sep=delim, engine="python", encoding="utf-8-sig")
    raw.columns = [_TICK_ALIASES.get(c, c) for c in _normalise_header(raw.columns)]
    if "time_msc" in raw.columns and np.issubdtype(raw["time_msc"].dtype, np.number):
        ts = pd.to_datetime(raw["time_msc"].astype("int64"), unit="ms")
    else:
        ts = _combine_datetime(raw)
    df = pd.DataFrame(index=pd.DatetimeIndex(ts, name="time"))
    for col in ("bid", "ask"):
        if col not in raw.columns:
            raise ValueError(f"falta la columna {col} en {path}")
        df[col] = pd.to_numeric(raw[col].values, errors="coerce")
    df["last"] = pd.to_numeric(raw.get("last", np.nan), errors="coerce").values if "last" in raw else np.nan
    df["volume"] = pd.to_numeric(raw.get("volume", 0), errors="coerce").fillna(0).values if "volume" in raw else 0.0
    df["flags"] = pd.to_numeric(raw.get("flags", 0), errors="coerce").fillna(0).astype(int).values if "flags" in raw else 0
    df = df[~df.index.isna()].sort_index(kind="stable")
    df[["bid", "ask"]] = df[["bid", "ask"]].replace(0.0, np.nan).ffill().bfill()
    df = df.dropna(subset=["bid", "ask"])
    if tz:
        df.index = df.index.tz_localize(tz)
    return df


def load_mt5_terminal(symbol: str, start, end, kind: str = "ticks", timeframe: str = "M5") -> pd.DataFrame:
    """Descarga datos directamente del terminal MT5 (requiere Windows y el
    paquete ``MetaTrader5``). ``kind`` es ``"ticks"`` o ``"bars"``.

    Devuelve DataFrames con el mismo esquema que los lectores CSV.
    """
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError as exc:  # pragma: no cover - depende del SO
        raise ImportError("instale el paquete MetaTrader5 (solo Windows): pip install MetaTrader5") from exc

    if not mt5.initialize():  # pragma: no cover
        raise RuntimeError(f"MT5 initialize() fallo: {mt5.last_error()}")
    try:
        start = pd.Timestamp(start).to_pydatetime()
        end = pd.Timestamp(end).to_pydatetime()
        if kind == "ticks":
            arr = mt5.copy_ticks_range(symbol, start, end, mt5.COPY_TICKS_ALL)
            if arr is None:
                raise RuntimeError(f"copy_ticks_range fallo: {mt5.last_error()}")
            raw = pd.DataFrame(arr)
            idx = pd.to_datetime(raw["time_msc"], unit="ms")
            df = pd.DataFrame({
                "bid": raw["bid"].values, "ask": raw["ask"].values, "last": raw["last"].values,
                "volume": raw["volume"].values, "flags": raw["flags"].values,
            }, index=pd.DatetimeIndex(idx, name="time"))
            df[["bid", "ask"]] = df[["bid", "ask"]].replace(0.0, np.nan).ffill().bfill()
            return df
        tf = getattr(mt5, f"TIMEFRAME_{timeframe.upper()}")
        arr = mt5.copy_rates_range(symbol, tf, start, end)
        if arr is None:
            raise RuntimeError(f"copy_rates_range fallo: {mt5.last_error()}")
        raw = pd.DataFrame(arr)
        idx = pd.to_datetime(raw["time"], unit="s")
        return pd.DataFrame({
            "open": raw["open"].values, "high": raw["high"].values, "low": raw["low"].values,
            "close": raw["close"].values, "tick_volume": raw["tick_volume"].values,
            "real_volume": raw["real_volume"].values, "spread": raw["spread"].values,
        }, index=pd.DatetimeIndex(idx, name="time"))
    finally:
        mt5.shutdown()


def write_mt5_like_csv(df: pd.DataFrame, path: PathLike, kind: str) -> None:
    """Escribe un DataFrame en el formato nativo de exportacion MT5 (util para
    generar fixtures y para intercambiar con otras herramientas)."""
    path = Path(path)
    buf = io.StringIO()
    if kind == "bars":
        buf.write("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n")
        for t, r in df.iterrows():
            buf.write(
                f"{t:%Y.%m.%d}\t{t:%H:%M:%S}\t{r['open']:.5f}\t{r['high']:.5f}\t{r['low']:.5f}\t{r['close']:.5f}"
                f"\t{int(r.get('tick_volume', 0))}\t{int(r.get('real_volume', 0))}\t{int(r.get('spread', 0))}\n"
            )
    elif kind == "ticks":
        buf.write("<DATE>\t<TIME>\t<BID>\t<ASK>\t<LAST>\t<VOLUME>\t<FLAGS>\n")
        for t, r in df.iterrows():
            ms = int(t.microsecond / 1000)
            last = r.get("last", 0.0)
            last = 0.0 if (last is None or (isinstance(last, float) and np.isnan(last))) else last
            buf.write(
                f"{t:%Y.%m.%d}\t{t:%H:%M:%S}.{ms:03d}\t{r['bid']:.5f}\t{r['ask']:.5f}\t{last:.5f}"
                f"\t{int(r.get('volume', 0))}\t{int(r.get('flags', 6))}\n"
            )
    else:
        raise ValueError("kind debe ser 'bars' o 'ticks'")
    path.write_text(buf.getvalue(), encoding="utf-8")
