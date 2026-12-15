"""Read and check a plan file (plan.toml).

A plan file describes the app the way its maker thinks about it: what one
action costs in model calls, which plans are sold at what price, how much of
each plan different kinds of users actually use, and the fixed bills.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from planmargin import _toml
from planmargin.errors import PlanMarginError


@dataclass(frozen=True)
class Call:
    model: str
    input: float = 0.0
    cached_input: float = 0.0
    cache_write: float = 0.0
    output: float = 0.0
    count: float = 1.0
    tools: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Feature:
    name: str
    calls: tuple[Call, ...]
    retry_rate: float = 0.0
    description: str = ""


@dataclass(frozen=True)
class Plan:
    name: str
    price: float
    limits: dict[str, float | None]
    share: float | None = None
    description: str = ""

    @property
    def free(self) -> bool:
        return self.price <= 0


@dataclass(frozen=True)
class Segment:
    name: str
    share: float
    usage: float | None = None
    actions: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class App:
    name: str = "My AI app"
    currency: str = "USD"
    target_margin: float = 70.0
    payment: str = "stripe-us"
    fixed_monthly: float = 0.0
    infra_per_user: float = 0.0
    free_users: float = 0.0
    paying_users: float | None = None


@dataclass(frozen=True)
class Config:
    app: App
    features: dict[str, Feature]
    plans: dict[str, Plan]
    segments: tuple[Segment, ...]
    prices: tuple[str, ...] = ()


DEFAULT_SEGMENTS = (
    Segment(name="light", share=0.50, usage=0.20),
    Segment(name="typical", share=0.35, usage=0.50),
    Segment(name="heavy", share=0.15, usage=1.00),
)


def _num(where: str, value: Any, *, allow_none: bool = False, minimum: float = 0.0) -> float | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanMarginError(f"{where}: expected a number, got {value!r}")
    if value < minimum:
        raise PlanMarginError(f"{where}: must be at least {minimum:g}, got {value!r}")
    return float(value)


def _table(where: str, value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PlanMarginError(f"{where}: expected a table")
    return value


def _unknown(where: str, data: dict[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(data) - allowed)
    if extra:
        raise PlanMarginError(f"{where}: unknown key {extra[0]!r} (allowed: {', '.join(sorted(allowed))})")


def _percent(where: str, value: Any) -> float:
    number = _num(where, value)
    assert number is not None
    if number >= 100:
        raise PlanMarginError(f"{where}: a margin is a percent below 100, got {number:g}")
    return number


def _call(where: str, data: dict[str, Any]) -> Call:
    _unknown(where, data, {"model", "input", "cached_input", "cache_write", "output", "count", "tools"})
    model = data.get("model")
    if not isinstance(model, str) or not model:
        raise PlanMarginError(f"{where}: every call needs a 'model'")
    tools = {}
    for tool, uses in _table(f"{where}.tools", data.get("tools")).items():
        tools[tool] = _num(f"{where}.tools.{tool}", uses)
    return Call(
        model=model,
        input=_num(f"{where}.input", data.get("input", 0)),  # type: ignore[arg-type]
        cached_input=_num(f"{where}.cached_input", data.get("cached_input", 0)),  # type: ignore[arg-type]
        cache_write=_num(f"{where}.cache_write", data.get("cache_write", 0)),  # type: ignore[arg-type]
        output=_num(f"{where}.output", data.get("output", 0)),  # type: ignore[arg-type]
        count=_num(f"{where}.count", data.get("count", 1)),  # type: ignore[arg-type]
        tools=tools,  # type: ignore[arg-type]
    )


def _feature(name: str, data: dict[str, Any]) -> Feature:
    where = f"features.{name}"
    _unknown(where, data, {"calls", "retry_rate", "description"})
    raw_calls = data.get("calls")
    if not isinstance(raw_calls, list) or not raw_calls:
        raise PlanMarginError(
            f"{where}: add at least one call, e.g. [[{where}.calls]] with model, input and output"
        )
    calls = tuple(_call(f"{where}.calls[{i}]", _table(where, c)) for i, c in enumerate(raw_calls))
    retry = _num(f"{where}.retry_rate", data.get("retry_rate", 0))
    assert retry is not None
    if retry >= 1:
        raise PlanMarginError(f"{where}.retry_rate: use a share like 0.05 for 5%")
    return Feature(name=name, calls=calls, retry_rate=retry, description=str(data.get("description", "")))


def _plan(name: str, data: dict[str, Any], features: dict[str, Feature]) -> Plan:
    where = f"plans.{name}"
    _unknown(where, data, {"price", "limits", "unlimited", "share", "description"})
    price = _num(f"{where}.price", data.get("price"))
    limits: dict[str, float | None] = {}
    for feature, value in _table(f"{where}.limits", data.get("limits")).items():
        if feature not in features:
            raise PlanMarginError(f"{where}.limits: no feature named {feature!r}")
        limits[feature] = _num(f"{where}.limits.{feature}", value)
    unlimited = data.get("unlimited", [])
    if not isinstance(unlimited, list):
        raise PlanMarginError(f"{where}.unlimited: expected a list of feature names")
    for feature in unlimited:
        if feature not in features:
            raise PlanMarginError(f"{where}.unlimited: no feature named {feature!r}")
        if feature in limits:
            raise PlanMarginError(f"{where}: {feature!r} has a limit and is also unlimited")
        limits[feature] = None
    if not limits:
        raise PlanMarginError(
            f'{where}: say what the plan includes with limits = {{ feature = N }} or unlimited = ["feature"]'
        )
    share = _num(f"{where}.share", data.get("share"), allow_none=True)
    return Plan(
        name=name,
        price=price,  # type: ignore[arg-type]
        limits=limits,
        share=share,
        description=str(data.get("description", "")),
    )


def _segment(i: int, data: dict[str, Any], features: dict[str, Feature]) -> Segment:
    where = f"segments[{i}]"
    _unknown(where, data, {"name", "share", "usage", "actions"})
    name = data.get("name") or f"segment {i + 1}"
    share = _num(f"{where}.share", data.get("share"))
    usage = _num(f"{where}.usage", data.get("usage"), allow_none=True)
    actions = {}
    for feature, value in _table(f"{where}.actions", data.get("actions")).items():
        if feature not in features:
            raise PlanMarginError(f"{where}.actions: no feature named {feature!r}")
        actions[feature] = _num(f"{where}.actions.{feature}", value)
    if usage is None and not actions:
        raise PlanMarginError(
            f"{where}: give 'usage' (share of each limit, 1.0 = uses all of it) "
            "or 'actions' (actions per month)"
        )
    return Segment(name=str(name), share=share, usage=usage, actions=actions)  # type: ignore[arg-type]


def parse(data: dict[str, Any]) -> Config:
    _unknown("plan file", data, {"app", "features", "plans", "segments", "prices"})
    app_data = _table("app", data.get("app"))
    _unknown(
        "app",
        app_data,
        {
            "name",
            "currency",
            "target_margin",
            "payment",
            "fixed_monthly",
            "infra_per_user",
            "free_users",
            "paying_users",
        },
    )
    app = App(
        name=str(app_data.get("name", App.name)),
        currency=str(app_data.get("currency", App.currency)),
        target_margin=_percent("app.target_margin", app_data.get("target_margin", App.target_margin)),
        payment=str(app_data.get("payment", App.payment)),
        fixed_monthly=_num("app.fixed_monthly", app_data.get("fixed_monthly", 0)),  # type: ignore[arg-type]
        infra_per_user=_num("app.infra_per_user", app_data.get("infra_per_user", 0)),  # type: ignore[arg-type]
        free_users=_num("app.free_users", app_data.get("free_users", 0)),  # type: ignore[arg-type]
        paying_users=_num("app.paying_users", app_data.get("paying_users"), allow_none=True),
    )
    if app.currency.upper() != "USD":
        raise PlanMarginError("app.currency: only USD is supported for now (model prices are billed in USD)")

    features_data = _table("features", data.get("features"))
    if not features_data:
        raise PlanMarginError("plan file: add at least one [features.NAME] table")
    features = {name: _feature(name, _table(f"features.{name}", f)) for name, f in features_data.items()}

    plans_data = _table("plans", data.get("plans"))
    if not plans_data:
        raise PlanMarginError("plan file: add at least one [plans.NAME] table")
    plans = {name: _plan(name, _table(f"plans.{name}", p), features) for name, p in plans_data.items()}

    raw_segments = data.get("segments")
    if raw_segments is None:
        segments = DEFAULT_SEGMENTS
    else:
        if not isinstance(raw_segments, list) or not raw_segments:
            raise PlanMarginError("segments: expected one or more [[segments]] tables")
        segments = tuple(_segment(i, _table("segments", s), features) for i, s in enumerate(raw_segments))
    total = sum(s.share for s in segments)
    if abs(total - 1.0) > 0.001:
        raise PlanMarginError(f"segments: shares must add up to 1.0, they add up to {total:g}")

    prices = data.get("prices", [])
    if isinstance(prices, str):
        prices = [prices]
    if not isinstance(prices, list) or not all(isinstance(p, str) for p in prices):
        raise PlanMarginError("prices: expected a path or a list of paths to prices files")

    return Config(app=app, features=features, plans=plans, segments=segments, prices=tuple(prices))


def load(path: str | Path) -> Config:
    path = Path(path)
    try:
        data = _toml.load_path(path)
    except FileNotFoundError:
        raise PlanMarginError(f"plan file not found: {path}") from None
    except _toml.TOMLDecodeError as exc:
        raise PlanMarginError(f"{path}: invalid TOML: {exc}") from None
    config = parse(data)
    # Prices files named inside the plan file are relative to the plan file.
    resolved = tuple(str((path.parent / p).resolve()) for p in config.prices)
    return Config(config.app, config.features, config.plans, config.segments, resolved)
