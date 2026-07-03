"""PEBBLES patient MM with arbitrary leg subset to drop. Set DROP=PEBBLES_M,PEBBLES_L
(comma-separated) to skip multiple legs. Fair value still uses all 5 mids."""
from __future__ import annotations
import math
import os

try:
    from datamodel import Order, TradingState
except ImportError:
    from prosperity3bt.datamodel import Order, TradingState


PEBBLES_MEMBERS = (
    "PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL",
)
BASKET_FV = 50_000

DROP_SET = set(p.strip() for p in os.environ.get("DROP", "").split(",") if p.strip())
PADDING = int(os.environ.get("PAD", "-1"))
QUOTING_MEMBERS = tuple(p for p in PEBBLES_MEMBERS if p not in DROP_SET)


class Trader:
    MAX_POSITION = 10

    def run(self, state: TradingState):
        result: dict[str, list[Order]] = {}
        bids, asks, mids = {}, {}, {}
        for p in PEBBLES_MEMBERS:
            od = state.order_depths.get(p)
            if od is None or not od.buy_orders or not od.sell_orders:
                return result, 0, ""
            bids[p] = max(od.buy_orders.keys())
            asks[p] = min(od.sell_orders.keys())
            mids[p] = (bids[p] + asks[p]) / 2.0

        for p in QUOTING_MEMBERS:
            fair = BASKET_FV - sum(mids[q] for q in PEBBLES_MEMBERS if q != p)
            half_spread = (asks[p] - bids[p]) / 2.0
            bid_px = math.floor(fair - half_spread - PADDING)
            ask_px = math.ceil(fair + half_spread + PADDING)
            if bid_px >= asks[p]:
                bid_px = asks[p] - 1
            if ask_px <= bids[p]:
                ask_px = bids[p] + 1
            if bid_px >= ask_px:
                continue
            pos = state.position.get(p, 0)
            orders: list[Order] = []
            buy_qty = self.MAX_POSITION - pos
            sell_qty = -self.MAX_POSITION - pos
            if buy_qty > 0:
                orders.append(Order(p, bid_px, buy_qty))
            if sell_qty < 0:
                orders.append(Order(p, ask_px, sell_qty))
            if orders:
                result.setdefault(p, []).extend(orders)
        return result, 0, ""
