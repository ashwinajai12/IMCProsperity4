"""
Pure bot-follow strategy. No market-making, no options pricing — only mirror
the right bot's position on each product.

Rules (sign convention: weight > 0 = follow, weight < 0 = fade):
  HYDROGEL_PACK:        +Mark 14, −Mark 38
  VELVETFRUIT_EXTRACT:  +Mark 67, −Mark 49, −Mark 22
  VEV_4000:             +Mark 14, −Mark 38

Each tick we update a running net position for every (bot, product) from the
trade tape, compute target = scale * Σ weight × bot_pos, clip to limit, and
cross the spread to drive our own position toward target.
"""

import json
from typing import Dict, List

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


POSITION_LIMITS: Dict[str, int] = {
    "HYDROGEL_PACK": 200,
    "VELVETFRUIT_EXTRACT": 200,
    **{f"VEV_{k}": 300 for k in [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]},
}

FOLLOW_RULES: Dict[str, Dict[str, float]] = {
    "HYDROGEL_PACK": {
        "Mark 14": -1.0,
        "Mark 38":  1.0,
    },
    "VELVETFRUIT_EXTRACT": {
        "Mark 67": -1.0,
        "Mark 49":  1.0,
        "Mark 22":  0.7,
    },
    "VEV_4000": {
        "Mark 14": -1.0,
        "Mark 38":  1.0,
    },
}

# Scale signal → target. 1.0 = mirror exactly. Lower = damped, higher = leveraged.
TARGET_SCALE: Dict[str, float] = {
    "HYDROGEL_PACK":      1.0,
    "VELVETFRUIT_EXTRACT": 1.0,
    "VEV_4000":           1.0,
}

# Cap aggressive crossing per tick to limit slippage.
MAX_AGGRO_SIZE = 50

# Reset bot position trackers at day boundaries (timestamp reset detects rollover).
RESET_ON_DAY = True


def _best_bid_ask(depth):
    bb = max(depth.buy_orders.keys()) if depth.buy_orders else None
    ba = min(depth.sell_orders.keys()) if depth.sell_orders else None
    return bb, ba


class Trader:
    def run(self, state: TradingState):
        result: Dict[str, List[Order]] = {}

        td: dict = {}
        if state.traderData:
            try:
                td = json.loads(state.traderData)
            except (json.JSONDecodeError, ValueError):
                td = {}

        # Per-bot per-product running net position (qty as buyer minus qty as seller).
        bot_pos: Dict[str, Dict[str, int]] = td.get("bot_pos", {})

        # Day rollover: timestamp goes backward when day flips.
        last_ts: int = td.get("last_ts", 0)
        if RESET_ON_DAY and state.timestamp < last_ts - 1000:
            bot_pos = {}
        td["last_ts"] = state.timestamp

        # Update bot positions from this tick's trade tape.
        for sym, trades in (state.market_trades or {}).items():
            for trade in trades:
                buyer  = getattr(trade, "buyer",  "") or ""
                seller = getattr(trade, "seller", "") or ""
                qty    = getattr(trade, "quantity", 0)
                if buyer:
                    bot_pos.setdefault(buyer, {})
                    bot_pos[buyer][sym] = bot_pos[buyer].get(sym, 0) + qty
                if seller:
                    bot_pos.setdefault(seller, {})
                    bot_pos[seller][sym] = bot_pos[seller].get(sym, 0) - qty

        # Mirror bot positions for each followed product.
        for sym, rule in FOLLOW_RULES.items():
            depth = state.order_depths.get(sym)
            if depth is None:
                continue
            bb, ba = _best_bid_ask(depth)
            if bb is None or ba is None:
                continue

            limit = POSITION_LIMITS[sym]
            pos   = state.position.get(sym, 0)

            signal = 0.0
            for bot, weight in rule.items():
                signal += weight * bot_pos.get(bot, {}).get(sym, 0)
            target = int(round(TARGET_SCALE.get(sym, 1.0) * signal))
            target = max(-limit, min(limit, target))

            delta = target - pos
            orders: List[Order] = []
            if delta > 0:
                avail = -depth.sell_orders.get(ba, 0)
                qty = min(delta, MAX_AGGRO_SIZE, avail)
                if qty > 0:
                    orders.append(Order(sym, ba, qty))
            elif delta < 0:
                avail = depth.buy_orders.get(bb, 0)
                qty = min(-delta, MAX_AGGRO_SIZE, avail)
                if qty > 0:
                    orders.append(Order(sym, bb, -qty))

            if orders:
                result[sym] = orders

        td["bot_pos"] = bot_pos
        return result, 0, json.dumps(td)
