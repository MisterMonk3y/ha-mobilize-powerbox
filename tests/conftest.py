"""Charge les modules purs de l'intégration (sans Home Assistant)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "custom_components" / "mobilize_powerbox"


def _load(name: str):
    module_name = f"mobilize_powerbox_{name}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, PACKAGE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def schedule():
    return _load("schedule")


@pytest.fixture(scope="session")
def cloud_api():
    return _load("cloud_api")
