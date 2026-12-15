# planmargin

**Know what your AI app costs to serve, and what to charge for it, before your heaviest user finds out for you.**

Describe your features and plans in one small file. planmargin prices every call with current model, tool and payment prices, shows the margin for light, typical and heavy users and for someone who uses every limit, and tells you the price or limit that keeps your target margin. Point it at your usage logs and it finds the users who already cost more than they pay.

[![ci](https://github.com/victorbarrera1/planmargin/actions/workflows/ci.yml/badge.svg)](https://github.com/victorbarrera1/planmargin/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![no API keys](https://img.shields.io/badge/API%20keys-none-brightgreen)

![planmargin finding a plan that loses money on heavy users](docs/demo.gif)

```bash
pip install git+https://github.com/victorbarrera1/planmargin
```

No API keys, no network calls, no account. Works with Anthropic, OpenAI and Google prices out of the box, and with any model you add.

## Why?

Most first-time AI founders price a plan from the cost of one "average" call. Then the bill arrives. A [founder on Indie Hackers](https://www.indiehackers.com/post/211-mrr-a-customer-complaint-exposed-that-i-was-losing-money-on-every-scan-876a611474) found that each scan cost about ten times what their tracker said, because it missed cached tokens and web search calls, and their $9 plan lost money on every heavy user.

The usual tools answer a narrower question:

| Tool | Answers |
|---|---|
| Token counters and price tables | What does one call cost? |
| Observability dashboards | What did we spend last month? |
| **planmargin** | **Does each plan keep my margin for the users I actually have, and what should I change?** |

planmargin counts everything that ends up on the bill: uncached input, cache reads and writes, output (thinking tokens included), web search and grounding calls, retries, the payment processor's cut, infrastructure per user, and the free tier you pay for.

## Quick start

**1. Write your plan.**

```bash
planmargin init plan.toml
```

This writes a commented example you edit: what one action of your app sends to which model, what each plan sells, and how much people really use.

**2. Check it.**

```bash
planmargin check plan.toml
```

```text
Margin per user (after model costs, payment fees and infra)
  plan       price  light  typical  heavy  at limit  price for 70%
  free       $0.00      -        -      -         -              -
  pro        $9.00    81%      59%    -8%      -19%         $39.45
  business  $29.00    86%      67%    11%        1%        $104.45

What to look at
  ! plan 'pro' loses money on a user who uses every limit (-19% margin)
  ! plan 'business' is below your 70% target for a user at the limit (1%)
  → pro: to keep 70% at the limit, charge $39.45 or lower the limit to scan 30, chat 60
  → business: to keep 70% at the limit, charge $104.45 or lower the limit to scan 107, chat 536

Totals
  monthly costs     $25.00 fixed + $32.90 for 300 free users
  break-even        8 paying users
  with 60 paying    $438.15 per month
```

**3. Check it against reality.** Once you have traffic, feed it the usage your provider returns:

```bash
planmargin logs usage.jsonl --plan plan.toml
```

No logs yet? Try it with the sample month in [`examples/usage.jsonl`](examples/usage.jsonl) from a clone of this repo: `planmargin logs examples/usage.jsonl --plan plan.toml`.

```text
Where the money goes
  part             cost  share
  input           $8.54    50%
  tools           $6.21    37%
  output          $2.04    12%

Users who cost more than they pay (1)
  user    month  plan  price   cost  margin
  dani  2026-11   pro  $9.00  $8.62     -3%
```

## Commands

| Command | What it does |
|---|---|
| `planmargin init [plan.toml]` | Write a starter plan file (`--force` to replace one). |
| `planmargin check plan.toml` | Margin per plan and per kind of user, the price that hits your target, suggested limits, free-tier cost, break-even and monthly profit. |
| `planmargin logs FILE... --plan plan.toml` | Real cost per user per month from usage logs, where the money goes, and who costs more than they pay. |
| `planmargin prices [filter]` | The bundled prices, their sources (`--sources`) and their age (`--stale-days 60`, `--strict` to fail on old ones). |
| `planmargin cost --model M --input N --output N` | Cost of a single action, with `--cached`, `--cache-write`, `--tool NAME=COUNT`, `--calls` and `--per-month`. |

Every command except `init` takes `--prices my-prices.toml` (repeatable) to add or override prices, and `--color auto|always|never`. `check` and `logs` take `--format text|markdown|json`.

Exit codes: `0` fine, `1` a gate failed (`--fail-under`, `--fail-on-loss`, `--strict`), `2` bad input or a model with no price.

## Use it as a CI gate

Keep `plan.toml` next to your code. When someone switches a feature to a bigger model, raises a limit or adds a tool call, the build tells you before your customers do:

```yaml
# .github/workflows/margin.yml
name: margin
on: [pull_request]
jobs:
  margin:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - run: pip install git+https://github.com/victorbarrera1/planmargin
      - run: planmargin check plan.toml --fail-under 60 --format markdown >> "$GITHUB_STEP_SUMMARY"
```

`--fail-under 60` fails the job if any paid plan drops below 60% margin for a user at the limit. A plan with an unlimited feature always fails it, on purpose.

## The plan file

```toml
[app]
name = "Snap & Price"
target_margin = 70          # percent to keep after variable costs
payment = "stripe-us-billing"
fixed_monthly = 25          # hosting, database, email...
infra_per_user = 0.05       # per user per month, free users too
free_users = 300
paying_users = 60           # optional, to project profit

[features.scan]
retry_rate = 0.05           # share of calls repeated after an error

[[features.scan.calls]]     # one action can make several calls
model = "claude-sonnet-5-5"
input = 18000               # uncached input tokens
cached_input = 3000         # read from the prompt cache
cache_write = 0             # written to the cache
output = 700                # thinking tokens count as output
tools = { anthropic-web-search = 2 }
count = 1

[plans.pro]
price = 9
limits = { scan = 150 }     # or: unlimited = ["scan"]
share = 0.8                 # share of paying users on this plan

[[segments]]                # how much people really use
name = "heavy"
share = 0.15
usage = 0.9                 # share of each limit, or actions = { scan = 40 }
```

Without `[[segments]]`, planmargin assumes half your users are light (20% of limits), 35% typical (50%) and 15% heavy (100%). Unknown keys are errors, so a typo never silently costs you money.

## Usage logs

`planmargin logs` reads JSONL (one record per call) or CSV, and understands what each provider returns:

| Shape | Fields read |
|---|---|
| Anthropic Messages | `usage.input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `output_tokens`, `server_tool_use.web_search_requests` |
| OpenAI Chat Completions | `usage.prompt_tokens` (cached part split out), `prompt_tokens_details.cached_tokens`, `completion_tokens` |
| OpenAI Responses | `usage.input_tokens`, `input_tokens_details.cached_tokens`, `output_tokens` |
| Gemini | `usageMetadata.promptTokenCount`, `cachedContentTokenCount`, `candidatesTokenCount` + `thoughtsTokenCount` |
| Plain / CSV | `user`, `model`, `input`, `cached_input`, `cache_write`, `output`, `tool:NAME` columns |

Add `user` (or `user_id`, `customer`), `plan` and a timestamp (`timestamp`, `created`, `ts`) to each record. Tool calls the usage object doesn't report go in a `tools` object, e.g. `"tools": {"openai-web-search": 2}`. Calls to a model with no price are listed and make the command exit `2`, so they never vanish from the total; `--allow-unpriced` lets it finish anyway.

## Prices

The bundled table lives in [`src/planmargin/data/prices.toml`](src/planmargin/data/prices.toml). Every entry names the provider's own pricing page and the day it was read:

| Provider | Source |
|---|---|
| Anthropic | [platform.claude.com/docs/en/about-claude/pricing](https://platform.claude.com/docs/en/about-claude/pricing) |
| OpenAI | [developers.openai.com/api/docs/pricing](https://developers.openai.com/api/docs/pricing) |
| Google | [ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing) |
| Stripe | [stripe.com/pricing](https://stripe.com/pricing) |

Prices change often. `planmargin check` warns when a price it used is older than 90 days. To fix one today, without waiting for a release, write the same format to a file and pass it with `--prices`, or list it under `prices = [...]` in your plan:

```toml
[models."my-fine-tune"]
provider = "openai"
input = 3.0
cached_input = 1.5
output = 12.0
source = "https://example.com/my-contract"
as_of = "2026-12-15"
```

Pull requests that update a price with its source are very welcome.

## How the numbers are worked out

- **Cost of an action**: for each call, `(input·in + cached·cached + cache_write·write + output·out) / 1M + tool calls · price`, times `count`, summed over calls and multiplied by `1 + retry_rate`. Long-context prices apply when a call's whole prompt passes the model's threshold.
- **Margin**: `(price − payment fee − infra per user − model cost) / price`.
- **Price for your target**: `(fixed fee + infra + cost at the limit) / (1 − target − fee %)`.
- **Suggested limits**: every limit scaled by the same factor until a user at the limit keeps your target.
- **Break-even**: fixed costs plus the free tier, divided by what an average paying user leaves you, weighted by plan share.

These are estimates from the token counts you give it. Measure real counts from your provider's `usage` fields and use `planmargin logs` to close the gap.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Bug reports with a wrong number are the most valuable kind.

## License

[MIT](LICENSE)
