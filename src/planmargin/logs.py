"""Turn real usage logs into cost per user per month.

Each log line is one model call. Lines can come straight from the usage
objects the OpenAI, Anthropic and Gemini SDKs return, with a user id (and,
optionally, the plan that user pays for) added next to them. JSON Lines and
CSV are both read.

The point is to count every billed token, including the ones simple trackers
miss: prompt-cache reads and writes, tool calls such as web search, and
reasoning tokens that some APIs report apart from the visible output.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from planmargin.errors import PlanMarginError
from planmargin.prices import PER_MILLION, PriceBook

USER_KEYS = ("user", "user_id", "customer", "customer_id", "account", "end_user")
MODEL_KEYS = ("model", "model_id", "modelVersion")
TIME_KEYS = ("timestamp", "ts", "time", "created_at", "created", "date")
PLAN_KEYS = ("plan", "tier")


@dataclass(frozen=True)
class Record:
    user: str
    model: str
    month: str
    input: float
    cached_input: float
    cache_write: float
    output: float
    tools: dict[str, float]
    plan: str | None = None


def _first(data: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def _n(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise PlanMarginError(f"expected a token count, got {value!r}") from None
    if math.isnan(number) or number < 0:
        raise PlanMarginError(f"expected a token count, got {value!r}")
    return number


def _month(value: Any) -> str:
    if value in (None, ""):
        return "unknown"
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.replace(".", "", 1).isdigit()):
        seconds = float(value)
        if seconds > 1e11:  # milliseconds
            seconds /= 1000
        return dt.datetime.fromtimestamp(seconds, tz=dt.timezone.utc).strftime("%Y-%m")
    text = str(value).strip()
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%Y-%m")
    except ValueError:
        if len(text) >= 7 and text[4] == "-":
            return text[:7]
        raise PlanMarginError(f"can't read the date {value!r}; use ISO 8601 or a Unix time") from None


def _usage(data: dict[str, Any]) -> dict[str, Any]:
    for key in ("usage", "usageMetadata", "usage_metadata"):
        if isinstance(data.get(key), dict):
            return data[key]
    return data


def normalise(data: dict[str, Any], default_tool: dict[str, str] | None = None) -> Record:
    """Read one log line in any of the supported shapes."""
    user = _first(data, USER_KEYS)
    if user is None:
        raise PlanMarginError(f"no user id; add one of: {', '.join(USER_KEYS)}")
    model = _first(data, MODEL_KEYS)
    if model is None:
        model = _first(_usage(data), MODEL_KEYS)
    if model is None:
        raise PlanMarginError("no model name; add a 'model' field")
    u = _usage(data)
    tools: dict[str, float] = {}

    if "cache_read_input_tokens" in u or "cache_creation_input_tokens" in u:
        # Anthropic: input_tokens excludes cache reads and writes.
        inp = _n(u.get("input_tokens"))
        cached = _n(u.get("cache_read_input_tokens"))
        write = _n(u.get("cache_creation_input_tokens"))
        out = _n(u.get("output_tokens"))
        searches = _n((u.get("server_tool_use") or {}).get("web_search_requests"))
        if searches:
            tools["anthropic-web-search"] = searches
    elif "promptTokenCount" in u:
        # Gemini: prompt count includes cached tokens; thinking is billed as output.
        prompt = _n(u.get("promptTokenCount"))
        cached = _n(u.get("cachedContentTokenCount"))
        inp = max(prompt - cached, 0.0)
        write = 0.0
        out = _n(u.get("candidatesTokenCount")) + _n(u.get("thoughtsTokenCount"))
    elif "prompt_tokens" in u:
        # OpenAI Chat Completions: prompt_tokens includes cached tokens.
        prompt = _n(u.get("prompt_tokens"))
        cached = _n((u.get("prompt_tokens_details") or {}).get("cached_tokens"))
        inp = max(prompt - cached, 0.0)
        write = 0.0
        out = _n(u.get("completion_tokens"))
    elif "input_tokens_details" in u:
        # OpenAI Responses API: input_tokens includes cached tokens.
        prompt = _n(u.get("input_tokens"))
        cached = _n((u.get("input_tokens_details") or {}).get("cached_tokens"))
        inp = max(prompt - cached, 0.0)
        write = 0.0
        out = _n(u.get("output_tokens"))
    else:
        # Plain shape: input / cached_input / cache_write / output.
        inp = _n(_first(u, ("input", "input_tokens")))
        cached = _n(_first(u, ("cached_input", "cached_input_tokens")))
        write = _n(_first(u, ("cache_write", "cache_write_tokens")))
        out = _n(_first(u, ("output", "output_tokens")))

    for key, value in (data.get("tools") or {}).items():
        tools[key] = tools.get(key, 0.0) + _n(value)
    if "web_searches" in data and data["web_searches"] not in (None, ""):
        name = (default_tool or {}).get("web_search", "anthropic-web-search")
        tools[name] = tools.get(name, 0.0) + _n(data["web_searches"])

    plan = _first(data, PLAN_KEYS)
    return Record(
        user=str(user),
        model=str(model),
        month=_month(_first(data, TIME_KEYS)),
        input=inp,
        cached_input=cached,
        cache_write=write,
        output=out,
        tools=tools,
        plan=None if plan is None else str(plan),
    )


def _csv_rows(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            tools = {}
            for key in list(row):
                if key and key.startswith("tool:"):
                    tools[key[5:]] = row.pop(key)
            data: dict[str, Any] = dict(row)
            if tools:
                data["tools"] = tools
            yield data


def _jsonl_rows(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8-sig") as handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PlanMarginError(f"{path}:{number}: not valid JSON ({exc.msg})") from None
            if not isinstance(data, dict):
                raise PlanMarginError(f"{path}:{number}: each line must be a JSON object")
            yield data


def read(path: str | Path) -> list[Record]:
    path = Path(path)
    if not path.exists():
        raise PlanMarginError(f"log file not found: {path}")
    rows = _csv_rows(path) if path.suffix.lower() == ".csv" else _jsonl_rows(path)
    records = []
    for i, row in enumerate(rows, 1):
        try:
            records.append(normalise(row))
        except PlanMarginError as exc:
            raise PlanMarginError(f"{path}: record {i}: {exc}") from None
    return records


@dataclass
class UserMonth:
    user: str
    month: str
    calls: int = 0
    cost: float = 0.0
    plan: str | None = None
    price: float | None = None
    margin: float | None = None


@dataclass
class LogReport:
    user_months: list[UserMonth]
    calls: int
    total_cost: float
    unpriced: dict[str, int] = field(default_factory=dict)
    cost_by_model: dict[str, float] = field(default_factory=dict)
    cost_by_kind: dict[str, float] = field(default_factory=dict)

    def percentile(self, q: float) -> float:
        costs = sorted(u.cost for u in self.user_months)
        if not costs:
            return 0.0
        k = (len(costs) - 1) * q
        lo, hi = math.floor(k), math.ceil(k)
        return costs[lo] + (costs[hi] - costs[lo]) * (k - lo)

    @property
    def losing(self) -> list[UserMonth]:
        rows = [u for u in self.user_months if u.margin is not None and u.margin < 0]
        return sorted(rows, key=lambda u: u.margin or 0)


def analyse(
    records: list[Record],
    book: PriceBook,
    plan_prices: dict[str, float] | None = None,
    payment_percent: float = 0.0,
    payment_fixed: float = 0.0,
    infra_per_user: float = 0.0,
    month: str | None = None,
) -> LogReport:
    groups: dict[tuple[str, str], UserMonth] = {}
    unpriced: dict[str, int] = defaultdict(int)
    by_model: dict[str, float] = defaultdict(float)
    by_kind: dict[str, float] = defaultdict(float)
    calls = 0
    total = 0.0
    for r in records:
        if month and r.month != month:
            continue
        calls += 1
        key = (r.user, r.month)
        row = groups.setdefault(key, UserMonth(user=r.user, month=r.month))
        row.calls += 1
        if r.plan:
            row.plan = r.plan
        if r.model not in book.models:
            unpriced[r.model] += 1
            continue
        rates = book.models[r.model].rates_for(r.input + r.cached_input + r.cache_write)
        parts = {
            "input": r.input * rates.input / PER_MILLION,
            "cached input": r.cached_input * rates.cached() / PER_MILLION,
            "cache writes": r.cache_write * rates.write() / PER_MILLION,
            "output": r.output * rates.output / PER_MILLION,
            "tools": sum(book.tool(t).per_call * n for t, n in r.tools.items()),
        }
        cost = sum(parts.values())
        for kind, value in parts.items():
            by_kind[kind] += value
        by_model[r.model] += cost
        row.cost += cost
        total += cost

    for row in groups.values():
        if row.plan and plan_prices and row.plan in plan_prices:
            price = plan_prices[row.plan]
            row.price = price
            if price > 0:
                fee = price * payment_percent / 100 + payment_fixed
                row.margin = (price - fee - infra_per_user - row.cost) / price * 100

    rows = sorted(groups.values(), key=lambda u: (-u.cost, u.user, u.month))
    return LogReport(
        user_months=rows,
        calls=calls,
        total_cost=total,
        unpriced=dict(unpriced),
        cost_by_model=dict(by_model),
        cost_by_kind=dict(by_kind),
    )
