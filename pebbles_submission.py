"""R5 PEBBLES patient market maker — IMC submission.

5-leg basket-flat: penny XS/S (tight L1, capture queue priority),
sit XL at L1 (wide L1, full half-spread per fill), armor M/L with +2
ticks (sit deeper to demand premium, treat fills as adverse-selection insurance).

Why 5 legs instead of dropping toxic ones: with all 5 quoted, +N on every
leg is structurally delta-neutral (XS+S+M+L+XL ≡ 50,000). Dropping legs
leaves directional exposure to the dropped legs' price drift.

Local backtest on R5 days 5-2/5-3/5-4: $98,766 total.
"""
import math

try:
    from datamodel import Order, TradingState
except ImportError:
    from prosperity3bt.datamodel import Order, TradingState


PEBBLES_MEMBERS = (
    "PEBBLES_XS",
    "PEBBLES_S",
    "PEBBLES_M",
    "PEBBLES_L",
    "PEBBLES_XL",
)
BASKET_FV = 50_000
CLIP_SIZE = 3  # Add this to your class variables


class Trader:
    MAX_POSITION = 10
    CLIP_SIZE = 3

    PEBBLES_PADDING = {
        "PEBBLES_XS": -1,  # Sit at L1
        "PEBBLES_S":  -1,  # Sit at L1
        "PEBBLES_M":  2,  # Armor +2 — survive adverse selection on the tight leg
        "PEBBLES_L":  2,  # Armor +2 — addresses the −$29k bleeder
        "PEBBLES_XL": 0,  # Sit at L1 (wide-σ winner, full half-spread)
    }

    def run(self, state):
        result = {}
        self._mm_pebbles(state, result)
        return result, 0, ""

    def _mm_pebbles(self, state, result):
        bids, asks, mids = {}, {}, {}

        for p in PEBBLES_MEMBERS:
            od = state.order_depths.get(p)
            if od is None or not od.buy_orders or not od.sell_orders:
                return
            bids[p] = max(od.buy_orders.keys())
            asks[p] = min(od.sell_orders.keys())
            mids[p] = (bids[p] + asks[p]) / 2.0

        for p in PEBBLES_MEMBERS:
            pad = self.PEBBLES_PADDING.get(p, 0)

            fair = BASKET_FV - sum(mids[q] for q in PEBBLES_MEMBERS if q != p)
            half_spread = (asks[p] - bids[p]) / 2.0
            bid_px = math.floor(fair - half_spread - pad)
            ask_px = math.ceil(fair + half_spread + pad)

            if bid_px >= asks[p]:
                bid_px = asks[p] - 1
            if ask_px <= bids[p]:
                ask_px = bids[p] + 1
            if bid_px >= ask_px:
                continue

            pos = state.position.get(p, 0)
            orders = []
            CLIP_SIZE = 3  # Add this to your class variables

    # Inside your loop:
            max_buy = self.MAX_POSITION - pos
            max_sell = -self.MAX_POSITION - pos
            buy_qty = min(max_buy, self.CLIP_SIZE)
            sell_qty = max(max_sell, -self.CLIP_SIZE)
            
            if buy_qty > 0:
                orders.append(Order(p, bid_px, buy_qty))
            if sell_qty < 0:
                orders.append(Order(p, ask_px, sell_qty))
            if orders:
                result.setdefault(p, []).extend(orders)
