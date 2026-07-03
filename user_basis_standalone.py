
import numpy as np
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

class Trader:
    def __init__(self):
        self.basis_history = []
        self.window_size = 100
        self.hg_nudge_ttl = 0
        self.hg_nudge_val = 0
        self.velvet_nudge_ttl = 0
        self.velvet_nudge_val = 0

    def run(self, state: TradingState):
        result = {}
        self.update_forensic_signals(state)
        velvet_price = self.get_mid_price(state, "VELVETFRUIT_EXTRACT")
        vev_4000_price = self.get_mid_price(state, "VEV_4000")
        if velvet_price and vev_4000_price:
            current_basis = vev_4000_price - (velvet_price - 4000)
            self.basis_history.append(current_basis)
            if len(self.basis_history) > self.window_size:
                self.basis_history.pop(0)
            if len(self.basis_history) >= 20:
                mean_basis = np.mean(self.basis_history)
                std_basis = np.std(self.basis_history)
                z_score = (current_basis - mean_basis) / (std_basis if std_basis > 0 else 1)
                result["VEV_4000"] = self.compute_basis_orders(
                    state, "VEV_4000", z_score, self.hg_nudge_val
                )
        return result, 0, ""

    def update_forensic_signals(self, state):
        self.hg_nudge_ttl = max(0, self.hg_nudge_ttl - 1)
        self.velvet_nudge_ttl = max(0, self.velvet_nudge_ttl - 1)
        if self.hg_nudge_ttl == 0: self.hg_nudge_val = 0
        if self.velvet_nudge_ttl == 0: self.velvet_nudge_val = 0
        for symbol, trades in (state.market_trades or {}).items():
            for t in trades:
                buyer = getattr(t, "buyer", "") or ""
                seller = getattr(t, "seller", "") or ""
                if "HYDROGEL" in symbol or "VEV" in symbol:
                    if buyer == "Mark 14" or seller == "Mark 38":
                        self.hg_nudge_val = 1.0; self.hg_nudge_ttl = 50
                    elif seller == "Mark 14" or buyer == "Mark 38":
                        self.hg_nudge_val = -1.0; self.hg_nudge_ttl = 50
                if symbol == "VELVETFRUIT_EXTRACT" and buyer == "Mark 67":
                    self.velvet_nudge_val = 2.0; self.velvet_nudge_ttl = 50

    def compute_basis_orders(self, state, symbol, z_score, nudge):
        orders = []
        depth = state.order_depths[symbol]
        pos = state.position.get(symbol, 0)
        upper = 2.0 - (nudge * 0.5)
        lower = -2.0 - (nudge * 0.5)
        # FIXED: use max/min for best bid/ask
        if z_score > upper and pos > -20:
            if depth.buy_orders:
                best_bid = max(depth.buy_orders)
                orders.append(Order(symbol, best_bid, -1))
        elif z_score < lower and pos < 20:
            if depth.sell_orders:
                best_ask = min(depth.sell_orders)
                orders.append(Order(symbol, best_ask, 1))
        return orders

    def get_mid_price(self, state, symbol):
        if symbol not in state.order_depths: return None
        depth = state.order_depths[symbol]
        if not depth.buy_orders or not depth.sell_orders: return None
        return (max(depth.buy_orders) + min(depth.sell_orders)) / 2
