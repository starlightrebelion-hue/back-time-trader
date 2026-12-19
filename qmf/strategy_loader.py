"""Carga de modulos de estrategia por ruta (la convencion ``strategies/NN_nombre/``
usa prefijos numericos que no son paquetes Python validos)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]


def load_strategy_module(path, name: str | None = None) -> ModuleType:
    path = Path(path)
    if path.is_dir():
        candidates = [f for f in path.glob("*.py") if not f.name.endswith("_decision.py") and f.name != "__init__.py"]
        if len(candidates) != 1:
            raise FileNotFoundError(f"se esperaba un unico archivo de estrategia en {path}, hay {len(candidates)}")
        path = candidates[0]
    name = name or f"qmf_strategy_{path.stem}"
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def load_qmf_field() -> ModuleType:
    return load_strategy_module(ROOT / "strategies" / "01_qmf_field" / "qmf_field.py")
