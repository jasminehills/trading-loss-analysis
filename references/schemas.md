# data contract for trading-loss-analysis

the skill accepts two input shapes.

## shape a — jsonl event-stream (bot logs, e.g. `trades.jsonl`)

one json object per line. event types:

### `trade_open`
| field | meaning |
|---|---|
| `event` | `"trade_open"` |
| `ts` | timestamp (epoch ms) |
| `pair` | e.g. `"sol/usdt"` |
| `strategy` | strategy name |
| `side` | `"open_long"` / `"open_short"` |
| `size` | position size |
| `entry_price` | entry price |
| `stop_loss` | stop price |
| `take_profit` | take-profit price (may be null) |
| `indicators` | nested object of indicator values |
| `order_id` | order id (embeds trade id) |

### `trade_close`
| field | meaning |
|---|---|
| `event` | `"trade_close"` |
| `ts` | timestamp |
| `pair` | symbol |
| `strategy` | strategy name |
| `trade_id` | trade id (matches trade_open of same strategy) |
| `exit_price` | exit price |
| `pnl` | realized p&l of the completed trade |
| `pnl_pct` | p&l as pct |
| `exit_reason` | `"stop_loss"` / `"take_profit"` / `"signal"` |

### `signal`
| field | meaning |
|---|---|
| `event` | `"signal"` |
| `ts` | timestamp |
| `pair`, `strategy` | symbol, strategy |
| `side` | `"hold"` / `"buy"` / `"sell"` / `"open_long"` / `"open_short"` |
| `price` | price at signal |
| `indicators` | nested object |
| `confidence` | entry confidence (float, ~0–1) |

the skill pairs each `trade_close` to the most recent preceding `trade_open` of the same strategy, then links that trade to the entry `signal` (side != hold) immediately before the open to read `confidence` + `indicators`.

## shape b — flat file (csv preferred; json; excel .xlsx via pandas)

one row per closed trade.

| canonical | aliases (any, case-insensitive) | required? |
|---|---|---|
| `pnl` | pnl, profit_loss, p_l, pl, realized_pnl, pnl_usd, profit, loss | one of pnl or (entry+exit+qty) |
| `entry` | entry, entry_price, buy_price, open, entry_px | (with exit+qty) |
| `exit` | exit, exit_price, sell_price, close, exit_px | (with entry+qty) |
| `qty` | qty, quantity, size, shares, position_size | (with entry+exit) |
| `date` | date, datetime, timestamp, time, trade_date, exited_at | optional |
| `symbol` | symbol, ticker, instrument, asset | optional |
| `side` | side, direction, type, long_short, buy_sell | optional |
| `setup` | setup, strategy, pattern, setup_name, setup_type | optional |
| `regime` | regime, market_regime, trend, environment | optional |
| `stop` | stop, stop_price, stop_loss | optional |

if neither `pnl` nor `entry`+`exit`+`qty` is present, the skill reports no usable p&l and stops. missing optional columns are noted and their checks skipped.

## output: findings.json (optional)

a list of finding objects:

```json
{
  "title": "string",
  "severity": "critical | high | medium | low",
  "root_cause": "process_failure | risk_management | execution | regime_dependence | bad_luck | behavioral",
  "evidence": "string (numbers from the data)",
  "recommended_action": "string"
}
```

the human-readable report is markdown (see skill.md "output report").
