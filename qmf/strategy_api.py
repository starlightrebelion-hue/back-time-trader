"""Adaptador a la API de estrategias del framework PYEABridge.

El framework define ``StrategyDefinition``, ``EntrySignal`` y
``TrailingConfig``. Este modulo intenta importarlos desde las ubicaciones
habituales; si no los encuentra (p.ej. al correr los tests de QMF fuera de
``C:\\PYEABridge``) usa dataclasses locales con los mismos campos.

Si el framework los expone en otro modulo, basta con agregar la ruta a
``_CANDIDATES`` o fijar la variable de entorno ``QMF_STRATEGY_API``
(``paquete.modulo``).
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

_CANDIDATES = [
    os.environ.get("QMF_STRATEGY_API", ""),
    "engine.strategy_def",
    "engine.strategy",
    "strategy_def",
    "engine",
]

StrategyDefinition: Any = None
EntrySignal: Any = None
TrailingConfig: Any = None
FRAMEWORK_API_FOUND = False

for _name in _CANDIDATES:
    if not _name:
        continue
    try:
        _mod = importlib.import_module(_name)
    except Exception:  # pragma: no cover - depende del entorno
        continue
    if all(hasattr(_mod, a) for a in ("StrategyDefinition", "EntrySignal")):
        StrategyDefinition = getattr(_mod, "StrategyDefinition")
        EntrySignal = getattr(_mod, "EntrySignal")
        TrailingConfig = getattr(_mod, "TrailingConfig", None)
        FRAMEWORK_API_FOUND = True
        break


if not FRAMEWORK_API_FOUND:

    @dataclass
    class EntrySignal:  # type: ignore[no-redef]
        """Senal de entrada: direccion y niveles en precio."""
        is_long: bool
        sl_px: float
        tp_px: float

    @dataclass
    class TrailingConfig:  # type: ignore[no-redef]
        """Trailing por distancia fija (en precio). ``None`` desactiva."""
        distance_px: float = 0.0
        step_px: float = 0.0
        activation_px: float = 0.0

    @dataclass
    class StrategyDefinition:  # type: ignore[no-redef]
        """Replica local de los plug points del framework.

        * ``entry_signal(visible, params) -> EntrySignal | None``
        * ``filters``: lista de funciones puras ``(visible, params) -> bool``
        * ``exit_signal(visible, state, params) -> bool``
        * ``sl_updater(visible, state, params) -> float | None``
        * ``trailing``: ``TrailingConfig`` o ``None``
        * ``params``: dict (claves con ``_`` son internas, no se serializan)
        * ``source_refs``: lista ``archivo:linea`` por regla
        """
        name: str
        entry_signal: Callable[[Any, Dict[str, Any]], Optional[EntrySignal]]
        filters: List[Callable[[Any, Dict[str, Any]], bool]] = field(default_factory=list)
        exit_signal: Optional[Callable[[Any, Any, Dict[str, Any]], bool]] = None
        sl_updater: Optional[Callable[[Any, Any, Dict[str, Any]], Optional[float]]] = None
        trailing: Optional[TrailingConfig] = None
        params: Dict[str, Any] = field(default_factory=dict)
        source_refs: List[str] = field(default_factory=list)


def visible_index(visible) -> int:
    """Indice (0-based) de la ultima barra visible dentro del feed completo.

    El framework entrega ``visible`` como prefijo del feed, de modo que
    ``len(visible) - 1`` es la barra actual. Los arrays precalculados en
    ``params['_...']`` se indexan con este valor. Algunos objetos ``visible``
    (p.ej. un ``SimpleNamespace`` de prueba) no implementan ``__len__``; en
    ese caso se cae a ``len(visible.closes)``.
    """
    try:
        return len(visible) - 1
    except TypeError:
        return len(visible.closes) - 1


def last_close(visible) -> float:
    return float(visible.closes[-1])


def serialisable_params(params: Dict[str, Any]) -> Dict[str, Any]:
    """Parametros publicos (sin claves ``_``), listos para el grid/JSON."""
    return {k: v for k, v in params.items() if not k.startswith("_")}
