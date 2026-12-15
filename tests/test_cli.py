from __future__ import annotations

import json

import pytest

from planmargin import __version__, cli


def run(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_version(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_check_text(capsys, example_plan):
    code, out, _ = run(capsys, "check", str(example_plan), "--color", "never")
    assert code == 0
    assert "Margin per user" in out
    assert "\x1b[" not in out


def test_check_color(capsys, example_plan):
    _, out, _ = run(capsys, "check", str(example_plan), "--color", "always")
    assert "\x1b[" in out


def test_check_fail_under_exits_1(capsys, example_plan):
    code, _, err = run(capsys, "check", str(example_plan), "--fail-under", "50")
    assert code == 1
    assert "below 50%" in err


def test_check_json(capsys, example_plan):
    code, out, _ = run(capsys, "check", str(example_plan), "--format", "json")
    data = json.loads(out)
    assert code == 0
    assert [p["name"] for p in data["plans"]] == ["free", "pro", "business"]


def test_check_markdown(capsys, example_plan):
    _, out, _ = run(capsys, "check", str(example_plan), "--format", "markdown")
    assert out.startswith("#")
    assert "| plan |" in out.lower() or "| Plan |" in out


def test_check_target_override(capsys, example_plan):
    _, out, _ = run(capsys, "check", str(example_plan), "--format", "json", "--target", "40")
    assert json.loads(out)["target_margin"] == 40


def test_missing_plan_exits_2(capsys, tmp_path):
    code, _, err = run(capsys, "check", str(tmp_path / "nope.toml"))
    assert code == 2
    assert "planmargin:" in err


def test_init_writes_sample_and_refuses_overwrite(capsys, tmp_path):
    target = tmp_path / "plan.toml"
    assert run(capsys, "init", str(target))[0] == 0
    assert target.read_text(encoding="utf-8").startswith("#")
    code, _, err = run(capsys, "init", str(target))
    assert code == 2 and "--force" in err
    assert run(capsys, "init", str(target), "--force")[0] == 0
    assert run(capsys, "check", str(target))[0] == 0


def test_logs(capsys, example_logs, example_plan):
    code, out, _ = run(capsys, "logs", str(example_logs), "--plan", str(example_plan), "--color", "never")
    assert code == 0
    assert "Where the money goes" in out
    assert "dani" in out


def test_logs_fail_on_loss(capsys, example_logs, example_plan):
    code, _, _ = run(capsys, "logs", str(example_logs), "--plan", str(example_plan), "--fail-on-loss")
    assert code == 1


def test_logs_unpriced_model_exits_2(capsys, tmp_path):
    path = tmp_path / "u.jsonl"
    path.write_text('{"user":"a","model":"mystery-model","input":10}\n', encoding="utf-8")
    code, out, err = run(capsys, "logs", str(path))
    assert code == 2
    assert "mystery-model" in out + err
    assert run(capsys, "logs", str(path), "--allow-unpriced")[0] == 0


def test_logs_json_and_markdown(capsys, example_logs):
    _, out, _ = run(capsys, "logs", str(example_logs), "--format", "json")
    assert json.loads(out)["calls"] > 100
    _, out, _ = run(capsys, "logs", str(example_logs), "--format", "markdown")
    assert out.startswith("#")


def test_prices_filter_and_sources(capsys):
    code, out, _ = run(capsys, "prices", "sonnet", "--sources", "--color", "never")
    assert code == 0
    assert "claude-sonnet-5-5" in out
    assert "gpt-" not in out
    assert "https://" in out


def test_prices_strict_with_old_file(capsys, tmp_path):
    extra = tmp_path / "p.toml"
    extra.write_text('[models.old]\ninput = 1\noutput = 1\nas_of = "2020-01-01"\n', encoding="utf-8")
    code, _, _ = run(capsys, "prices", "--prices", str(extra), "--strict")
    assert code == 1


def test_cost(capsys):
    code, out, _ = run(
        capsys,
        "cost",
        "--model",
        "claude-sonnet-5-5",
        "--input",
        "1000000",
        "--output",
        "1000000",
        "--tool",
        "anthropic-web-search=10",
        "--per-month",
        "2",
        "--color",
        "never",
    )
    assert code == 0
    assert "$12.10" in out
    assert "$24.20" in out


def test_cost_bad_tool_argument(capsys):
    code, _, err = run(capsys, "cost", "--model", "claude-sonnet-5-5", "--tool", "oops")
    assert code == 2
    assert "Known tools" in err
    code, _, err = run(capsys, "cost", "--model", "claude-sonnet-5-5", "--tool", "anthropic-web-search=lots")
    assert code == 2
