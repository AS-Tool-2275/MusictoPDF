#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Load ScoreFlow runtime modules from the current extracted runtime tree."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Iterable


def load_runtime_module(
    module_name: str,
    module_path: str | Path,
    *,
    required_symbols: Iterable[str] = (),
) -> ModuleType:
    """Force-load a module from an exact runtime path, replacing stale cache entries.

    Streamlit reruns the bootstrap in a long-lived Python process. A normal
    import can therefore return a module loaded from an older runtime tree
    even after the bootstrap has copied newer source files. This loader
    invalidates that cache entry and executes the exact copied file.
    """
    source = Path(module_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Runtime module does not exist: {source}")

    spec = importlib.util.spec_from_file_location(module_name, source)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot create an import spec for runtime module: {source}")

    # Remove any stale module before executing the newly copied source.
    sys.modules.pop(module_name, None)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        if sys.modules.get(module_name) is module:
            sys.modules.pop(module_name, None)
        raise

    missing = [name for name in required_symbols if not callable(getattr(module, name, None))]
    if missing:
        sys.modules.pop(module_name, None)
        raise ImportError(
            f"Runtime module {source.name} is missing required callable(s): "
            + ", ".join(missing)
        )
    return module
