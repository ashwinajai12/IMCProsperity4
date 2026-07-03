"""
IMC Prosperity 4 — Round 3 submission
VEV_4000 synthetic forward arbitrage only.

VEV_4000 is deep ITM on VELVETFRUIT_EXTRACT (spot ≈ 5250), so intrinsic ≈ 1250
and time value ≈ 0. Behaves as a synthetic long on VELVETFRUIT (delta ≈ 1).
Premium (market_price - intrinsic) is strongly mean-reverting; the market
posts a wide bid/ask (~20), so we sit inside at fair±1 and take aggressively
when market crosses fair by SYN_TAKE_THRESHOLD.
"""

from typing import Dict, List, Optional, Tuple

try:
    from datamodel import OrderDepth, TradingState, Order
except ModuleNotFoundError:
    class Order:
        def __init__(self, s, p, q): self.symbol=s; self.price=p; self.quantity=q
    class OrderDepth:
        def __init__(self): self.buy_orders={}; self.sell_orders={}
    class TradingState:
        def __init__(self):
            self.order_depths={}; self.position={}
            self.own_trades={}; self.market_trades={}
            self.traderData=""; self.timestamp=0

# ── Position limit (verify against game rules) ─────────────────────────────
VEV_4000_LIMIT = 300

# ── Strategy parameters ────────────────────────────────────────────────────
SYN_STRIKE         = 4000
SYN_PASSIVE_EDGE   = 3     # passive quotes at fair ± 3 (wider = more PnL per fill)
SYN_PASSIVE_SIZE   = 20    # smaller size = less inventory risk
SYN_TAKE_SIZE      = 40    # cap never binds — actual fills limited by book depth
SYN_TAKE_THRESHOLD = 0.5   # take when market deviates from intrinsic by >=0.5 ticks


def _best_bid_ask(depth: OrderDepth) -> Tuple[Optional[int], Optional[int]]:
    bb = max(depth.buy_orders)  if depth.buy_orders  else None
    ba = min(depth.sell_orders) if depth.sell_orders else None
    return bb, ba


def _wall_mid(depth: OrderDepth) -> Optional[float]:
    """Mid of highest-volume bid and highest-volume ask.
    sell_orders volumes are stored as negative ints in Prosperity — most volume = most negative."""
    if depth is None or not depth.buy_orders or not depth.sell_orders:
        return None
    bid_wall = max(depth.buy_orders,  key=lambda p: depth.buy_orders[p])
    ask_wall = min(depth.sell_orders, key=lambda p: depth.sell_orders[p])
    return (bid_wall + ask_wall) / 2.0


class Trader:

    def run(self, state: TradingState):
        result: Dict[str, List[Order]] = {}

        vev_depth = state.order_depths.get("VELVETFRUIT_EXTRACT")
        S = _wall_mid(vev_depth)
        if S is None:
            return result, 0, ""

        sym = f"VEV_{SYN_STRIKE}"
        depth = state.order_depths.get(sym)
        if depth is None:
            return result, 0, ""

        bb, ba = _best_bid_ask(depth)
        if bb is None or ba is None:
            return result, 0, ""

        fair     = max(S - SYN_STRIKE, 0.0)
        fair_int = int(round(fair))
        cur_pos  = state.position.get(sym, 0)
        buy_cap  = VEV_4000_LIMIT - cur_pos
        sell_cap = VEV_4000_LIMIT + cur_pos

        orders: List[Order] = []

        # Aggressive takes when market crosses fair
        buy_dev = fair - ba
        if buy_cap > 0 and buy_dev >= SYN_TAKE_THRESHOLD:
            qty = min(-depth.sell_orders[ba], buy_cap, SYN_TAKE_SIZE)
            if qty > 0:
                orders.append(Order(sym, ba, qty))
                buy_cap -= qty

        sell_dev = bb - fair
        if sell_cap > 0 and sell_dev >= SYN_TAKE_THRESHOLD:
            qty = min(depth.buy_orders[bb], sell_cap, SYN_TAKE_SIZE)
            if qty > 0:
                orders.append(Order(sym, bb, -qty))
                sell_cap -= qty

        # Passive quotes inside the wide market spread
        passive_bid = fair_int - SYN_PASSIVE_EDGE
        passive_ask = fair_int + SYN_PASSIVE_EDGE

        if buy_cap > 0 and passive_bid > bb and passive_bid < ba:
            orders.append(Order(sym, passive_bid, min(buy_cap, SYN_PASSIVE_SIZE)))

        if sell_cap > 0 and passive_ask < ba and passive_ask > bb:
            orders.append(Order(sym, passive_ask, -min(sell_cap, SYN_PASSIVE_SIZE)))

        if orders:
            result[sym] = orders

        return result, 0, ""
