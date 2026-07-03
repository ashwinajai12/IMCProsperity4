from datamodel import OrderDepth, TradingState, Order
from typing import List
import math
import json


class Trader:
    def __init__(self):
        self.TARGET_PRODUCTS = ["GALAXY_SOUNDS_BLACK_HOLES"]
        self.MAX_POSITION = 10

        # MM core (v1 baseline)
        self.SPREAD_WIDTH = 10.0
        self.SKEW_FACTOR = 0.5
        self.MIN_DEALER_SPREAD = 5
        self.MAX_DEALER_SPREAD = 17

        # Inventory time-out: pinned at ±MAX_POSITION AND mid drifted this many
        # ticks against us → cross-spread unwind exactly the bag (no flip).
        self.PIN_TIMEOUT_TICKS = 5

        # Per-tick clip on inventory deltas — stop the random-walk pinning machine.
        self.CLIP_SIZE = 2

    def run(self, state: TradingState):
        try:
            prior = json.loads(state.traderData) if state.traderData else {}
        except Exception:
            prior = {}
        pin_state_in = prior.get("pin", {})

        result = {}
        pin_state_out = {}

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

            touch_mid = (best_bid + best_ask) / 2.0
            dealer_spread = best_ask - best_bid

            # === Inventory time-out tracking ===
            timeout_active = False
            if abs(current_position) >= self.MAX_POSITION:
                rec = pin_state_in.get(product)
                if rec is None:
                    rec = {"entry_mid": touch_mid, "long": current_position > 0}
                pin_state_out[product] = rec

                drift = touch_mid - rec["entry_mid"]
                if rec["long"] and drift <= -self.PIN_TIMEOUT_TICKS:
                    timeout_active = True
                elif (not rec["long"]) and drift >= self.PIN_TIMEOUT_TICKS:
                    timeout_active = True

            in_regime = self.MIN_DEALER_SPREAD <= dealer_spread <= self.MAX_DEALER_SPREAD
            if not in_regime and not timeout_active:
                result[product] = orders
                continue

            # === Micro-price FV + linear skew ===
            total_vol = bid_vol + ask_vol
            micro_price = ((best_bid * ask_vol) + (best_ask * bid_vol)) / total_vol
            target_center = micro_price - (self.SKEW_FACTOR * current_position)

            my_bid = math.floor(target_center - self.SPREAD_WIDTH / 2.0)
            my_ask = math.ceil(target_center + self.SPREAD_WIDTH / 2.0)

            # FIX 1 — sit safely behind dealer L1 (no pennying).
            # Only safety: never quote worse than the opposing side.
            if my_bid >= best_ask:
                my_bid = best_ask - 1
            if my_ask <= best_bid:
                my_ask = best_bid + 1

            max_buy_qty = self.MAX_POSITION - current_position
            max_sell_qty = -self.MAX_POSITION - current_position

            # FIX 2 — time-out: dump exactly the bag, no flip.
            if timeout_active:
                if current_position > 0:
                    max_buy_qty = 0
                    max_sell_qty = -current_position    # exactly current long
                    my_ask = best_bid                   # cross to dealer bid
                else:
                    max_sell_qty = 0
                    max_buy_qty = abs(current_position) # exactly current short
                    my_bid = best_ask                   # cross to dealer ask

            # Self-cross safety.
            if my_bid >= my_ask:
                my_ask = my_bid + 1

            # FIX 3 — clip per-tick inventory delta (random-walk dampener).
            max_buy_qty = min(max_buy_qty, self.CLIP_SIZE)
            max_sell_qty = max(max_sell_qty, -self.CLIP_SIZE)

            if max_buy_qty > 0:
                orders.append(Order(product, my_bid, max_buy_qty))
            if max_sell_qty < 0:
                orders.append(Order(product, my_ask, max_sell_qty))

            result[product] = orders

        try:
            traderData = json.dumps({"pin": pin_state_out})
        except Exception:
            traderData = ""
        return result, 0, traderData
