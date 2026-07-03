import csv
import io
import json
import sys
from collections import defaultdict
from pathlib import Path

from datamodel import Listing, Observation, OrderDepth, Trade, TradingState
from galaxy_trader_v3 import (
    GALAXY_PARTNER_PARAMS,
    LEADLAG_TAKES,
    MM_PRODUCTS,
    PEBBLES_PADDING,
    TOXICITY_FILTERS,
    Trader,
    _is_eod,
)


LIMIT = 10


def parse(path: Path):
    obj = json.loads(path.read_text())
    rows = list(csv.DictReader(io.StringIO(obj["activitiesLog"]), delimiter=";"))
    by_ts = defaultdict(dict)
    for r in rows:
        ts = int(r["timestamp"])
        product = r["product"]
        by_ts[ts][product] = r

    own_by_ts = defaultdict(list)
    for t in obj.get("tradeHistory", []):
        if t.get("buyer") == "SUBMISSION" or t.get("seller") == "SUBMISSION":
            own_by_ts[int(t["timestamp"])].append(t)
    return obj, by_ts, own_by_ts


def order_depth(row):
    od = OrderDepth()
    for i in (1, 2, 3):
        bp = row.get(f"bid_price_{i}", "")
        bv = row.get(f"bid_volume_{i}", "")
        if bp and bv:
            od.buy_orders[int(bp)] = int(bv)
        ap = row.get(f"ask_price_{i}", "")
        av = row.get(f"ask_volume_{i}", "")
        if ap and av:
            od.sell_orders[int(ap)] = -int(av)
    return od


def apply_fill(position, t):
    qty = int(t["quantity"])
    sym = t["symbol"]
    if t.get("buyer") == "SUBMISSION":
        position[sym] += qty
    elif t.get("seller") == "SUBMISSION":
        position[sym] -= qty


def main():
    path = Path(sys.argv[1])
    obj, by_ts, own_by_ts = parse(path)
    trader = Trader()
    trader_data = ""
    position = defaultdict(int)
    pending_fill_ts = sorted(own_by_ts)
    fill_i = 0

    products_seen = sorted({p for snap in by_ts.values() for p in snap})
    pebbles_quoted = {p for p, pad in PEBBLES_PADDING.items() if pad < 999}
    leadlag_followers = {follower for _, follower, _, _, _ in LEADLAG_TAKES}
    target_products = set(MM_PRODUCTS) | set(GALAXY_PARTNER_PARAMS) | pebbles_quoted | leadlag_followers
    toxicity_products = set(MM_PRODUCTS) | set(GALAXY_PARTNER_PARAMS)
    skipped = set(products_seen) - target_products
    timestamps = sorted(by_ts)

    issues = []
    order_counts = defaultdict(int)
    quote_side_counts = defaultdict(lambda: {"BUY": 0, "SELL": 0})
    max_abs_position = defaultdict(int)
    generated_not_filled = defaultdict(int)
    fill_counts = defaultdict(lambda: {"BUY": 0, "SELL": 0, "QBUY": 0, "QSELL": 0})

    for ts in timestamps:
        while fill_i < len(pending_fill_ts) and pending_fill_ts[fill_i] < ts:
            fts = pending_fill_ts[fill_i]
            for t in own_by_ts[fts]:
                apply_fill(position, t)
                sym = t["symbol"]
                side = "BUY" if t.get("buyer") == "SUBMISSION" else "SELL"
                fill_counts[sym][side] += 1
                fill_counts[sym]["Q" + side] += int(t["quantity"])
                max_abs_position[sym] = max(max_abs_position[sym], abs(position[sym]))
                if abs(position[sym]) > LIMIT:
                    issues.append((ts, sym, "position_limit_after_fill", position[sym]))
            fill_i += 1

        depths = {p: order_depth(r) for p, r in by_ts[ts].items()}
        listings = {p: Listing(p, p, "XIRECS") for p in depths}
        try:
            prior = json.loads(trader_data) if trader_data else {}
        except Exception:
            prior = {}
        timeout_active_by_sym = {}
        for sym, od in depths.items():
            p = GALAXY_PARTNER_PARAMS.get(sym)
            if p is None or not od.buy_orders or not od.sell_orders:
                continue
            best_bid = max(od.buy_orders)
            best_ask = min(od.sell_orders)
            touch_mid = (best_bid + best_ask) / 2.0
            pos = position[sym]
            timeout_active = False
            if abs(pos) >= LIMIT:
                rec = prior.get(f"gpp_{sym}")
                if rec is None:
                    rec = {"entry_mid": touch_mid, "long": pos > 0}
                drift = touch_mid - rec["entry_mid"]
                if rec["long"] and drift <= -p["PIN_TIMEOUT_TICKS"]:
                    timeout_active = True
                elif (not rec["long"]) and drift >= p["PIN_TIMEOUT_TICKS"]:
                    timeout_active = True
            timeout_active_by_sym[sym] = timeout_active

        state = TradingState(
            trader_data,
            ts,
            listings,
            depths,
            {},
            {},
            dict(position),
            Observation({}, {}),
        )
        result, conversions, trader_data = trader.run(state)

        for sym, orders in result.items():
            if sym in skipped and orders and not _is_eod(ts):
                issues.append((ts, sym, "order_for_skipped_product", orders))
            if sym not in depths:
                issues.append((ts, sym, "order_for_missing_depth", orders))
                continue
            od = depths[sym]
            if not od.buy_orders or not od.sell_orders:
                continue
            timeout_active = timeout_active_by_sym.get(sym, False)
            best_bid = max(od.buy_orders)
            best_ask = min(od.sell_orders)
            bid_vol = od.buy_orders[best_bid]
            ask_vol = abs(od.sell_orders[best_ask])
            imbalance = bid_vol / (bid_vol + ask_vol)

            net_buy = sum(o.quantity for o in orders if o.quantity > 0)
            net_sell = sum(o.quantity for o in orders if o.quantity < 0)
            if position[sym] + net_buy > LIMIT:
                issues.append((ts, sym, "buy_capacity_breach", position[sym], net_buy, orders))
            if position[sym] + net_sell < -LIMIT:
                issues.append((ts, sym, "sell_capacity_breach", position[sym], net_sell, orders))

            has_buy = False
            has_sell = False
            crossing_allowed = timeout_active or _is_eod(ts) or sym in leadlag_followers
            for o in orders:
                order_counts[sym] += 1
                if o.quantity == 0:
                    issues.append((ts, sym, "zero_qty_order", o))
                if not isinstance(o.price, int):
                    issues.append((ts, sym, "non_int_price", o))
                if o.quantity > 0:
                    has_buy = True
                    quote_side_counts[sym]["BUY"] += 1
                    if o.price >= best_ask and not crossing_allowed:
                        issues.append((ts, sym, "unexpected_crossing_buy", o, best_bid, best_ask))
                elif o.quantity < 0:
                    has_sell = True
                    quote_side_counts[sym]["SELL"] += 1
                    if o.price <= best_bid and not crossing_allowed:
                        issues.append((ts, sym, "unexpected_crossing_sell", o, best_bid, best_ask))

            rules = TOXICITY_FILTERS.get(sym, ()) if sym in toxicity_products else ()
            if not timeout_active and not _is_eod(ts) and sym not in leadlag_followers:
                for low, high, side in rules:
                    if low <= imbalance < high:
                        if side == "BUY" and has_buy:
                            issues.append((ts, sym, "toxicity_buy_not_pulled", imbalance, orders))
                        if side == "SELL" and has_sell:
                            issues.append((ts, sym, "toxicity_sell_not_pulled", imbalance, orders))

    # Apply fills at final timestamp too for max position report.
    while fill_i < len(pending_fill_ts):
        fts = pending_fill_ts[fill_i]
        for t in own_by_ts[fts]:
            apply_fill(position, t)
            sym = t["symbol"]
            side = "BUY" if t.get("buyer") == "SUBMISSION" else "SELL"
            fill_counts[sym][side] += 1
            fill_counts[sym]["Q" + side] += int(t["quantity"])
            max_abs_position[sym] = max(max_abs_position[sym], abs(position[sym]))
        fill_i += 1

    print(f"submission={obj.get('submissionId')}")
    print(f"ticks={len(timestamps)} range={timestamps[0]}..{timestamps[-1]} products_seen={len(products_seen)}")
    print(f"target_products={len(target_products)} skipped_seen={len(skipped)}")
    print("skipped_seen=" + ",".join(skipped))
    print(f"issues={len(issues)}")
    for issue in issues[:40]:
        print("ISSUE", issue)
    if len(issues) > 40:
        print(f"... {len(issues) - 40} more")

    print("\nGenerated order counts:")
    for sym, n in sorted(order_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        sides = quote_side_counts[sym]
        fills = fill_counts[sym]
        print(
            f"{sym:<34} orders={n:>5} buy_q={sides['BUY']:>4} sell_q={sides['SELL']:>4} "
            f"fills B/S={fills['BUY']:>3}/{fills['SELL']:<3} qty B/S={fills['QBUY']:>3}/{fills['QSELL']:<3} "
            f"max_abs_pos={max_abs_position[sym]:>2} final_pos={position[sym]:>3}"
        )

    print("\nOwn fills on products with no generated orders in replay:")
    for sym, fills in sorted(fill_counts.items()):
        if fills["BUY"] or fills["SELL"]:
            if order_counts[sym] == 0:
                print(sym, fills, "final_pos", position[sym])


if __name__ == "__main__":
    main()
