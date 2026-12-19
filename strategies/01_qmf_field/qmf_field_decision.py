"""Wrapper en vivo de QMF (convencion ``*_decision.py`` de PYEABridge).

Expone el contrato que el bridge espera: ``DEFAULT_PARAMS``, ``BUILDER``,
``RESETEAR_CACHES``, ``decide`` y ``ACEPTA_CLOSED_TRADES``.

``make_decide_vivo`` se busca primero en el framework real (modulo
``decision_vivo``, o la ruta en ``QMF_DECISION_VIVO``); si no esta disponible
(por ejemplo corriendo los tests fuera de ``C:\\PYEABridge``) se usa una
implementacion local equivalente: reconstruye la estrategia sobre el feed
visible en cada llamada -- las etapas quedan en cache (``qmf_field._CACHE``),
asi que el costo incremental por barra nueva es bajo, del orden del costo de
UNA barra, no de recalcular toda la historia -- y traduce la ultima barra a
una decision explicita.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import qmf_field  # type: ignore  # noqa: E402

DEFAULT_PARAMS: Dict[str, Any] = dict(qmf_field.DEFAULT_PARAMS)
BUILDER = qmf_field.build_qmf_field
ACEPTA_CLOSED_TRADES = True


def RESETEAR_CACHES() -> None:
    """Limpia los caches de etapas y de la tabla de correccion de colas.
    Llamar al recargar parametros o al iniciar una nueva sesion en vivo."""
    qmf_field._CACHE.clear()
    qmf_field._TAIL_CACHE.clear()


def _import_real_make_decide_vivo():
    candidates = [os.environ.get("QMF_DECISION_VIVO", ""), "decision_vivo", "engine.decision_vivo"]
    for name in candidates:
        if not name:
            continue
        try:
            mod = importlib.import_module(name)
        except Exception:
            continue
        if hasattr(mod, "make_decide_vivo"):
            return getattr(mod, "make_decide_vivo")
    return None


def _local_make_decide_vivo(builder, params):
    def decide(feed, position_state=None, extra_filters=None):
        strat = builder(feed, params, extra_filters=extra_filters)
        i = len(feed.closes) - 1
        for f in strat.filters:
            if not f(feed, strat.params):
                return {"action": "hold", "reason": "filtro", "bar": i}
        if position_state is not None and strat.exit_signal is not None:
            if strat.exit_signal(feed, position_state, strat.params):
                return {"action": "close", "reason": "exit_signal", "bar": i}
        entry = strat.entry_signal(feed, strat.params)
        if entry is None:
            return {"action": "hold", "reason": "sin_senal", "bar": i}
        dec = strat.params["_decision"]
        is_long = entry.is_long
        return {
            "action": "open",
            "is_long": is_long,
            "sl_px": entry.sl_px,
            "tp_px": entry.tp_px,
            "size_fraction": float(dec["size"][i]),
            "ev_r": float(dec["ev_long"][i] if is_long else dec["ev_short"][i]),
            "p_tp": float(dec["p_tp_long"][i] if is_long else dec["p_tp_short"][i]),
            "p_sl": float(dec["p_sl_long"][i] if is_long else dec["p_sl_short"][i]),
            "p_none": float(dec["p_none_long"][i] if is_long else dec["p_none_short"][i]),
            "bar": i,
        }

    return decide


_make_decide_vivo = _import_real_make_decide_vivo() or _local_make_decide_vivo
decide = _make_decide_vivo(BUILDER, DEFAULT_PARAMS)
