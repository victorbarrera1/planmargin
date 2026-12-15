from __future__ import annotations

from pathlib import Path

import pytest

from planmargin import prices

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def book() -> prices.PriceBook:
    return prices.parse_pricebook(
        {
            "models": {
                "m-big": {
                    "provider": "x",
                    "input": 2.0,
                    "cached_input": 0.1,
                    "cache_write": 2.5,
                    "output": 10.0,
                    "as_of": "2026-12-01",
                },
                "m-small": {
                    "provider": "x",
                    "input": 0.1,
                    "output": 0.5,
                    "as_of": "2026-12-01",
                    "long_context": {"threshold": 1000, "input": 1.0, "output": 5.0},
                },
            },
            "tools": {"search": {"per_call": 0.01, "as_of": "2026-12-01"}},
            "payments": {
                "flat": {"percent": 0.0, "fixed": 0.0, "as_of": "2026-12-01"},
                "card": {"percent": 3.0, "fixed": 0.30, "as_of": "2026-12-01"},
            },
        },
        origin="test",
    )


@pytest.fixture
def example_plan() -> Path:
    return ROOT / "examples" / "plan.toml"


@pytest.fixture
def example_logs() -> Path:
    return ROOT / "examples" / "usage.jsonl"
