from __future__ import annotations

import math

import pytest

from planmargin import config, costing, prices
from planmargin.errors import PlanMarginError


def plan_file(**app):
    return config.parse(
        {
            "app": {"target_margin": 70, "payment": "card", **app},
            "features": {
                "ask": {
                    "retry_rate": 0.1,
                    "calls": [
                        {
                            "model": "m-big",
                            "input": 10000,
                            "cached_input": 5000,
                            "output": 1000,
                            "tools": {"search": 1},
                        }
                    ],
                }
            },
            "plans": {
                "free": {"price": 0, "limits": {"ask": 10}},
                "pro": {"price": 10, "limits": {"ask": 300}},
            },
            "segments": [
                {"name": "light", "share": 0.5, "usage": 0.1},
                {"name": "heavy", "share": 0.5, "usage": 1.0},
            ],
        }
    )


def test_call_cost_counts_every_kind_of_token(book):
    call = config.Call(
        model="m-big",
        input=1_000_000,
        cached_input=1_000_000,
        cache_write=1_000_000,
        output=1_000_000,
        tools={"search": 2},
    )
    cost = costing.call_cost(call, book)
    assert cost.tokens == pytest.approx(2.0 + 0.1 + 2.5 + 10.0)
    assert cost.tools == pytest.approx(0.02)


def test_call_count_multiplies(book):
    one = costing.call_cost(config.Call(model="m-big", input=1000), book).total
    four = costing.call_cost(config.Call(model="m-big", input=1000, count=4), book).total
    assert four == pytest.approx(4 * one)


def test_long_context_uses_whole_prompt(book):
    cost = costing.call_cost(config.Call(model="m-small", input=600, cached_input=600), book)
    assert cost.tokens == pytest.approx(1200 * 1.0 / 1e6)


def test_action_cost_includes_retries(book):
    cfg = plan_file()
    # 10k*2 + 5k*0.1 + 1k*10 = 30.5k$/1e6 -> 0.0305 + 0.01 search = 0.0405, * 1.1
    assert costing.action_cost(cfg.features["ask"], book) == pytest.approx(0.0405 * 1.1)


def test_margin_at_limit_and_target_price(book):
    report = costing.analyse(plan_file(), book)
    pro = next(p for p in report.plans if p.name == "pro")
    unit = 0.0405 * 1.1
    fee = 10 * 0.03 + 0.30
    assert pro.limit_cost == pytest.approx(300 * unit)
    assert pro.limit_margin == pytest.approx((10 - fee - 300 * unit) / 10 * 100)
    assert pro.target_price == pytest.approx((0.30 + 300 * unit) / (1 - 0.70 - 0.03))
    assert pro.limit_margin < 0
    assert any("loses money" in w for w in report.warnings)


def test_suggested_limit_hits_the_target(book):
    report = costing.analyse(plan_file(), book)
    pro = next(p for p in report.plans if p.name == "pro")
    n = pro.suggested_limits["ask"]
    unit = report.unit_costs["ask"]
    fee = 10 * 0.03 + 0.30
    assert (10 - fee - n * unit) / 10 >= 0.70
    assert (10 - fee - (n + 1) * unit) / 10 < 0.70


def test_segments_weight_the_blended_margin(book):
    report = costing.analyse(plan_file(), book)
    pro = next(p for p in report.plans if p.name == "pro")
    assert pro.blended_cost == pytest.approx(
        0.5 * 30 * report.unit_costs["ask"] + 0.5 * 300 * report.unit_costs["ask"]
    )
    assert pro.segments[0].margin > pro.segments[1].margin


def test_free_users_add_to_fixed_costs_and_break_even(book):
    report = costing.analyse(plan_file(free_users=100, fixed_monthly=50, paying_users=10), book)
    unit = report.unit_costs["ask"]
    free_user = 0.5 * 1 * unit + 0.5 * 10 * unit
    assert report.free_tier_cost == pytest.approx(100 * free_user)


def test_never_breaks_even_when_users_lose_money(book):
    cfg = config.parse(
        {
            "app": {"payment": "flat", "fixed_monthly": 25},
            "features": {"a": {"calls": [{"model": "m-big", "output": 100000}]}},  # $1 per action
            "plans": {"p": {"price": 5, "limits": {"a": 10}}},
            "segments": [{"name": "all", "share": 1, "usage": 1}],
        }
    )
    report = costing.analyse(cfg, book)
    assert report.break_even_users is None


def test_break_even_is_rounded_up(book):
    cfg = config.parse(
        {
            "app": {"payment": "flat", "fixed_monthly": 25},
            "features": {"a": {"calls": [{"model": "m-big", "output": 100000}]}},  # $1 per action
            "plans": {"p": {"price": 10, "limits": {"a": 2}}},
            "segments": [{"name": "all", "share": 1, "usage": 1}],
        }
    )
    report = costing.analyse(cfg, book)
    assert report.break_even_users == math.ceil(25 / 8)


def test_unlimited_plan_warns_and_needs_absolute_segments(book):
    data = {
        "app": {"payment": "flat"},
        "features": {"a": {"calls": [{"model": "m-big", "output": 1000}]}},
        "plans": {"p": {"price": 10, "unlimited": ["a"]}},
    }
    with pytest.raises(PlanMarginError, match="no limit"):
        costing.analyse(config.parse(data), book)
    data["segments"] = [{"name": "all", "share": 1, "actions": {"a": 50}}]
    report = costing.analyse(config.parse(data), book)
    assert report.plans[0].limit_margin is None
    assert report.worst_limit_margin == -math.inf
    assert any("no limit" in w for w in report.warnings)


def test_segment_actions_are_capped_at_the_limit(book):
    cfg = config.parse(
        {
            "app": {"payment": "flat"},
            "features": {"a": {"calls": [{"model": "m-big", "output": 100000}]}},
            "plans": {"p": {"price": 10, "limits": {"a": 3}}},
            "segments": [{"name": "all", "share": 1, "actions": {"a": 50}}],
        }
    )
    report = costing.analyse(cfg, book)
    assert report.plans[0].blended_cost == pytest.approx(3.0)


def test_impossible_target_after_fees(book):
    report = costing.analyse(plan_file(target_margin=98), book)
    assert any("impossible" in w for w in report.warnings)


def test_example_plan_end_to_end(example_plan):
    cfg = config.load(example_plan)
    report = costing.analyse(cfg, prices.load(list(cfg.prices)))
    names = [p.name for p in report.plans]
    assert names == ["free", "pro", "business"]
    pro = report.plans[1]
    assert pro.limit_margin is not None and pro.limit_margin < 0
    assert pro.target_price is not None and pro.target_price > pro.price
