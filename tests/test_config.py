from __future__ import annotations

import pytest

from planmargin import config
from planmargin.errors import PlanMarginError


def base(**over):
    data = {
        "app": {"target_margin": 60, "payment": "flat"},
        "features": {"ask": {"calls": [{"model": "m-big", "input": 1000, "output": 100}]}},
        "plans": {"pro": {"price": 10, "limits": {"ask": 100}}},
    }
    data.update(over)
    return data


def test_minimal_plan_parses_with_default_segments():
    cfg = config.parse(base())
    assert cfg.app.target_margin == 60
    assert [s.name for s in cfg.segments] == ["light", "typical", "heavy"]
    assert cfg.plans["pro"].limits == {"ask": 100}


def test_example_plan_parses(example_plan):
    cfg = config.load(example_plan)
    assert set(cfg.plans) == {"free", "pro", "business"}


@pytest.mark.parametrize(
    "change, message",
    [
        ({"features": {}}, "at least one"),
        ({"features": {"ask": {"calls": []}}}, "at least one call"),
        ({"features": {"ask": {"calls": [{"input": 1}]}}}, "model"),
        ({"plans": {"pro": {"price": 10}}}, "limits"),
        ({"plans": {"pro": {"price": 10, "limits": {"nope": 1}}}}, "no feature"),
        ({"plans": {"pro": {"price": "ten", "limits": {"ask": 1}}}}, "number"),
        ({"segments": [{"name": "a", "share": 0.5, "usage": 1}]}, "add up"),
        ({"segments": [{"name": "a", "share": 1}]}, "usage"),
        ({"app": {"target_margin": 120}}, "below 100"),
        ({"app": {"currency": "EUR"}}, "USD"),
        ({"app": {"colour": "red"}}, "unknown key"),
    ],
)
def test_bad_plans_get_a_helpful_error(change, message):
    with pytest.raises(PlanMarginError, match=message):
        config.parse(base(**change))


def test_unlimited_feature_is_none():
    cfg = config.parse(base(plans={"pro": {"price": 10, "unlimited": ["ask"]}}))
    assert cfg.plans["pro"].limits == {"ask": None}


def test_retry_rate_must_be_a_share():
    data = base()
    data["features"]["ask"]["retry_rate"] = 5
    with pytest.raises(PlanMarginError, match="0.05"):
        config.parse(data)


def test_prices_paths_are_relative_to_plan_file(tmp_path):
    plan = tmp_path / "plan.toml"
    plan.write_text(
        'prices = "p.toml"\n[features.a]\n[[features.a.calls]]\nmodel = "x"\n'
        "[plans.p]\nprice = 1\nlimits = { a = 1 }\n",
        encoding="utf-8",
    )
    cfg = config.load(plan)
    assert cfg.prices == (str((tmp_path / "p.toml").resolve()),)


def test_invalid_toml_is_reported(tmp_path):
    plan = tmp_path / "plan.toml"
    plan.write_text("[app\n", encoding="utf-8")
    with pytest.raises(PlanMarginError, match="invalid TOML"):
        config.load(plan)
