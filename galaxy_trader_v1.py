from datamodel import OrderDepth, TradingState, Order
from typing import List
import math


class Trader:
    def __init__(self):
        # Trading BLACK_HOLES only for v1 — params tuned to its microstructure.
        self.TARGET_PRODUCTS = [
            "GALAXY_SOUNDS_BLACK_HOLES",
        ]
        self.MAX_POSITION = 10          # R5 per-product limit
        self.SPREAD_WIDTH = 10.0        # dealer is ~14 ticks; we quote 10 (improve 2 each side)
        self.SKEW_FACTOR = 0.5          # at +10 inventory, 5-tick lean (= half spread) toward unwind
        self.MIN_DEALER_SPREAD = 5      # don't quote when book is already tight (no edge)
        self.MAX_DEALER_SPREAD = 17     # don't quote when dealer is spooked (Day-4 regime)

    def run(self, state: TradingState):
        result = {}

        for product in state.order_depths:
            if product not in self.TARGET_PRODUCTS:
                continue

            order_depth: OrderDepth = state.order_depths[product]
            orders: List[Order] = []

            current_position = state.position.get(product, 0)

            buy_orders = order_depth.buy_orders
            sell_orders = order_depth.sell_orders

            if buy_orders and sell_orders:
                best_bid = max(buy_orders.keys())
                best_ask = min(sell_orders.keys())
                bid_vol = buy_orders[best_bid]
                ask_vol = abs(sell_orders[best_ask])

                dealer_spread = best_ask - best_bid

                # Regime guard: skip when too tight (no edge) or too wide (danger).
                if self.MIN_DEALER_SPREAD <= dealer_spread <= self.MAX_DEALER_SPREAD:

                    # Fair value: micro-price (cross-weighted by opposing volume).
                    total_vol = bid_vol + ask_vol
                    micro_price = ((best_bid * ask_vol) + (best_ask * bid_vol)) / total_vol

                    # Inventory skew: long → shift both quotes down to attract sells & deter buys.
                    target_center = micro_price - (self.SKEW_FACTOR * current_position)

                    my_bid_raw = target_center - (self.SPREAD_WIDTH / 2.0)
                    my_ask_raw = target_center + (self.SPREAD_WIDTH / 2.0)

                    my_bid = math.floor(my_bid_raw)
                    my_ask = math.ceil(my_ask_raw)

                    # Don't post worse than the dealer's L1 — improve, never match-and-queue.
                    if my_bid <= best_bid:
                        my_bid = best_bid + 1
                    if my_ask >= best_ask:
                        my_ask = best_ask - 1

                    # Safety: never cross your own quotes.
                    if my_bid < my_ask:
                        max_buy_qty = self.MAX_POSITION - current_position
                        max_sell_qty = -self.MAX_POSITION - current_position

                        if max_buy_qty > 0:
                            orders.append(Order(product, my_bid, max_buy_qty))
                        if max_sell_qty < 0:
                            orders.append(Order(product, my_ask, max_sell_qty))

            result[product] = orders

        traderData = "MM_BLACKHOLES_V1"
        return result, 0, traderData
