"""Parse a Prosperity live submission log JSON and extract:
  - Submission metadata
  - Per-product final PnL
  - Own trades (counts, sizes, by product)
  - Algo/sandbox logs (if any)
"""
import json
import sys
import re
from collections import defaultdict
from pathlib import Path


def parse_log(path: Path):
    raw = path.read_text()
    obj = json.loads(raw)
    print(f"Submission ID: {obj.get('submissionId', 'unknown')}")
    print(f"Top-level keys: {list(obj.keys())}")
    return obj


def extract_pnl_from_activities(activities_csv: str):
    """activitiesLog is semicolon-CSV; profit_and_loss is the last column.
    Returns final PnL per product (last row per product per day)."""
    lines = activities_csv.strip().split("\n")
    header = lines[0].split(";")
    pnl_idx = header.index("profit_and_loss")
    prod_idx = header.index("product")
    day_idx = header.index("day")
    ts_idx = header.index("timestamp")

    # For each (day, product), keep the LAST PnL we see
    last_pnl = {}  # (day, product) -> (ts, pnl)
    for row in lines[1:]:
        cols = row.split(";")
        if len(cols) <= pnl_idx: continue
        day = int(cols[day_idx])
        prod = cols[prod_idx]
        try:
            ts = int(cols[ts_idx])
            pnl = float(cols[pnl_idx])
        except ValueError:
            continue
        key = (day, prod)
        if key not in last_pnl or ts > last_pnl[key][0]:
            last_pnl[key] = (ts, pnl)
    return last_pnl


def extract_own_trades(obj):
    """Look for trades log."""
    # Various keys to check
    for key in ("ownTrades", "trades", "tradeLog"):
        if key in obj:
            return obj[key]
    return None


def main():
    path = Path(sys.argv[1])
    obj = parse_log(path)

    # 1. Per-product PnL from activities log
    if "activitiesLog" in obj:
        pnl = extract_pnl_from_activities(obj["activitiesLog"])
        # Group by day
        by_day = defaultdict(list)
        for (day, prod), (ts, p) in pnl.items():
            by_day[day].append((prod, p))

        print("\n" + "=" * 70)
        print("Per-product PnL by day (from activitiesLog last row per product):")
        print("=" * 70)
        all_total = 0
        for day in sorted(by_day):
            items = sorted(by_day[day], key=lambda x: x[0])
            print(f"\nDay {day}:")
            day_total = 0
            for prod, p in items:
                print(f"  {prod:>22}  {p:>+10,.0f}")
                day_total += p
            print(f"  {'TOTAL':>22}  {day_total:>+10,.0f}")
            all_total += day_total
        print(f"\nGRAND TOTAL across all days: {all_total:>+10,.0f}")

    # 2. Trades log
    trades = extract_own_trades(obj)
    if trades:
        if isinstance(trades, str):
            # CSV string
            lines = trades.strip().split("\n")
            print(f"\n{len(lines)-1} own trades (csv format)")
            print(lines[0])
            for line in lines[1:6]:
                print(line)
        elif isinstance(trades, list):
            print(f"\n{len(trades)} own trades (list format)")
            # Group by symbol
            by_sym = defaultdict(list)
            for t in trades:
                if isinstance(t, dict):
                    sym = t.get("symbol", "?")
                    by_sym[sym].append(t)
            print(f"\n{'symbol':>22}  {'#trades':>8}  {'total_qty':>10}  {'avg_qty':>8}  {'avg_price':>10}")
            for sym in sorted(by_sym):
                ts_list = by_sym[sym]
                qty_total = sum(abs(t.get("quantity", 0)) for t in ts_list)
                qty_avg = qty_total / len(ts_list) if ts_list else 0
                px_avg = sum(t.get("price", 0) for t in ts_list) / len(ts_list) if ts_list else 0
                print(f"  {sym:>22}  {len(ts_list):>8}  {qty_total:>10}  {qty_avg:>8.1f}  {px_avg:>10.2f}")

    # 3. Sandbox / algo logs
    for key in ("sandboxLog", "algoLog", "tradeLog", "logs"):
        if key in obj:
            content = obj[key]
            if isinstance(content, str):
                lines = content.strip().split("\n")
                print(f"\n{key}: {len(lines)} lines, sample:")
                for line in lines[:5]:
                    print(f"  {line}")

    # 4. Trade history detailed analysis
    if "tradeHistory" in obj:
        th = obj["tradeHistory"]
        if isinstance(th, list):
            print(f"\n=== Trade history: {len(th)} trades ===")
            by_sym = defaultdict(list)
            for t in th:
                if isinstance(t, dict):
                    sym = t.get("symbol", "?")
                    by_sym[sym].append(t)
            print(f"\n{'symbol':>22}  {'#trades':>8}  {'total_qty':>10}  {'mean_qty':>10}  {'mean_px':>10}")
            for sym in sorted(by_sym):
                ts_list = by_sym[sym]
                if not ts_list: continue
                qtys = [t.get("quantity", 0) for t in ts_list]
                pxs  = [t.get("price", 0) for t in ts_list]
                # Filter to only OUR trades (buyer or seller is "SUBMISSION")
                our = [t for t in ts_list if t.get("buyer") == "SUBMISSION" or t.get("seller") == "SUBMISSION"]
                if our:
                    our_buys = sum(abs(t.get("quantity", 0)) for t in our if t.get("buyer") == "SUBMISSION")
                    our_sells = sum(abs(t.get("quantity", 0)) for t in our if t.get("seller") == "SUBMISSION")
                    print(f"  {sym:>22}  {len(our):>8}  buys={our_buys:>4} sells={our_sells:>4}")
                else:
                    print(f"  {sym:>22}  {len(ts_list):>8}  (no SUBMISSION trades)")
        elif isinstance(th, str):
            lines = th.strip().split("\n")
            print(f"\nTrade history (csv): {len(lines)-1} rows")
            print(lines[0])
            # Sample
            for line in lines[1:5]:
                print(f"  {line}")


if __name__ == "__main__":
    main()
