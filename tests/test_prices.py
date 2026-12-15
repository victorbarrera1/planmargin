from __future__ import annotations

import datetime as dt

import pytest

from planmargin import prices
from planmargin.errors import PlanMarginError


def test_bundled_prices_load_and_have_sources():
    book = prices.bundled()
    assert book.models, "bundled table is empty"
    for name, model in book.models.items():
        assert model.source.startswith("https://"), name
        assert model.as_of is not None, name
        assert model.rates.input >= 0 and model.rates.output >= 0


def test_bundled_has_the_payment_presets():
    book = prices.bundled()
    assert book.payment("stripe-us").fee(10) == pytest.approx(0.59)
    assert book.payment("none").fee(10) == 0


def test_cached_and_write_rates_fall_back_to_input(book):
    small = book.model("m-small")
    assert small.rates.cached() == small.rates.input
    assert small.rates.write() == small.rates.input


def test_long_context_rates_apply_above_threshold(book):
    small = book.model("m-small")
    assert small.rates_for(1000).input == 0.1
    assert small.rates_for(1001).input == 1.0


def test_unknown_model_names_the_known_ones(book):
    with pytest.raises(PlanMarginError, match="m-big"):
        book.model("nope")


def test_negative_price_is_rejected():
    with pytest.raises(PlanMarginError, match="negative"):
        prices.parse_pricebook({"models": {"a": {"input": -1, "output": 1}}})


def test_bad_date_is_rejected():
    with pytest.raises(PlanMarginError, match="as_of"):
        prices.parse_pricebook({"models": {"a": {"input": 1, "output": 1, "as_of": "yesterday"}}})


@pytest.mark.parametrize(
    "data, where",
    [
        ({"models": 3}, "models"),
        ({"models": {"a": 3}}, "models.a"),
        ({"models": {"a": {"input": 1, "output": 1, "long_context": 5}}}, "models.a.long_context"),
        ({"tools": {"search": 0.01}}, "tools.search"),
        ({"payments": {"card": 2.9}}, "payments.card"),
    ],
)
def test_entry_that_is_not_a_table_is_a_clear_error(data, where):
    with pytest.raises(PlanMarginError, match=rf"{where}: expected a table"):
        prices.parse_pricebook(data)


def test_user_file_overrides_bundled(tmp_path):
    extra = tmp_path / "p.toml"
    extra.write_text(
        '[models."claude-opus-5-5"]\ninput = 1\noutput = 2\nas_of = "2026-12-15"\n', encoding="utf-8"
    )
    book = prices.load([extra])
    assert book.model("claude-opus-5-5").rates.input == 1
    assert "gpt-6.2-sol" in book.models


def test_missing_prices_file_is_a_clear_error(tmp_path):
    with pytest.raises(PlanMarginError, match="not found"):
        prices.load([tmp_path / "missing.toml"])


def test_stale_lists_old_and_undated_entries(book):
    book.models["old"] = prices.ModelPrice("old", "x", prices.TokenRates(1, 1), as_of=dt.date(2025, 1, 1))
    book.models["undated"] = prices.ModelPrice("undated", "x", prices.TokenRates(1, 1))
    stale = {name for _, name, _ in book.stale(dt.date(2026, 12, 15), 60)}
    assert stale == {"old", "undated"}
