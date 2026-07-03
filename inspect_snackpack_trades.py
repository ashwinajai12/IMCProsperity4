"""Inspect SNACKPACK_CHOCOLATE and SNACKPACK_VANILLA trades from a v3 backtest log."""
import json, re
from pathlib import Path
import pandas as pd
import numpy as np

LOG = Path("/tmp/snk_log.log")


def parse_log():
    text = LOG.read_text()
    a_start = text.index("Activities log:\n") + len("Activities log:\n")
    t_start = text.index("\nTrade History:\n")
    activities_csv = text[a_start:t_start]
    rows = []
    cols = None
    for i, line in enumerate(activities_csv.splitlines()):
        if i == 0:
            cols = line.split(";")
            continue
        if not line.strip():
            continue
        rows.append(dict(zip(cols, line.split(";"))))
    df = pd.DataFrame(rows)
    for c in df.columns:
        if c == "product":
            continue
        df[c] = pd.to_numeric(df[c], errors="coerce")

    th_start = text.index("Trade History:\n") + len("Trade History:\n")
    cleaned = re.sub(r",(\s*[}\]])", r"\1", text[th_start:].strip())
    trades = json.loads(cleaned)
    return df, trades


def position_track(df, trades, product):
    df = df[df["product"] == product].sort_values(["day", "timestamp"]).reset_index(drop=True)
    pos_by_ts = {}
    pos = 0
    our = sorted([t for t in trades if t["symbol"] == product and (t["buyer"] == "SUBMISSION" or t["seller"] == "SUBMISSION")],
                 key=lambda x: (x.get("day", 0), x["timestamp"]))
    for tr in our:
        side = +1 if tr["buyer"] == "SUBMISSION" else -1
        pos += side * tr["quantity"]
        pos_by_ts[(tr.get("day"), tr["timestamp"])] = pos
    return df, our


def hdr(s): print(f"\n{'='*82}\n{s}\n{'='*82}")


def analyze(product):
    df, trades = parse_log()
    df_p = df[df["product"] == product].sort_values(["day", "timestamp"]).reset_index(drop=True)
    our = [t for t in trades if t["symbol"] == product and (t["buyer"] == "SUBMISSION" or t["seller"] == "SUBMISSION")]
    market = [t for t in trades if t["symbol"] == product and t["buyer"] != "SUBMISSION" and t["seller"] != "SUBMISSION"]

    hdr(f"=== {product} ===")
    print(f"  Activities ticks: {len(df_p)}")
    print(f"  Our fills: {len(our)} (volume = {sum(t['quantity'] for t in our)})")
    print(f"  Market trades visible: {len(market)} (volume = {sum(t['quantity'] for t in market)})")
    if df_p.empty:
        return
    print(f"  Final PnL: ${df_p['profit_and_loss'].iloc[-1]:+,.0f}")

    # Direction breakdown
    buys = [t for t in our if t["buyer"] == "SUBMISSION"]
    sells = [t for t in our if t["seller"] == "SUBMISSION"]
    print(f"  Buys: {len(buys)} fills (qty {sum(t['quantity'] for t in buys)}), avg price ${np.mean([t['price'] for t in buys]):.2f}" if buys else "  Buys: 0")
    print(f"  Sells: {len(sells)} fills (qty {sum(t['quantity'] for t in sells)}), avg price ${np.mean([t['price'] for t in sells]):.2f}" if sells else "  Sells: 0")

    # Per-day breakdown
    by_day = {}
    for t in our:
        d = t.get("day", 0)
        by_day.setdefault(d, []).append(t)
    print(f"\n  Fills per day:")
    for d in sorted(by_day.keys()):
        ts = by_day[d]
        b = sum(t["quantity"] for t in ts if t["buyer"] == "SUBMISSION")
        s = sum(t["quantity"] for t in ts if t["seller"] == "SUBMISSION")
        print(f"    Day {d}: {len(ts)} fills  buy_vol={b}  sell_vol={s}")

    # Track position over time + PnL contribution per day
    pos = 0
    print(f"\n  Position trajectory (sample, every Nth fill):")
    show_every = max(1, len(our) // 20)
    for i, tr in enumerate(sorted(our, key=lambda x: (x.get("day", 0), x["timestamp"]))):
        side = +1 if tr["buyer"] == "SUBMISSION" else -1
        pos += side * tr["quantity"]
        if i % show_every == 0 or i < 5:
            d = tr.get("day", 0)
            ts = tr["timestamp"]
            sign = "BUY" if side > 0 else "SELL"
            print(f"    d{d} t={ts:>7} {sign:>4} {tr['quantity']:>2} @ ${tr['price']:>8}  → pos={pos:+}")

    # Spread analysis at fill time
    print(f"\n  Avg spread at fill time:")
    df_p["spread"] = df_p["ask_price_1"] - df_p["bid_price_1"]
    fill_spreads = []
    for tr in our:
        d = tr.get("day", 0); ts = tr["timestamp"]
        match = df_p[(df_p["day"] == d) & (df_p["timestamp"] == ts)]
        if not match.empty:
            fill_spreads.append(match["spread"].iloc[0])
    if fill_spreads:
        print(f"    n={len(fill_spreads)}, mean={np.mean(fill_spreads):.2f}, median={np.median(fill_spreads):.0f}, min={min(fill_spreads):.0f}, max={max(fill_spreads):.0f}")

    # Mid drift behavior
    print(f"\n  Mid-price drift per day:")
    for d, g in df_p.groupby("day"):
        m = g["mid_price"].dropna()
        if len(m) >= 2:
            print(f"    Day {int(d)}: first={m.iloc[0]:,.1f}  last={m.iloc[-1]:,.1f}  drift={m.iloc[-1]-m.iloc[0]:+,.0f}")


for prod in ["SNACKPACK_CHOCOLATE", "SNACKPACK_VANILLA"]:
    analyze(prod)
