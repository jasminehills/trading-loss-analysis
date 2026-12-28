import argparse
import bisect
import csv
import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

ALIASES = {
    "date": ["date", "datetime", "timestamp", "time", "trade_date", "exited_at", "closed_at"],
    "symbol": ["symbol", "ticker", "instrument", "asset"],
    "side": ["side", "direction", "type", "long_short", "buy_sell", "order_side"],
    "entry": ["entry", "entry_price", "buy_price", "open", "entry_px", "entrypx"],
    "exit": ["exit", "exit_price", "sell_price", "close", "exit_px", "exitpx"],
    "qty": ["qty", "quantity", "size", "shares", "position_size", "position"],
    "pnl": ["pnl", "profit_loss", "p_l", "pl", "realized_pnl", "pnl_usd", "profit", "loss"],
    "setup": ["setup", "strategy", "pattern", "setup_name", "setup_type", "signal"],
    "regime": ["regime", "market_regime", "trend", "environment", "market_condition"],
    "stop": ["stop", "stop_price", "stop_loss", "stop_px"],
}

_ALIAS_TO_CANON = {}
for _canon, _alts in ALIASES.items():
    for _a in _alts:
        _ALIAS_TO_CANON[_a.strip().lower()] = _canon


def _to_float(val):
    if val is None:
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return f if math.isfinite(f) else None
    s = str(val).strip()
    if s == "" or s.lower() in {"na", "n/a", "none", "null", "-"}:
        return None
    s = s.replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        f = float(s)
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _to_date(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        v = float(s)
        if v > 1e12:
            return datetime.fromtimestamp(v / 1000, tz=timezone.utc).date().isoformat()
        if v > 1e9:
            return datetime.fromtimestamp(v, tz=timezone.utc).date().isoformat()
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%d/%m/%Y",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S%z",
    ):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _max_drawdown(pnls):
    peak = 0.0
    max_dd = 0.0
    cum = 0.0
    for p in pnls:
        cum += p
        if cum > peak:
            peak = cum
        dd = peak - cum
        if dd > max_dd:
            max_dd = dd
    return max_dd


def _consecutive_losses(is_loss):
    best = 0
    cur = 0
    clusters = []
    for v in is_loss:
        if v:
            cur += 1
            if cur > best:
                best = cur
        else:
            if cur > 0:
                clusters.append(cur)
            cur = 0
    if cur > 0:
        clusters.append(cur)
    return best, clusters


def _canonical_header(raw_headers):
    mapping = {}
    for raw in raw_headers:
        key = raw.strip().lower()
        if key in _ALIAS_TO_CANON:
            canon = _ALIAS_TO_CANON[key]
            mapping.setdefault(canon, raw)
    return mapping


def _read_flat_rows(path):
    ext = os.path.splitext(path)[1].lower()
    rows = []
    if ext == ".json":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "trades" in data:
            data = data["trades"]
        if isinstance(data, list):
            for r in data:
                rows.append({str(k): v for k, v in r.items()})
    elif ext in {".xlsx", ".xls"}:
        try:
            import pandas as pd
        except ImportError as exc:
            raise RuntimeError(
                "excel input requires pandas and openpyxl: pip install pandas openpyxl"
            ) from exc
        rows = pd.read_excel(path).to_dict("records")
    else:
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                rows.append(dict(r))
    return rows


def _normalize_flat(rows):
    if not rows:
        return [], ["no rows found in file."]
    header_map = _canonical_header(list(rows[0].keys()))
    missing = [c for c in ["pnl", "entry", "exit", "qty"] if c not in header_map]
    notes = []
    if "pnl" not in header_map and not (
        "entry" in header_map and "exit" in header_map and "qty" in header_map
    ):
        notes.append(
            "no usable p&l column (need pnl, or entry+exit+qty). "
            + ("missing: " + ", ".join(missing) if missing else "")
        )
    trades = []
    for r in rows:
        n = {}
        for canon, raw in header_map.items():
            n[canon] = r.get(raw)
        pnl = _to_float(n.get("pnl"))
        if pnl is None and all(n.get(k) is not None for k in ("entry", "exit", "qty")):
            e = _to_float(n["entry"])
            x = _to_float(n["exit"])
            q = _to_float(n["qty"])
            side = str(n.get("side") or "").strip().lower()
            if e is not None and x is not None and q is not None:
                mult = -1 if side in {"short", "sell", "-"} else 1
                pnl = (x - e) * q * mult
        if pnl is None:
            continue
        trades.append({
            "date": _to_date(n.get("date")),
            "symbol": str(n.get("symbol") or "").strip() or "unknown",
            "side": str(n.get("side") or "").strip().lower(),
            "entry": _to_float(n.get("entry")),
            "exit": _to_float(n.get("exit")),
            "qty": _to_float(n.get("qty")),
            "pnl": pnl,
            "setup": str(n.get("setup") or "").strip() or "unknown",
            "regime": str(n.get("regime") or "").strip() or "unknown",
            "stop": _to_float(n.get("stop")),
            "confidence": None,
            "exit_reason": None,
        })
    return trades, notes


def _read_jsonl_events(path):
    events = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            events.append(json.loads(line))
    return events


def _build_jsonl_trades(events):
    opens = []
    closes = []
    signals = []
    notes = []
    for e in events:
        kind = e.get("event")
        if kind == "trade_open":
            opens.append(e)
        elif kind == "trade_close":
            closes.append(e)
        elif kind == "signal" and e.get("side") not in (None, "hold"):
            signals.append(e)

    if not closes:
        notes.append("no trade_close events found — nothing to analyze.")
        return [], notes

    by_strat = defaultdict(list)
    for o in opens:
        by_strat[o.get("strategy", "unknown")].append(o)
    for s in by_strat:
        by_strat[s].sort(key=lambda x: x.get("ts", 0))
    open_ts_by_strat = {s: [o.get("ts", 0) for o in v] for s, v in by_strat.items()}

    sig_by_strat = defaultdict(list)
    for s in signals:
        sig_by_strat[s.get("strategy", "unknown")].append(s)
    for s in sig_by_strat:
        sig_by_strat[s].sort(key=lambda x: x.get("ts", 0))
    sig_ts_by_strat = {s: [x.get("ts", 0) for x in v] for s, v in sig_by_strat.items()}

    trades = []
    unmatched = 0
    for c in closes:
        strat = c.get("strategy", "unknown")
        c_ts = c.get("ts", 0)
        cand = by_strat.get(strat, [])
        idx = bisect.bisect_right(open_ts_by_strat.get(strat, []), c_ts) - 1
        if idx < 0:
            unmatched += 1
            continue
        o = cand[idx]
        o_ts = o.get("ts", 0)
        s_idx = bisect.bisect_right(sig_ts_by_strat.get(strat, []), o_ts) - 1
        conf = None
        indicators = None
        if s_idx >= 0:
            sig = sig_by_strat[strat][s_idx]
            conf = _to_float(sig.get("confidence"))
            indicators = sig.get("indicators") or {}
        trades.append({
            "date": _to_date(c.get("ts")) if c.get("ts") else None,
            "symbol": str(c.get("pair") or o.get("pair") or "unknown"),
            "side": str(o.get("side") or "").strip().lower(),
            "entry": _to_float(o.get("entry_price")),
            "exit": _to_float(c.get("exit_price")),
            "qty": _to_float(o.get("size")),
            "pnl": _to_float(c.get("pnl")),
            "setup": strat,
            "regime": "unknown",
            "stop": _to_float(o.get("stop_loss")),
            "confidence": conf,
            "exit_reason": c.get("exit_reason"),
            "indicators": indicators,
        })
    if unmatched:
        notes.append("%d trade_close events had no preceding trade_open of the same strategy." % unmatched)
    return trades, notes


def _by_group(trades, key):
    groups = defaultdict(list)
    for t in trades:
        groups[t.get(key) or "unknown"].append(t["pnl"])
    out = {}
    for name, vals in sorted(groups.items()):
        ls = [v for v in vals if v < 0]
        ws = [v for v in vals if v >= 0]
        conf_loses = sorted([t.get("confidence") for t in trades if t.get(key) == name and t.get("pnl") < 0 and t.get("confidence") is not None])
        conf_wins = sorted([t.get("confidence") for t in trades if t.get(key) == name and t.get("pnl") >= 0 and t.get("confidence") is not None])
        reasons = defaultdict(int)
        for t in trades:
            if t.get(key) == name and t.get("exit_reason"):
                reasons[t.get("exit_reason")] += 1
        out[name] = {
            "n": len(vals),
            "loss_count": len(ls),
            "loss_rate": (len(ls) / len(vals)) if vals else 0.0,
            "avg_loss": (sum(ls) / len(ls)) if ls else 0.0,
            "avg_win": (sum(ws) / len(ws)) if ws else 0.0,
            "net": sum(vals),
            "max_loss": min(ls) if ls else 0.0,
            "max_win": max(ws) if ws else 0.0,
            "conf_loss_median": conf_loses[len(conf_loses) // 2] if conf_loses else None,
            "conf_win_median": conf_wins[len(conf_wins) // 2] if conf_wins else None,
            "exit_reasons": dict(reasons),
        }
    return out


def _exit_reason_table(trades):
    all_r = defaultdict(int)
    loss_r = defaultdict(int)
    win_r = defaultdict(int)
    for t in trades:
        r = t.get("exit_reason") or "unknown"
        all_r[r] += 1
        (loss_r if t["pnl"] < 0 else win_r)[r] += 1
    return {
        "all": dict(sorted(all_r.items())),
        "losses": dict(sorted(loss_r.items())),
        "wins": dict(sorted(win_r.items())),
        "take_profit_losses": loss_r.get("take_profit", 0),
        "take_profit_total": all_r.get("take_profit", 0),
    }


def _confidence_sweep(trades):
    conf_trades = [t for t in trades if t.get("confidence") is not None]
    if not conf_trades:
        return []
    rows = []
    for thr in [0.5, 0.6, 0.7, 0.8, 0.9, 0.95]:
        subset = [t for t in conf_trades if t["confidence"] >= thr]
        if not subset:
            continue
        losses = [t for t in subset if t["pnl"] < 0]
        rows.append({
            "threshold": thr,
            "n": len(subset),
            "loss_count": len(losses),
            "loss_rate": len(losses) / len(subset),
            "net_pnl": sum(t["pnl"] for t in subset),
            "avg_loss": (sum(t["pnl"] for t in losses) / len(losses)) if losses else 0.0,
        })
    return rows


def _high_confidence_failures(trades, threshold=0.7):
    hc = [t for t in trades if t.get("confidence") is not None and t["confidence"] >= threshold]
    hc_losses = [t for t in hc if t["pnl"] < 0]
    hc_wins = [t for t in hc if t["pnl"] >= 0]
    all_losses = [t for t in trades if t["pnl"] < 0]
    all_wins = [t for t in trades if t["pnl"] >= 0]
    return {
        "threshold": threshold,
        "high_conf_trades": len(hc),
        "high_conf_losses": len(hc_losses),
        "high_conf_wins": len(hc_wins),
        "high_conf_loss_rate": (len(hc_losses) / len(hc)) if hc else 0.0,
        "share_of_all_losses": (len(hc_losses) / len(all_losses)) if all_losses else 0.0,
        "avg_conf_of_losses": (sum(t["confidence"] for t in all_losses) / len(all_losses)) if all_losses else None,
        "avg_conf_of_wins": (sum(t["confidence"] for t in all_wins) / len(all_wins)) if all_wins else None,
    }


def compute(path):
    ext = os.path.splitext(path)[1].lower()
    notes = []
    trades = []

    if ext == ".jsonl":
        events = _read_jsonl_events(path)
        trades, notes = _build_jsonl_trades(events)
    else:
        rows = _read_flat_rows(path)
        trades, notes = _normalize_flat(rows)

    if not trades:
        return {"error": "no completed trades with a usable p&l were found.", "notes": notes}

    pnls = [t["pnl"] for t in trades]
    total = len(trades)
    losses = [t for t in trades if t["pnl"] < 0]
    wins = [t for t in trades if t["pnl"] >= 0]
    loss_count = len(losses)
    win_count = len(wins)
    gross_loss = sum(t["pnl"] for t in losses)
    gross_profit = sum(t["pnl"] for t in wins)
    net_pnl = gross_profit + gross_loss
    avg_loss = gross_loss / loss_count if loss_count else 0.0
    avg_win = gross_profit / win_count if win_count else 0.0
    largest_loss = min((t["pnl"] for t in losses), default=0.0)
    largest_win = max((t["pnl"] for t in wins), default=0.0)
    max_dd = _max_drawdown(pnls)
    profit_factor = (gross_profit / abs(gross_loss)) if gross_loss else (float("inf") if gross_profit else 0.0)
    is_loss_seq = [t["pnl"] < 0 for t in trades]
    max_consec, clusters = _consecutive_losses(is_loss_seq)
    avg_cluster = (sum(clusters) / len(clusters)) if clusters else 0.0

    conf_trades = [t for t in trades if t.get("confidence") is not None]
    conf_all_losses = [t for t in conf_trades if t["pnl"] < 0]
    conf_all_wins = [t for t in conf_trades if t["pnl"] >= 0]
    avg_conf_loss = (sum(t["confidence"] for t in conf_all_losses) / len(conf_all_losses)) if conf_all_losses else None
    avg_conf_win = (sum(t["confidence"] for t in conf_all_wins) / len(conf_all_wins)) if conf_all_wins else None

    return {
        "file": path,
        "format": "jsonl_event_stream" if ext == ".jsonl" else "flat",
        "notes": notes,
        "baseline": {
            "total_trades": total,
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate": win_count / total if total else 0.0,
            "loss_rate": loss_count / total if total else 0.0,
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "net_pnl": net_pnl,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "avg_loss_to_avg_win_ratio": (avg_loss / avg_win) if avg_win else None,
            "largest_loss": largest_loss,
            "largest_win": largest_win,
            "max_drawdown": max_dd,
            "profit_factor": profit_factor,
            "avg_confidence_on_losses": avg_conf_loss,
            "avg_confidence_on_wins": avg_conf_win,
        },
        "clustering": {
            "max_consecutive_losses": max_consec,
            "num_loss_clusters": len(clusters),
            "avg_loss_cluster_size": avg_cluster,
        },
        "by_setup": _by_group(trades, "setup"),
        "exit_reasons": _exit_reason_table(trades),
        "confidence_sweep": _confidence_sweep(trades),
        "high_confidence_failures": _high_confidence_failures(trades),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="compute trading loss statistics (jsonl event-stream or flat trades file).")
    parser.add_argument("file", help="path to trades jsonl/csv/json/excel file.")
    parser.add_argument("--out", help="write json output to this file (default: stdout).")
    args = parser.parse_args(argv)

    try:
        result = compute(args.file)
    except RuntimeError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("error: file not found: %s" % args.file, file=sys.stderr)
        return 1

    text = json.dumps(result, indent=2, default=str)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
