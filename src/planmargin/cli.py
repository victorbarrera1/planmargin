"""Command line interface: ``planmargin <command> ...``."""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections.abc import Sequence
from importlib import resources
from pathlib import Path

from planmargin import __version__, config, costing, logs, prices, report
from planmargin.errors import PlanMarginError

EXIT_OK = 0
EXIT_BELOW_TARGET = 1
EXIT_INPUT = 2


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):  # pragma: no cover - detached streams
                pass


def _style(args: argparse.Namespace) -> report.Style:
    return report.Style(report.use_color(sys.stdout, args.color))


def _book(paths: Sequence[str]) -> prices.PriceBook:
    return prices.load(list(paths))


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.path)
    if target.exists() and not args.force:
        raise PlanMarginError(f"{target} already exists (use --force to replace it)")
    sample = resources.files("planmargin").joinpath("data/plan.toml").read_text(encoding="utf-8")
    target.write_text(sample, encoding="utf-8")
    print(f"wrote {target}. Edit it, then run: planmargin check {target}")
    return EXIT_OK


def cmd_check(args: argparse.Namespace) -> int:
    cfg = config.load(args.plan)
    book = _book(list(cfg.prices) + list(args.prices))
    if args.target is not None:
        cfg = config.Config(
            app=config.App(**{**cfg.app.__dict__, "target_margin": args.target}),
            features=cfg.features,
            plans=cfg.plans,
            segments=cfg.segments,
            prices=cfg.prices,
        )
    result = costing.analyse(cfg, book)
    stale = _stale_note(book, cfg, args.stale_days)
    if stale:
        result.warnings.append(stale)
    if args.format == "json":
        report.write(report.as_json(result))
    elif args.format == "markdown":
        report.write(report.markdown(result))
    else:
        report.write(report.text(result, _style(args)))
    if args.fail_under is not None:
        worst = result.worst_limit_margin
        if worst is not None and worst < args.fail_under:
            print(
                f"planmargin: a plan is below {args.fail_under:g}% margin at its limits",
                file=sys.stderr,
            )
            return EXIT_BELOW_TARGET
    return EXIT_OK


def _stale_note(book: prices.PriceBook, cfg: config.Config, days: int) -> str | None:
    used = {c.model for f in cfg.features.values() for c in f.calls}
    old = [name for kind, name, _ in book.stale(dt.date.today(), days) if kind == "model" and name in used]
    if not old:
        return None
    return (
        f"prices for {', '.join(old)} were read more than {days} days ago; "
        "check them and pass --prices with fresh numbers"
    )


def cmd_logs(args: argparse.Namespace) -> int:
    book = _book(args.prices)
    plan_prices: dict[str, float] = {}
    percent = fixed = infra = 0.0
    if args.plan:
        cfg = config.load(args.plan)
        book = _book(list(cfg.prices) + list(args.prices))
        plan_prices = {name: p.price for name, p in cfg.plans.items()}
        fee = book.payment(cfg.app.payment)
        percent, fixed, infra = fee.percent, fee.fixed, cfg.app.infra_per_user
    records: list[logs.Record] = []
    for path in args.logs:
        records += logs.read(path)
    result = logs.analyse(
        records,
        book,
        plan_prices=plan_prices,
        payment_percent=percent,
        payment_fixed=fixed,
        infra_per_user=infra,
        month=args.month,
    )
    if args.format == "json":
        report.write(report.as_json(result))
    elif args.format == "markdown":
        report.write(report.logs_markdown(result, top=args.top))
    else:
        report.write(report.logs_text(result, _style(args), top=args.top))
    if result.unpriced and not args.allow_unpriced:
        print(
            "planmargin: some calls use models with no price, so the totals are too low. "
            "Add those models with --prices, or pass --allow-unpriced.",
            file=sys.stderr,
        )
        return EXIT_INPUT
    if args.fail_on_loss and result.losing:
        return EXIT_BELOW_TARGET
    return EXIT_OK


def cmd_prices(args: argparse.Namespace) -> int:
    book = _book(args.prices)
    style = _style(args)
    today = dt.date.today()
    stale = {(k, n) for k, n, _ in book.stale(today, args.stale_days)}
    rows = []
    for name, m in sorted(book.models.items()):
        if args.filter and args.filter.lower() not in name.lower():
            continue
        age = "never" if m.as_of is None else m.as_of.isoformat()
        flag = ("stale", "stale") if ("model", name) in stale else ("", "")
        if flag[0]:
            flag = (style.yellow("stale"), "stale")
        cached = "-" if m.rates.cached_input is None else f"{m.rates.cached_input:g}"
        rows.append(
            [
                (name, name),
                (m.provider, m.provider),
                (f"{m.rates.input:g}", f"{m.rates.input:g}"),
                (cached, cached),
                (f"{m.rates.output:g}", f"{m.rates.output:g}"),
                (age, age),
                flag,
            ]
        )
    print(style.bold("Model prices") + style.dim(" (USD per 1M tokens)"))
    print(
        "\n".join(report._table(style, ["model", "provider", "input", "cached", "output", "as of", ""], rows))
    )
    if args.sources:
        print()
        for name, m in sorted(book.models.items()):
            if not args.filter or args.filter.lower() in name.lower():
                print(f"  {name}: {m.source or '(no source)'}")
    if stale and args.strict:
        print(
            f"planmargin: {len(stale)} price entries are older than {args.stale_days} days", file=sys.stderr
        )
        return EXIT_BELOW_TARGET
    return EXIT_OK


def cmd_cost(args: argparse.Namespace) -> int:
    book = _book(args.prices)
    tools = {}
    for item in args.tool:
        name, _, count = item.partition("=")
        try:
            tools[name] = float(count or 1)
        except ValueError:
            raise PlanMarginError(f"--tool expects NAME=COUNT, got {item!r}") from None
    call = config.Call(
        model=args.model,
        input=args.input,
        cached_input=args.cached,
        cache_write=args.cache_write,
        output=args.output,
        count=args.calls,
        tools=tools,
    )
    cost = costing.call_cost(call, book)
    parts = f"{report.money(cost.tokens)} tokens, {report.money(cost.tools)} tools"
    print(f"{report.money(cost.total)} per action ({parts})")
    if args.per_month:
        print(f"{report.money(cost.total * args.per_month)} for {args.per_month:g} actions a month")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="planmargin",
        description="Find out what serving your AI app costs and what to charge for it.",
    )
    parser.add_argument("--version", action="version", version=f"planmargin {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--prices",
            action="append",
            default=[],
            metavar="FILE",
            help="extra prices file (TOML) merged over the bundled one; repeatable",
        )
        p.add_argument("--color", choices=["auto", "always", "never"], default="auto")

    p = sub.add_parser("init", help="write a starter plan.toml")
    p.add_argument("path", nargs="?", default="plan.toml")
    p.add_argument("--force", action="store_true", help="replace the file if it exists")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("check", help="margin per plan and per kind of user, from a plan file")
    p.add_argument("plan", help="plan file (TOML)")
    p.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    p.add_argument("--target", type=float, help="target margin in percent (overrides the plan file)")
    p.add_argument(
        "--fail-under",
        type=float,
        metavar="PCT",
        help="exit 1 if any paid plan's margin at its limits is below PCT (for CI)",
    )
    p.add_argument("--stale-days", type=int, default=90, help="warn about prices older than this")
    common(p)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("logs", help="real cost per user from usage logs (JSONL or CSV)")
    p.add_argument("logs", nargs="+", help="log files")
    p.add_argument("--plan", help="plan file, to compare each user's cost with what they pay")
    p.add_argument("--month", help="only this month (YYYY-MM)")
    p.add_argument("--top", type=int, default=10, help="rows to show")
    p.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    p.add_argument("--fail-on-loss", action="store_true", help="exit 1 if any user costs more than they pay")
    p.add_argument("--allow-unpriced", action="store_true", help="don't fail on models with no price")
    common(p)
    p.set_defaults(func=cmd_logs)

    p = sub.add_parser("prices", help="list prices, their sources and their age")
    p.add_argument("filter", nargs="?", help="only models whose name contains this")
    p.add_argument("--stale-days", type=int, default=90)
    p.add_argument("--sources", action="store_true", help="print where each price came from")
    p.add_argument("--strict", action="store_true", help="exit 1 if any price is stale")
    common(p)
    p.set_defaults(func=cmd_prices)

    p = sub.add_parser("cost", help="cost of a single action")
    p.add_argument("--model", required=True)
    p.add_argument("--input", type=float, default=0, help="uncached input tokens")
    p.add_argument("--cached", type=float, default=0, help="input tokens read from cache")
    p.add_argument("--cache-write", type=float, default=0, help="input tokens written to cache")
    p.add_argument("--output", type=float, default=0, help="output tokens (with reasoning)")
    p.add_argument("--calls", type=float, default=1, help="model calls per action")
    p.add_argument("--tool", action="append", default=[], metavar="NAME=COUNT")
    p.add_argument("--per-month", type=float, help="also show the cost of this many actions")
    common(p)
    p.set_defaults(func=cmd_cost)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PlanMarginError as exc:
        print(f"planmargin: {exc}", file=sys.stderr)
        return EXIT_INPUT
