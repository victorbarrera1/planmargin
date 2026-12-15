# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- A prices file whose `models`, `tools` or `payments` entry is not a table now stops with a clear error (exit 2) instead of a Python traceback.
- The build now asks for setuptools 77 or newer; older versions reject the SPDX `license = "MIT"` field when building without isolation.
- The starter plan from `planmargin init` now names the payment processors you can pick, and says that `infra_per_user` is counted for free users too, as the numbers already did.

## [0.1.0] - 2026-12-15

### Added

- `planmargin check`: margin per plan for light, typical and heavy users and for a user at every limit, after model, tool, retry, payment and infrastructure costs.
- Price that keeps the target margin, suggested limits, free-tier cost, break-even and monthly profit.
- `--fail-under` to use a plan file as a CI gate, with text, Markdown and JSON reports.
- `planmargin logs`: real cost per user per month from Anthropic, OpenAI (Chat and Responses), Gemini or plain JSONL/CSV usage logs, and the users who cost more than they pay.
- `planmargin prices` and `planmargin cost`.
- Bundled prices for Anthropic, OpenAI and Google models, web search tools and Stripe, each with its source and date.
- `planmargin init` with a commented example plan, plus example usage logs.

[Unreleased]: https://github.com/victorbarrera1/planmargin/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/victorbarrera1/planmargin/releases/tag/v0.1.0
