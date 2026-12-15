# Contributing to planmargin

Thanks for helping! planmargin is small on purpose: Python 3.10+, one tiny dependency on 3.10 (`tomli`), no network calls and no API keys.

## Setup

```bash
git clone https://github.com/victorbarrera1/planmargin && cd planmargin
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

## Updating prices

Prices live in [`src/planmargin/data/prices.toml`](src/planmargin/data/prices.toml). Every entry needs:

- the number exactly as the provider's own pricing page shows it (USD per 1M tokens, standard tier);
- `source`: the link to that page, not a blog post or an aggregator;
- `as_of`: the day you read it.

One provider per pull request makes review easy. `planmargin prices --stale-days 60` lists entries that need a fresh look.

## Branches (git flow)

- `main` holds released versions only, each one tagged (`v0.1.0`, ...).
- `develop` is where the next version comes together.
- Work on `feature/<short-name>` branches created from `develop`, and open your PR against `develop`.
- Releases go through `release/<version>` and are merged into `main` and back into `develop`.
- Urgent fixes for a release go through `hotfix/<version>` from `main`.

## Commits

Small commits, one topic each, in the form `type(scope): description`, for example `feat(logs): read Bedrock invocation logs`. Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`.

## What makes a good PR

- A test for every behavior change. Money math needs a test that works the number out by hand.
- No new runtime dependencies. Dev-only tools are fine.
- Update `CHANGELOG.md` under **Unreleased**.
- If you add a log format, add a small fixture and a line to the README table.

## Reporting a wrong number

Wrong numbers are the most valuable bug reports. Please attach the plan file (or a few log lines with user ids replaced) and say what you expected and why.
