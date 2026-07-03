"""Same patient PEBBLES MM but with a configurable padding (extra ticks beyond
the half-spread floor/ceil). Padding=0 reproduces v1; >0 makes us more patient
on tight-spread legs so adverse fills don't bleed us on M/L.
"""
from __future__ import annotations
import math

try:
    from datamodel import Order, TradingState
except ImportError:
    from prosperity3bt.datamodel import Order, TradingState


PEBBLES_MEMBERS = (
    "PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL",
)
BASKET_FV = 50_000


class Trader:
    MAX_POSITION = 10
    PADDING = -1  # extra ticks beyond half_spread on each side

    def run(self, state: TradingState):
        result: dict[str, list[Order]] = {}
        self._mm_pebbles(state, result)
        return result, 0, ""

    def _mm_pebbles(self, state: TradingState, result: dict) -> None:
        bids, asks, mids = {}, {}, {}
        for p in PEBBLES_MEMBERS:
            od = state.order_depths.get(p)
            if od is None or not od.buy_orders or not od.sell_orders:
                return
            bids[p] = max(od.buy_orders.keys())
            asks[p] = min(od.sell_orders.keys())
            mids[p] = (bids[p] + asks[p]) / 2.0

        for p in PEBBLES_MEMBERS:
            fair = BASKET_FV - sum(mids[q] for q in PEBBLES_MEMBERS if q != p)
            half_spread = (asks[p] - bids[p]) / 2.0
            bid_px = math.floor(fair - half_spread - self.PADDING)
            ask_px = math.ceil(fair + half_spread + self.PADDING)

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
