"""Render analysis results as a terminal table, Markdown or JSON."""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import asdict
from typing import Any, TextIO

from planmargin.costing import PlanResult, Report
from planmargin.logs import LogReport


class Style:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.enabled else text

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)


def use_color(stream: TextIO, choice: str = "auto") -> bool:
    if choice == "always":
        return True
    if choice == "never" or os.environ.get("NO_COLOR"):
        return False
    return hasattr(stream, "isatty") and stream.isatty()


def money(value: float | None, digits: int | None = None) -> str:
    if value is None:
        return "-"
    if digits is None:
        digits = 2 if abs(value) >= 1 or value == 0 else 4
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.{digits}f}"


def pct(value: float | None) -> str:
    if value is None:
        return "-"
    if value == -math.inf:
        return "unbounded"
    return f"{value:.0f}%"


def _margin_cell(style: Style, value: float | None, target: float) -> str:
    text = pct(value)
    if value is None:
        return text
    if value < 0:
        return style.red(text)
    if value < target:
        return style.yellow(text)
    return style.green(text)


def _pad(text: str, width: int, plain: str | None = None, right: bool = False) -> str:
    plain = text if plain is None else plain
    gap = " " * max(width - len(plain), 0)
    return gap + text if right else text + gap


def _table(
    style: Style, headers: list[str], rows: list[list[tuple[str, str]]], indent: str = "  "
) -> list[str]:
    """rows hold (styled, plain) pairs so ANSI codes don't break alignment."""
    widths = [len(h) for h in headers]
    for row in rows:
        for i, (_, plain) in enumerate(row):
            widths[i] = max(widths[i], len(plain))
    lines = [indent + "  ".join(style.dim(_pad(h, widths[i], right=i > 0)) for i, h in enumerate(headers))]
    for row in rows:
        cells = [_pad(styled, widths[i], plain, right=i > 0) for i, (styled, plain) in enumerate(row)]
        lines.append(indent + "  ".join(cells))
    return lines


def _plain(text: str) -> tuple[str, str]:
    return (text, text)


def _styled(style: Style, value: float | None, target: float) -> tuple[str, str]:
    return (_margin_cell(style, value, target), pct(value))


def _limit_margin(p: PlanResult) -> float | None:
    if p.unbounded and p.price > 0:
        return -math.inf
    return p.limit_margin


def _advice(r: Report) -> list[str]:
    out = []
    for p in r.plans:
        if p.price <= 0 or p.limit_margin is None or p.limit_margin >= r.target_margin:
            continue
        options = []
        if p.target_price is not None:
            options.append(f"charge {money(p.target_price)}")
        if p.suggested_limits:
            limits = ", ".join(f"{f} {n}" for f, n in p.suggested_limits.items())
            options.append(f"or lower the limit to {limits}")
        if options:
            out.append(f"{p.name}: to keep {r.target_margin:g}% at the limit, " + " ".join(options))
    return out


def text(r: Report, style: Style) -> str:
    lines: list[str] = []
    lines.append(
        style.bold(f"planmargin · {r.app_name}")
        + style.dim(f" · target margin {r.target_margin:g}% · payments {r.payment}")
    )
    lines.append("")
    lines.append(style.bold("Cost of one action"))
    rows = [[_plain(name), _plain(money(cost))] for name, cost in r.unit_costs.items()]
    lines += _table(style, ["feature", "cost"], rows)
    lines.append("")

    seg_names = [s.name for s in r.plans[0].segments] if r.plans else []
    headers = ["plan", "price"] + seg_names + ["at limit", f"price for {r.target_margin:g}%"]
    rows = []
    for p in r.plans:
        row = [_plain(p.name), _plain(money(p.price))]
        for s in p.segments:
            row.append(_styled(style, s.margin, r.target_margin))
        row.append(_styled(style, _limit_margin(p), r.target_margin))
        row.append(_plain(money(p.target_price) if p.price > 0 else "-"))
        rows.append(row)
    lines.append(style.bold("Margin per user") + style.dim(" (after model costs, payment fees and infra)"))
    lines += _table(style, headers, rows)
    lines.append("")

    advice = _advice(r)
    if r.warnings or advice:
        lines.append(style.bold("What to look at"))
        for w in r.warnings:
            lines.append("  " + style.red("!") + " " + w)
        for a in advice:
            lines.append("  " + style.cyan("→") + " " + a)
        lines.append("")

    lines.append(style.bold("Totals"))
    fixed = f"{money(r.fixed_monthly)} fixed"
    if r.free_users:
        fixed += f" + {money(r.free_tier_cost)} for {r.free_users:g} free users"
    lines.append(f"  monthly costs     {fixed}")
    if r.break_even_users is None:
        lines.append("  break-even        " + style.red("never (paying users don't cover their own cost)"))
    else:
        lines.append(f"  break-even        {r.break_even_users:g} paying users")
    if r.monthly_profit is not None:
        value = money(r.monthly_profit)
        value = style.green(value) if r.monthly_profit >= 0 else style.red(value)
        lines.append(f"  with {r.paying_users:g} paying    {value} per month")
    return "\n".join(lines) + "\n"


def markdown(r: Report) -> str:
    lines = [f"### planmargin: {r.app_name}", ""]
    lines.append(f"Target margin **{r.target_margin:g}%** · payments `{r.payment}`")
    lines.append("")
    lines.append("| feature | cost of one action |")
    lines.append("|---|---:|")
    for name, cost in r.unit_costs.items():
        lines.append(f"| {name} | {money(cost)} |")
    lines.append("")
    seg_names = [s.name for s in r.plans[0].segments] if r.plans else []
    head = ["plan", "price"] + seg_names + ["at limit", f"price for {r.target_margin:g}%"]
    lines.append("| " + " | ".join(head) + " |")
    lines.append("|" + "|".join(["---"] + ["---:"] * (len(head) - 1)) + "|")
    for p in r.plans:
        cells = [p.name, money(p.price)] + [pct(s.margin) for s in p.segments]
        cells += [pct(_limit_margin(p)), money(p.target_price) if p.price > 0 else "-"]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    notes = list(r.warnings) + _advice(r)
    if notes:
        lines += [f"- {n}" for n in notes]
        lines.append("")
    be = "never" if r.break_even_users is None else f"{r.break_even_users:g} paying users"
    lines.append(f"Break-even: **{be}**")
    return "\n".join(lines) + "\n"


def _jsonable(value: Any) -> Any:
    if isinstance(value, float) and (math.isinf(value) or math.isnan(value)):
        return None
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def as_json(obj: Any) -> str:
    return json.dumps(_jsonable(asdict(obj)), indent=2, ensure_ascii=False) + "\n"


def logs_text(r: LogReport, style: Style, top: int = 10) -> str:
    lines = [style.bold("planmargin · usage logs"), ""]
    months = sorted({u.month for u in r.user_months})
    lines.append(
        f"  {r.calls} calls · {len({u.user for u in r.user_months})} users · "
        f"months {', '.join(months) or '-'} · model spend {money(r.total_cost)}"
    )
    lines.append("")
    if r.unpriced:
        lines.append(
            style.red("  ! calls with no price (not counted): ")
            + ", ".join(f"{m} ×{n}" for m, n in sorted(r.unpriced.items()))
        )
        lines.append("")
    if r.cost_by_kind:
        lines.append(style.bold("Where the money goes"))
        total = r.total_cost or 1
        rows = [
            [_plain(k), _plain(money(v)), _plain(f"{v / total * 100:.0f}%")]
            for k, v in sorted(r.cost_by_kind.items(), key=lambda kv: -kv[1])
            if v > 0
        ]
        lines += _table(style, ["part", "cost", "share"], rows)
        lines.append("")
    lines.append(style.bold("Cost per user per month"))
    rows = [
        [_plain(label), _plain(money(r.percentile(q)))]
        for label, q in (("median", 0.5), ("p90", 0.9), ("p99", 0.99), ("max", 1.0))
    ]
    lines += _table(style, ["", "cost"], rows)
    lines.append("")
    losing = r.losing
    if losing:
        lines.append(style.bold(style.red(f"Users who cost more than they pay ({len(losing)})")))
        rows = [
            [
                _plain(u.user),
                _plain(u.month),
                _plain(u.plan or "-"),
                _plain(money(u.price)),
                _plain(money(u.cost)),
                (style.red(pct(u.margin)), pct(u.margin)),
            ]
            for u in losing[:top]
        ]
        lines += _table(style, ["user", "month", "plan", "price", "cost", "margin"], rows)
    else:
        lines.append(style.bold("Top users by cost"))
        rows = [
            [
                _plain(u.user),
                _plain(u.month),
                _plain(u.plan or "-"),
                _plain(money(u.cost)),
                _plain(pct(u.margin)),
            ]
            for u in r.user_months[:top]
        ]
        lines += _table(style, ["user", "month", "plan", "cost", "margin"], rows)
    return "\n".join(lines) + "\n"


def logs_markdown(r: LogReport, top: int = 10) -> str:
    lines = ["### planmargin: usage logs", ""]
    lines.append(f"{r.calls} calls, model spend **{money(r.total_cost)}**")
    lines.append("")
    lines.append("| | cost per user per month |")
    lines.append("|---|---:|")
    for label, q in (("median", 0.5), ("p90", 0.9), ("p99", 0.99), ("max", 1.0)):
        lines.append(f"| {label} | {money(r.percentile(q))} |")
    if r.unpriced:
        lines.append("")
        lines.append(
            "Calls with no price (not counted): "
            + ", ".join(f"`{m}` ×{n}" for m, n in sorted(r.unpriced.items()))
        )
    if r.losing:
        lines.append("")
        lines.append("| user | month | plan | price | cost | margin |")
        lines.append("|---|---|---|---:|---:|---:|")
        for u in r.losing[:top]:
            plan = u.plan or "-"
            lines.append(
                f"| {u.user} | {u.month} | {plan} | {money(u.price)} | {money(u.cost)} | {pct(u.margin)} |"
            )
    return "\n".join(lines) + "\n"


def write(text_out: str, stream: TextIO | None = None) -> None:
    (stream or sys.stdout).write(text_out)
