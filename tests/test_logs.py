from __future__ import annotations

import json

import pytest

from planmargin import logs
from planmargin.errors import PlanMarginError


def test_anthropic_shape_counts_cache_and_search():
    r = logs.normalise(
        {
            "user": "u1",
            "model": "m",
            "timestamp": "2026-11-03T10:00:00Z",
            "usage": {
                "input_tokens": 100,
                "cache_read_input_tokens": 50,
                "cache_creation_input_tokens": 20,
                "output_tokens": 10,
                "server_tool_use": {"web_search_requests": 3},
            },
        }
    )
    assert (r.input, r.cached_input, r.cache_write, r.output) == (100, 50, 20, 10)
    assert r.tools == {"anthropic-web-search": 3}
    assert r.month == "2026-11"


def test_openai_chat_shape_splits_cached_out_of_prompt():
    r = logs.normalise(
        {
            "user_id": "u1",
            "model": "m",
            "created": 1793000000,
            "usage": {
                "prompt_tokens": 100,
                "prompt_tokens_details": {"cached_tokens": 40},
                "completion_tokens": 7,
            },
        }
    )
    assert (r.input, r.cached_input, r.output) == (60, 40, 7)


def test_openai_responses_shape():
    r = logs.normalise(
        {
            "customer": "u1",
            "model": "m",
            "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 30}, "output_tokens": 5},
        }
    )
    assert (r.input, r.cached_input, r.output) == (70, 30, 5)
    assert r.month == "unknown"


def test_gemini_shape_bills_thinking_as_output():
    r = logs.normalise(
        {
            "user": "u1",
            "modelVersion": "m",
            "usageMetadata": {
                "promptTokenCount": 100,
                "cachedContentTokenCount": 25,
                "candidatesTokenCount": 10,
                "thoughtsTokenCount": 30,
            },
        }
    )
    assert (r.input, r.cached_input, r.output) == (75, 25, 40)


def test_plain_shape_and_extra_tools():
    r = logs.normalise(
        {
            "user": "u",
            "model": "m",
            "input": 1,
            "cached_input": 2,
            "cache_write": 3,
            "output": 4,
            "tools": {"search": 2},
            "web_searches": 1,
            "plan": "pro",
        }
    )
    assert (r.input, r.cached_input, r.cache_write, r.output) == (1, 2, 3, 4)
    assert r.tools == {"search": 2, "anthropic-web-search": 1}
    assert r.plan == "pro"


def test_epoch_milliseconds():
    r = logs.normalise({"user": "u", "model": "m", "ts": 1793000000000})
    assert r.month == logs.normalise({"user": "u", "model": "m", "ts": 1793000000}).month


@pytest.mark.parametrize(
    "data, message",
    [
        ({"model": "m"}, "user id"),
        ({"user": "u"}, "model"),
        ({"user": "u", "model": "m", "input": "many"}, "token count"),
        ({"user": "u", "model": "m", "ts": "someday"}, "date"),
    ],
)
def test_bad_records(data, message):
    with pytest.raises(PlanMarginError, match=message):
        logs.normalise(data)


def test_read_jsonl_reports_line_numbers(tmp_path):
    path = tmp_path / "u.jsonl"
    path.write_text('{"user":"a","model":"m"}\n{oops\n', encoding="utf-8")
    with pytest.raises(PlanMarginError, match=":2:"):
        logs.read(path)


def test_read_csv_with_tool_columns(tmp_path):
    path = tmp_path / "u.csv"
    path.write_text("user,model,input,output,tool:search\nann,m-big,1000,100,2\n", encoding="utf-8")
    (r,) = logs.read(path)
    assert r.tools == {"search": 2.0}
    assert r.input == 1000


def test_analyse_cost_margin_and_unpriced(book):
    records = [
        logs.normalise(
            {"user": "a", "model": "m-big", "ts": "2026-11-01", "input": 1_000_000, "plan": "pro"}
        ),
        logs.normalise(
            {"user": "a", "model": "m-big", "ts": "2026-11-02", "output": 1_000_000, "plan": "pro"}
        ),
        logs.normalise({"user": "b", "model": "mystery", "ts": "2026-11-02", "input": 10, "plan": "pro"}),
    ]
    rep = logs.analyse(records, book, plan_prices={"pro": 10}, payment_percent=0, payment_fixed=0)
    a = next(u for u in rep.user_months if u.user == "a")
    assert a.cost == pytest.approx(12.0)
    assert a.margin == pytest.approx(-20.0)
    assert rep.losing[0].user == "a"
    assert rep.unpriced == {"mystery": 1}
    assert rep.cost_by_kind["output"] == pytest.approx(10.0)


def test_month_filter(book):
    records = [
        logs.normalise({"user": "a", "model": "m-big", "ts": "2026-10-01", "input": 1000}),
        logs.normalise({"user": "a", "model": "m-big", "ts": "2026-11-01", "input": 1000}),
    ]
    rep = logs.analyse(records, book, month="2026-11")
    assert rep.calls == 1


def test_percentiles(book):
    records = [
        logs.normalise({"user": str(i), "model": "m-big", "ts": "2026-11-01", "output": 100_000 * i})
        for i in range(1, 11)
    ]
    rep = logs.analyse(records, book)
    assert rep.percentile(1.0) == pytest.approx(10.0)
    assert rep.percentile(0.5) == pytest.approx(5.5)


def test_example_logs_read(example_logs):
    records = logs.read(example_logs)
    assert len(records) > 100
    assert {r.model for r in records} >= {"claude-sonnet-5-5", "gpt-6.2-sol", "gemini-3.5-flash"}
    json.dumps([r.__dict__ for r in records[:3]])
