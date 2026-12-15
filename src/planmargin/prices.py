"""Price tables: models, server-side tools and payment processors.

Prices live in TOML so anyone can update them without touching code. The
bundled table ships with the package; a user file passed with ``--prices``
is merged on top of it, entry by entry.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from planmargin import _toml
from planmargin.errors import PlanMarginError

PER_MILLION = 1_000_000


@dataclass(frozen=True)
class TokenRates:
    """USD per 1M tokens."""

    input: float
    output: float
    cached_input: float | None = None
    cache_write: float | None = None

    def cached(self) -> float:
        return self.input if self.cached_input is None else self.cached_input

    def write(self) -> float:
        return self.input if self.cache_write is None else self.cache_write


@dataclass(frozen=True)
class ModelPrice:
    name: str
    provider: str
    rates: TokenRates
    source: str = ""
    as_of: dt.date | None = None
    long_context_threshold: int | None = None
    long_context: TokenRates | None = None

    def rates_for(self, prompt_tokens: float) -> TokenRates:
        """Rates for a call whose whole prompt is ``prompt_tokens`` long."""
        if (
            self.long_context is not None
            and self.long_context_threshold is not None
            and prompt_tokens > self.long_context_threshold
        ):
            return self.long_context
        return self.rates


@dataclass(frozen=True)
class ToolPrice:
    name: str
    per_call: float
    note: str = ""
    source: str = ""
    as_of: dt.date | None = None


@dataclass(frozen=True)
class PaymentFee:
    name: str
    percent: float
    fixed: float
    note: str = ""
    source: str = ""
    as_of: dt.date | None = None

    def fee(self, amount: float) -> float:
        if amount <= 0:
            return 0.0
        return amount * self.percent / 100 + self.fixed


@dataclass
class PriceBook:
    models: dict[str, ModelPrice] = field(default_factory=dict)
    tools: dict[str, ToolPrice] = field(default_factory=dict)
    payments: dict[str, PaymentFee] = field(default_factory=dict)

    def model(self, name: str) -> ModelPrice:
        try:
            return self.models[name]
        except KeyError:
            raise PlanMarginError(
                f"no price for model {name!r}. Add it to a prices file and pass "
                f"--prices, or pick one of: {', '.join(sorted(self.models))}"
            ) from None

    def tool(self, name: str) -> ToolPrice:
        try:
            return self.tools[name]
        except KeyError:
            raise PlanMarginError(
                f"no price for tool {name!r}. Known tools: {', '.join(sorted(self.tools))}"
            ) from None

    def payment(self, name: str) -> PaymentFee:
        try:
            return self.payments[name]
        except KeyError:
            raise PlanMarginError(
                f"no payment processor {name!r}. Known: {', '.join(sorted(self.payments))}"
            ) from None

    def merge(self, other: PriceBook) -> PriceBook:
        return PriceBook(
            models={**self.models, **other.models},
            tools={**self.tools, **other.tools},
            payments={**self.payments, **other.payments},
        )

    def stale(self, today: dt.date, max_age_days: int) -> list[tuple[str, str, dt.date | None]]:
        """Entries read more than ``max_age_days`` ago (or never dated)."""
        out: list[tuple[str, str, dt.date | None]] = []
        groups: list[tuple[str, dict[str, Any]]] = [
            ("model", self.models),
            ("tool", self.tools),
            ("payment", self.payments),
        ]
        for kind, entries in groups:
            for name, entry in sorted(entries.items()):
                as_of = entry.as_of
                if as_of is None or (today - as_of).days > max_age_days:
                    out.append((kind, name, as_of))
        return out


def _number(where: str, data: dict[str, Any], key: str, required: bool = True) -> float | None:
    value = data.get(key)
    if value is None:
        if required:
            raise PlanMarginError(f"{where}: missing '{key}'")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanMarginError(f"{where}: '{key}' must be a number, got {value!r}")
    if value < 0:
        raise PlanMarginError(f"{where}: '{key}' cannot be negative")
    return float(value)


def _date(where: str, value: Any) -> dt.date | None:
    if value is None or value == "":
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        raise PlanMarginError(f"{where}: 'as_of' must look like 2026-12-15, got {value!r}") from None


def _section(where: str, value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PlanMarginError(f"{where}: expected a table")
    return value


def _rates(where: str, data: dict[str, Any]) -> TokenRates:
    return TokenRates(
        input=_number(where, data, "input"),  # type: ignore[arg-type]
        output=_number(where, data, "output"),  # type: ignore[arg-type]
        cached_input=_number(where, data, "cached_input", required=False),
        cache_write=_number(where, data, "cache_write", required=False),
    )


def parse_pricebook(data: dict[str, Any], origin: str = "prices") -> PriceBook:
    book = PriceBook()
    for name, entry in _section(f"{origin}: models", data.get("models")).items():
        where = f"{origin}: models.{name}"
        entry = _section(where, entry)
        long = entry.get("long_context")
        long_rates = None
        threshold = None
        if long is not None:
            long = _section(f"{where}.long_context", long)
            long_rates = _rates(f"{where}.long_context", long)
            threshold_value = _number(f"{where}.long_context", long, "threshold")
            threshold = int(threshold_value or 0)
        book.models[name] = ModelPrice(
            name=name,
            provider=str(entry.get("provider", "")),
            rates=_rates(where, entry),
            source=str(entry.get("source", "")),
            as_of=_date(where, entry.get("as_of")),
            long_context_threshold=threshold,
            long_context=long_rates,
        )
    for name, entry in _section(f"{origin}: tools", data.get("tools")).items():
        where = f"{origin}: tools.{name}"
        entry = _section(where, entry)
        book.tools[name] = ToolPrice(
            name=name,
            per_call=_number(where, entry, "per_call"),  # type: ignore[arg-type]
            note=str(entry.get("note", "")),
            source=str(entry.get("source", "")),
            as_of=_date(where, entry.get("as_of")),
        )
    for name, entry in _section(f"{origin}: payments", data.get("payments")).items():
        where = f"{origin}: payments.{name}"
        entry = _section(where, entry)
        book.payments[name] = PaymentFee(
            name=name,
            percent=_number(where, entry, "percent"),  # type: ignore[arg-type]
            fixed=_number(where, entry, "fixed"),  # type: ignore[arg-type]
            note=str(entry.get("note", "")),
            source=str(entry.get("source", "")),
            as_of=_date(where, entry.get("as_of")),
        )
    return book


def bundled() -> PriceBook:
    text = resources.files("planmargin").joinpath("data/prices.toml").read_text(encoding="utf-8")
    return parse_pricebook(_toml.load_text(text), origin="bundled prices")


def load(extra: list[str | Path] | None = None) -> PriceBook:
    """Bundled prices with each file in ``extra`` merged on top, in order."""
    book = bundled()
    for path in extra or []:
        try:
            data = _toml.load_path(path)
        except FileNotFoundError:
            raise PlanMarginError(f"prices file not found: {path}") from None
        except _toml.TOMLDecodeError as exc:
            raise PlanMarginError(f"{path}: invalid TOML: {exc}") from None
        book = book.merge(parse_pricebook(data, origin=str(path)))
    return book
