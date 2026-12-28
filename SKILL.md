---
name: trading-loss-analysis
description: 'when the user wants to critically analyze losses in their trading data — distinguishing process failures from bad luck, detecting loss clustering, regime-dependent loss behavior, risk-rule violations, and whether losses are cut quickly or allowed to compound — use this skill. it takes a local trading dataset (jsonl event-stream from a trading bot, or csv/excel/json of closed trades) and produces a structured findings report: each finding carries severity, root-cause category, evidence, and a recommended action. trigger on phrases like "analyze my losses", "review losing trades", "drawdown analysis", "why am i losing money", "loss clustering", "are my stop losses working", "high confidence signals still failing", "entry threshold", or any request to critically evaluate trading p&l downside. this skill is especially useful when the user suspects their losses are not random and wants a root-cause breakdown, not just a p&l summary.'
---

# trading loss analysis

a critical-analysis skill for trading losses. given a local trading dataset, it separates losses into diagnosable categories (process failure vs. bad luck, clustering, regime/strategy dependence, risk-rule violations, slow loss-cutting) and emits a structured findings report with severity, evidence, and recommended actions.

## when to use

use this when the user provides (or points to) a file of completed trades and wants to understand *why* they are losing money — not just *how much*. typical triggers:

- "analyze my losses" / "review my losing trades"
- "why am i losing money in this strategy?"
- "drawdown analysis" / "loss clustering"
- "are my stop losses working?" / "am i cutting losses quickly?"
- "high-confidence signals still failing" / "entry threshold too low"
- "is this bad luck or a broken process?"
- any request to critically evaluate downside in trading p&l

do not use this for: forecasting future returns, picking entries, or backtesting a new strategy. it is diagnostic only, about historical losses.

## input data — two shapes

### 1) jsonl event-stream (bot logs) — e.g. `trades.jsonl`

one json object per line, with event types:

- `trade_open`: ts, pair, strategy, side (`open_long`/`open_short`), size, entry_price, stop_loss, take_profit, indicators, order_id
- `trade_close`: ts, pair, strategy, trade_id, exit_price, pnl, pnl_pct, exit_reason (`stop_loss`/`take_profit`/`signal`)
- `signal`: ts, pair, strategy, side (`hold`/`buy`/`sell`/`open_long`/`open_short`), price, indicators (nested), confidence

the skill pairs each `trade_close` to the most recent preceding `trade_open` of the same strategy, then links that trade to the entry `signal` (side != hold) immediately before the open so it can read confidence + indicators.

### 2) flat file — csv (preferred), excel (.xlsx), json

one row per closed trade. **minimum useful columns** (any of these aliases are accepted; the skill normalizes them):

| concept | accepted aliases |
|---|---|
| date / time | date, datetime, timestamp, time, trade_date, exited_at, closed_at |
| symbol | symbol, ticker, instrument, asset |
| side | side, direction, type, long_short, buy_sell |
| entry price | entry, entry_price, buy_price, open, entry_px |
| exit price | exit, exit_price, sell_price, close, exit_px |
| quantity | qty, quantity, size, shares, position_size |
| p&l | pnl, profit_loss, p_l, pl, realized_pnl, pnl_usd |
| setup / strategy | setup, strategy, pattern, setup_name, setup_type |
| regime | regime, market_regime, trend, environment |
| stop price | stop, stop_price, stop_loss |

if a column is missing, the skill notes it and works with what is available (e.g., no stop price → skip stop-adherence analysis). p&l is derived from entry/exit/qty if the p&l column is absent.

## the analysis pipeline

run these checks in order. for each, record the numbers and then decide whether it warrants a finding.

### 1. baseline loss profile
- total trades, win rate, loss rate
- gross loss, gross profit, net p&l
- average loss, average win, avg loss / avg win ratio
- largest single loss, largest drawdown (peak-to-trough on cumulative p&l)
- profit factor (gross profit / gross loss)
- average confidence on losses vs. wins (jsonl only)

### 2. loss clustering
- longest run of consecutive losing trades
- average cluster size (losses per losing streak)
- do losses arrive in bursts rather than evenly?

### 3. strategy / setup dependence
- loss rate and average loss per strategy/setup
- flag any setup whose loss rate or avg loss is materially worse than baseline
- per-strategy exit reasons (stop_loss vs take_profit vs signal)

### 4. exit-reason autopsy (jsonl only)
- how many losses exited via stop_loss vs. take_profit vs. signal
- **critical contrarian check:** are *any* take_profit exits losses? if 100% of take_profit exits lose money, the take-profit level or p&l sign convention is systematically wrong — not a market-timing problem.
- how many stop_loss exits are losses vs. wins (stop losses should nearly always be losses; a win exiting at stop_loss suggests a data/sign convention issue)

### 5. confidence threshold & entry-bar analysis (jsonl only)
- confidence sweep: for thresholds 0.5/0.6/0.7/0.8/0.9/0.95, what is the loss rate and net p&l of trades at or above that confidence?
- high-confidence failures: trades with confidence ≥ 0.7 that still lost — count, share of all losses, avg confidence of losses vs. wins
- **core question:** does raising the entry confidence threshold actually remove losses, or do high-confidence signals fail just as often? (often the answer is the latter — confidence is not predictive.)

### 6. stop-loss / risk-rule adherence (if stop price available)
- % of losing trades that moved beyond the stop before exit (stop not honored)
- are losers bigger than the planned risk (r)?

### 7. slow loss-cutting
- average time-in-trade for losers vs. winners (if timestamps available)
- do losers run longer than winners? (letting losses compound)

### 8. process vs. bad luck
- if win rate is low but avg loss ≈ avg win → likely process/edge problem, not luck
- if win rate is decent but gross loss is driven by a few huge losers → risk-management problem, not edge problem
- if losses cluster after wins → possible overconfidence / position-sizing creep

## root-cause categories

assign each finding exactly one category:

- `process_failure` — the setup/edge itself is broken (low win rate, negative expectancy per setup)
- `risk_management` — position sizing or stop placement is the problem (outsized losers, risk not honored)
- `execution` — slippage, late exits, stop not filled, entries/exits off-plan
- `regime_dependence` — losses concentrate in a specific market regime/strategy
- `bad_luck` — losses look statistically consistent with variance; no actionable process fix
- `behavioral` — letting losers run, revenge trading, clustering after wins

## severity levels

- `critical` — threatens account survival or strategy viability (e.g., loss rate > 90%, max drawdown deep, repeated stop violations, take_profit exits all losing)
- `high` — material drag on profitability (e.g., one setup responsible for most losses, losers run much longer than winners, confidence ≥0.8 still 100% losses)
- `medium` — worth fixing but not urgent (e.g., mild clustering, small strategy bias)
- `low` — informational / monitor (e.g., slight give-back tendency)

## output report

always emit a markdown report with this exact structure:

```markdown
# trading loss analysis — <file name>

## summary
one paragraph: what happened, how bad it is, and the single most important takeaway.

## loss baseline
| metric | value |
|---|---|
| total trades | n |
| win rate | x% |
| gross loss | $x |
| net p&l | $x |
| largest loss | $x |
| max drawdown | $x |
| avg confidence on losses / wins | x / x |

## findings
### [n]. <short title>
- **severity:** critical | high | medium | low
- **root cause:** process_failure | risk_management | execution | regime_dependence | bad_luck | behavioral
- **evidence:** specific numbers (e.g., "ema_cross: 27/28 losses (96%), net −$207; all 48 take_profit exits lost money")
- **recommended action:** concrete next step

(repeat for each finding)

## verdict
bad luck or broken process? one-line call, with confidence.
```

## rules

- ground every finding in a number from the data; do not invent root causes.
- if a needed column/event is missing, say so explicitly and skip the dependent check rather than guessing.
- prefer fewer, well-evidenced findings over many speculative ones.
- be contrarian when the data supports it: e.g., "your win rate looks fine — the problem is three outsized losers, not a bad edge," or "raising your confidence threshold to 0.8 would not help — every trade at ≥0.8 confidence still lost."
- output the report as markdown. optionally also write a machine-readable `findings.json` alongside it (list of finding objects with fields: title, severity, root_cause, evidence, recommended_action).

## bundled script

a deterministic helper is bundled at `scripts/compute_loss_stats.py`. it reads the trade file (jsonl event-stream or flat csv/json/excel), normalizes column aliases, pairs trade_open→trade_close, links entry signals, and emits the baseline loss profile plus clustering, per-strategy, exit-reason, and confidence-threshold metrics as json. run it first to get the numbers, then write the report. if the script cannot run (missing file, wrong format), fall back to reading the file directly and computing by hand.