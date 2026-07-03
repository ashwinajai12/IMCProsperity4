"""
HYDROGEL_PACK undercut market-maker.

Thesis (from R4 EDA):
  - Mark 14 quotes a fixed 16-wide book around mid (passive maker, std=0).
  - Mark 38 is a price-blind taker who deterministically lifts/hits the inside
    quote whatever level it's at (verified: edge_vs_mid == half_spread, std=0
    in every spread bucket).
  - Mark 22 occasionally sits inside at +/-4 (rare; 5.84% of snapshots).

Strategy:
  Quote one tick inside the prevailing BBO. Mark 38 will hit you instead of
  whoever was the prior inside maker. Default depth k = 7 captures Mark 38's
  flow when only Mark 14 is in the book; falls to (half_spread - 1) when a
  tighter quoter (Mark 22) is inside, so we still undercut.

  Inventory skew shifts the perceived fair against the position so we lean
  back to flat; size on the side that would extend position is reduced when
  approaching the limit.

  No taking: the whole edge is making. We never cross the spread ourselves.

Other products: no-op (this file is for isolated Hydrogel PnL measurement).
"""
import json
from typing import Dict, List, Tuple

try:
    from datamodel import OrderDepth, TradingState, Order
except ModuleNotFoundError:
    class Order:
        def __init__(self, symbol, price, quantity):
            self.symbol = symbol; self.price = price; self.quantity = quantity
    class OrderDepth:
        def __init__(self): self.buy_orders = {}; self.sell_orders = {}
    class TradingState:
        def __init__(self):
            self.order_depths = {}; self.position = {}
            self.own_trades = {}; self.market_trades = {}
            self.traderData = ""; self.timestamp = 0


SYM = "HYDROGEL_PACK"
LIMIT = 200

# Quoting depth (per side, in ticks). 7 = undercut Mark 14 by 1.
DEFAULT_K = 7
# Minimum k — never quote at mid (prevents zero-edge fills).
MIN_K = 1
# Always undercut whoever is on the inside by this many ticks.
UNDERCUT_BY = 1

# Per-quote size cap.
SIZE = 30
# Inventory skew: shift fair by SKEW_TICKS_AT_LIMIT * (pos / LIMIT).
# Positive pos -> fair lower -> we sell more eagerly, buy less.
SKEW_TICKS_AT_LIMIT = 4.0


def _bbo(depth: OrderDepth):
    if not depth.buy_orders or not depth.sell_orders:
        return None, None
    return max(depth.buy_orders), min(depth.sell_orders)


class Trader:

    def run(self, state: TradingState) -> Tuple[Dict[str, List[Order]], int, str]:
        result: Dict[str, List[Order]] = {}

        if SYM in state.order_depths:
            orders = self._make(state)
            if orders:
                result[SYM] = orders

        return result, 0, ""

    def _make(self, state: TradingState) -> List[Order]:
        depth = state.order_depths[SYM]
        bb, ba = _bbo(depth)
        if bb is None or ba is None:
            return []
        if ba <= bb:  # crossed/locked book — stand down
            return []

        mid = (bb + ba) / 2.0
        spread = ba - bb
        pos = state.position.get(SYM, 0)

        # Choose half-spread to quote at: 1 inside the prevailing BBO,
        # capped at DEFAULT_K, floored at MIN_K.
        half_spread = spread / 2.0
        k = min(DEFAULT_K, max(MIN_K, int(half_spread - UNDERCUT_BY)))

        # Inventory-skewed fair: long -> fair lower (encourage selling).
        skew = -SKEW_TICKS_AT_LIMIT * (pos / LIMIT)
        fair = mid + skew

        bid_px = int(round(fair - k))
        ask_px = int(round(fair + k))
        # Defensive: ensure we don't quote through the existing market.
        bid_px = min(bid_px, ba - 1)
        ask_px = max(ask_px, bb + 1)
        # And don't quote a crossed self-book.
        if bid_px >= ask_px:
            return []

        # Sizing: respect position limit.
        long_room  = LIMIT - pos        # capacity to add long
        short_room = LIMIT + pos        # capacity to add short
        bid_size = max(0, min(SIZE, long_room))
        ask_size = max(0, min(SIZE, short_room))

        out: List[Order] = []
        if bid_size > 0:
            out.append(Order(SYM, bid_px, +bid_size))
        if ask_size > 0:
            out.append(Order(SYM, ask_px, -ask_size))
        return out
