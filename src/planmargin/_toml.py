"""TOML loading that works on Python 3.10 (tomli) and 3.11+ (tomllib)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib as _toml
else:  # pragma: no cover - exercised only on 3.10
    import tomli as _toml

TOMLDecodeError = _toml.TOMLDecodeError


def load_text(text: str) -> dict[str, Any]:
    return _toml.loads(text)


def load_path(path: str | Path) -> dict[str, Any]:
    return load_text(Path(path).read_text(encoding="utf-8"))
