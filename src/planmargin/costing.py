"""The money math: what one action costs, what each kind of user costs, and
what each plan leaves you after model bills, payment fees and infrastructure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from planmargin.config import Call, Config, Feature, Plan, Segment
from planmargin.errors import PlanMarginError
from planmargin.prices import PER_MILLION, PriceBook


@dataclass(frozen=True)
class CallCost:
    model: str
    tokens: float
    tools: float
    retries: float = 0.0

    @property
    def total(self) -> float:
        return self.tokens + self.tools + self.retries


def call_cost(call: Call, book: PriceBook) -> CallCost:
    model = book.model(call.model)
    prompt = call.input + call.cached_input + call.cache_write
    r = model.rates_for(prompt)
    tokens = (
        call.input * r.input
        + call.cached_input * r.cached()
        + call.cache_write * r.write()
        + call.output * r.output
    ) / PER_MILLION
    tools = sum(book.tool(name).per_call * uses for name, uses in call.tools.items())
    return CallCost(model=call.model, tokens=tokens * call.count, tools=tools * call.count)


def action_cost(feature: Feature, book: PriceBook) -> float:
    """Expected cost of one action, counting calls repeated after errors."""
    base = sum(call_cost(c, book).total for c in feature.calls)
    return base * (1 + feature.retry_rate)


@dataclass(frozen=True)
class Usage:
    """How many actions of each feature one user runs in a month."""

    actions: dict[str, float]
    unbounded: tuple[str, ...] = ()

    def cost(self, unit: dict[str, float]) -> float:
        return sum(unit[f] * n for f, n in self.actions.items())


def segment_usage(plan: Plan, segment: Segment) -> Usage:
    actions: dict[str, float] = {}
    for feature, limit in plan.limits.items():
        if feature in segment.actions:
            wanted = segment.actions[feature]
            actions[feature] = wanted if limit is None else min(wanted, limit)
        elif limit is None:
            raise PlanMarginError(
                f"plan {plan.name!r} has no limit on {feature!r}, so segment "
                f"{segment.name!r} needs actions = {{ {feature} = N }} "
                "(actions per month) instead of a share of the limit"
            )
        else:
            actions[feature] = limit * (segment.usage or 0.0)
    return Usage(actions=actions)


def limit_usage(plan: Plan) -> Usage:
    """A user who spends every limit in full (the worst case you allow)."""
    actions = {f: n for f, n in plan.limits.items() if n is not None}
    unbounded = tuple(f for f, n in plan.limits.items() if n is None)
    return Usage(actions=actions, unbounded=unbounded)


@dataclass
class SegmentResult:
    name: str
    share: float
    model_cost: float
    margin: float | None


@dataclass
class PlanResult:
    name: str
    price: float
    payment_fee: float
    infra: float
    segments: list[SegmentResult]
    blended_cost: float
    blended_margin: float | None
    limit_cost: float | None
    limit_margin: float | None
    unbounded: tuple[str, ...]
    target_price: float | None
    limit_scale: float | None
    suggested_limits: dict[str, int]
    share: float = 0.0

    @property
    def contribution(self) -> float:
        """Money left per average user of this plan after variable costs."""
        return self.price - self.payment_fee - self.infra - self.blended_cost


@dataclass
class Report:
    app_name: str
    currency: str
    target_margin: float
    payment: str
    unit_costs: dict[str, float]
    plans: list[PlanResult]
    fixed_monthly: float
    free_users: float
    free_tier_cost: float
    break_even_users: float | None
    paying_users: float | None
    monthly_profit: float | None
    warnings: list[str] = field(default_factory=list)

    @property
    def worst_limit_margin(self) -> float | None:
        margins = [p.limit_margin for p in self.plans if p.price > 0]
        if any(m is None for m in margins):
            return -math.inf
        return min((m for m in margins if m is not None), default=None)


def margin(price: float, cost: float) -> float | None:
    if price <= 0:
        return None
    return (price - cost) / price * 100


def analyse(config: Config, book: PriceBook) -> Report:
    app = config.app
    fee_model = book.payment(app.payment)
    unit = {name: action_cost(f, book) for name, f in config.features.items()}
    warnings: list[str] = []
    target = app.target_margin / 100

    paid = [p for p in config.plans.values() if not p.free]
    shares = _plan_shares(paid)

    plans: list[PlanResult] = []
    free_cost_per_user = 0.0
    for plan in config.plans.values():
        fee = fee_model.fee(plan.price)
        infra = app.infra_per_user
        segs: list[SegmentResult] = []
        blended = 0.0
        for seg in config.segments:
            cost = segment_usage(plan, seg).cost(unit)
            blended += seg.share * cost
            segs.append(SegmentResult(seg.name, seg.share, cost, margin(plan.price, cost + fee + infra)))
        limit = limit_usage(plan)
        if limit.unbounded:
            limit_cost = None
            limit_margin = None
            if not plan.free:
                warnings.append(
                    f"plan {plan.name!r} has no limit on {', '.join(limit.unbounded)}: "
                    "one heavy user can cost more than the plan earns. Set a limit or sell credits."
                )
        else:
            limit_cost = limit.cost(unit)
            limit_margin = margin(plan.price, limit_cost + fee + infra)

        target_price = None
        scale = None
        suggested: dict[str, int] = {}
        if plan.free:
            free_cost_per_user = blended + infra
        else:
            keep = 1 - target - fee_model.percent / 100
            if keep <= 0:
                warnings.append(
                    f"a {app.target_margin:g}% margin is impossible after a "
                    f"{fee_model.percent:g}% payment fee"
                )
            else:
                if limit_cost is not None:
                    target_price = (fee_model.fixed + infra + limit_cost) / keep
                    budget = plan.price * keep - fee_model.fixed - infra
                    if limit_cost > 0:
                        scale = max(budget, 0.0) / limit_cost
                        for f, n in plan.limits.items():
                            if n is not None:
                                suggested[f] = int(math.floor(n * scale))
            if limit_margin is not None and limit_margin < 0:
                warnings.append(
                    f"plan {plan.name!r} loses money on a user who uses every limit "
                    f"({limit_margin:.0f}% margin)"
                )
            elif limit_margin is not None and limit_margin < app.target_margin:
                warnings.append(
                    f"plan {plan.name!r} is below your {app.target_margin:g}% target "
                    f"for a user at the limit ({limit_margin:.0f}%)"
                )
        plans.append(
            PlanResult(
                name=plan.name,
                price=plan.price,
                payment_fee=fee,
                infra=infra,
                segments=segs,
                blended_cost=blended,
                blended_margin=margin(plan.price, blended + fee + infra),
                limit_cost=limit_cost,
                limit_margin=limit_margin,
                unbounded=limit.unbounded,
                target_price=target_price,
                limit_scale=scale,
                suggested_limits=suggested,
                share=shares.get(plan.name, 0.0),
            )
        )

    free_tier_cost = app.free_users * free_cost_per_user
    if app.free_users and not any(p.free for p in config.plans.values()):
        warnings.append("app.free_users is set but no plan has price = 0; free users are not counted")
        free_tier_cost = 0.0
    monthly_fixed = app.fixed_monthly + free_tier_cost

    contribution = sum(p.share * p.contribution for p in plans if p.price > 0)
    break_even = None
    if monthly_fixed > 0:
        break_even = math.ceil(monthly_fixed / contribution) if contribution > 0 else None
        if contribution <= 0 and paid:
            warnings.append(
                "the average paying user costs more than they pay; no number of users breaks even"
            )
    else:
        break_even = 0 if contribution > 0 else None

    profit = None
    if app.paying_users is not None:
        profit = app.paying_users * contribution - monthly_fixed

    return Report(
        app_name=app.name,
        currency=app.currency,
        target_margin=app.target_margin,
        payment=app.payment,
        unit_costs=unit,
        plans=plans,
        fixed_monthly=app.fixed_monthly,
        free_users=app.free_users,
        free_tier_cost=free_tier_cost,
        break_even_users=break_even,
        paying_users=app.paying_users,
        monthly_profit=profit,
        warnings=warnings,
    )


def _plan_shares(paid: list[Plan]) -> dict[str, float]:
    if not paid:
        return {}
    given = {p.name: p.share for p in paid if p.share is not None}
    missing = [p.name for p in paid if p.share is None]
    if not given:
        return {name: 1 / len(paid) for name in missing}
    total = sum(given.values())
    if missing:
        rest = max(0.0, 1 - total)
        out = dict(given)
        for name in missing:
            out[name] = rest / len(missing)
        return _normalise(out)
    return _normalise(given)


def _normalise(shares: dict[str, float]) -> dict[str, float]:
    total = sum(shares.values())
    if total <= 0:
        return {k: 1 / len(shares) for k in shares}
    return {k: v / total for k, v in shares.items()}
