# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `planmargin check`: margin per plan for light, typical and heavy users and for a user at every limit, after model, tool, retry, payment and infrastructure costs.
- Price that keeps the target margin, suggested limits, free-tier cost, break-even and monthly profit.
- `--fail-under` to use a plan file as a CI gate, with text, Markdown and JSON reports.
- `planmargin logs`: real cost per user per month from Anthropic, OpenAI (Chat and Responses), Gemini or plain JSONL/CSV usage logs, and the users who cost more than they pay.
- `planmargin prices` and `planmargin cost`.
- Bundled prices for Anthropic, OpenAI and Google models, web search tools and Stripe, each with its source and date.
- `planmargin init` with a commented example plan, plus example usage logs.
