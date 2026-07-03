from datamodel import OrderDepth, TradingState, Order
from typing import List
import math
import json


class Trader:
    def __init__(self):
        self.TARGET_PRODUCTS = ["GALAXY_SOUNDS_BLACK_HOLES"]
        self.MAX_POSITION = 10

        # MM core
        self.SPREAD_WIDTH = 10.0
        self.MIN_DEALER_SPREAD = 5
        self.MAX_DEALER_SPREAD = 17

        # Exponential skew: skew_ticks = SKEW_FACTOR * |pos|^SKEW_EXPONENT
        # pos=2 -> ~3 ticks, pos=5 -> ~11, pos=8 -> ~23 (forces unwind well before pin).
        self.SKEW_FACTOR = 1.0
        self.SKEW_EXPONENT = 1.5

        # Panic killswitch when pinned at the wall.
        self.PIN_THRESHOLD = 10
        self.PANIC_SIZE = 3              # cross-spread dump per tick

        # Trend filter (MA cross). Step aside on big monotone moves.
        self.MA_FAST = 5
        self.MA_SLOW = 20
        self.TREND_THRESHOLD = 20        # ticks of (fast - slow) divergence

    def run(self, state: TradingState):
        # Load prior state (mid history per product). Tiny: just MA_SLOW values per product.
        try:
            prior = json.loads(state.traderData) if state.traderData else {}
        except Exception:
            prior = {}
        mid_history_in = prior.get("mh", {})

        result = {}
        mid_history_out = {}

        for product in state.order_depths:
            if product not in self.TARGET_PRODUCTS:
                continue

            order_depth: OrderDepth = state.order_depths[product]
            orders: List[Order] = []
            current_position = state.position.get(product, 0)

            buy_orders = order_depth.buy_orders
            sell_orders = order_depth.sell_orders

            if not buy_orders or not sell_orders:
                result[product] = orders
                continue

            best_bid = max(buy_orders.keys())
            best_ask = min(sell_orders.keys())
            bid_vol = buy_orders[best_bid]
            ask_vol = abs(sell_orders[best_ask])

            # Update mid history (touch-mid).
            touch_mid = (best_bid + best_ask) / 2.0
            hist = list(mid_history_in.get(product, []))
            hist.append(touch_mid)
            if len(hist) > self.MA_SLOW:
                hist = hist[-self.MA_SLOW:]
            mid_history_out[product] = hist

            # === 1. PIN KILLSWITCH: cross-spread panic-unwind, skip passive quotes. ===
            if current_position >= self.PIN_THRESHOLD:
                # Pinned long: dump into the dealer's bid.
                orders.append(Order(product, best_bid, -self.PANIC_SIZE))
                result[product] = orders
                continue
            if current_position <= -self.PIN_THRESHOLD:
                # Pinned short: lift the dealer's ask.
                orders.append(Order(product, best_ask, self.PANIC_SIZE))
                result[product] = orders
                continue

            # === 2. REGIME GUARD ===
            dealer_spread = best_ask - best_bid
            if not (self.MIN_DEALER_SPREAD <= dealer_spread <= self.MAX_DEALER_SPREAD):
                result[product] = orders
                continue

            # === 3. TREND BLOCK (MA cross): step aside on big trends. ===
            block_buys = block_sells = False
            if len(hist) >= self.MA_SLOW:
                fast_ma = sum(hist[-self.MA_FAST:]) / self.MA_FAST
                slow_ma = sum(hist) / self.MA_SLOW
                trend = fast_ma - slow_ma
                if trend < -self.TREND_THRESHOLD:
                    block_buys = True   # market falling — don't catch the knife
                elif trend > self.TREND_THRESHOLD:
                    block_sells = True  # market rallying — don't short into it

            # === 4. MICRO-PRICE FAIR VALUE ===
            total_vol = bid_vol + ask_vol
            micro_price = ((best_bid * ask_vol) + (best_ask * bid_vol)) / total_vol

            # === 5. EXPONENTIAL SKEW ===
            if current_position > 0:
                skew = self.SKEW_FACTOR * (current_position ** self.SKEW_EXPONENT)
            elif current_position < 0:
                skew = -self.SKEW_FACTOR * (abs(current_position) ** self.SKEW_EXPONENT)
            else:
                skew = 0.0

            target_center = micro_price - skew

            my_bid = math.floor(target_center - self.SPREAD_WIDTH / 2.0)
            my_ask = math.ceil(target_center + self.SPREAD_WIDTH / 2.0)

            # Safety: never cross the market on entry.
            if my_bid >= best_ask:
                my_bid = best_ask - 1
            if my_ask <= best_bid:
                my_ask = best_bid + 1

            # === 6. POST QUOTES ===
            max_buy_qty = self.MAX_POSITION - current_position
            max_sell_qty = -self.MAX_POSITION - current_position

            if block_buys:
                max_buy_qty = 0
            if block_sells:
                max_sell_qty = 0

            if max_buy_qty > 0:
                orders.append(Order(product, my_bid, max_buy_qty))
            if max_sell_qty < 0:
                orders.append(Order(product, my_ask, max_sell_qty))

            result[product] = orders

        try:
            traderData = json.dumps({"mh": mid_history_out})
        except Exception:
            traderData = ""
        return result, 0, traderData
