"""
Test the user's basis strategy with critical bugs fixed:
  - max/min for best bid/ask (was list[0])
  - Otherwise as-is (single-leg, qty 1, no exit)

Compares against:
  - 514793_tailbid_3tier baseline ($437,704 local)
  - User's basis-only standalone (this file)
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
OUT = ROOT / "user_basis_standalone.py"
BT  = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"

CODE = '''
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
'''

OUT.write_text(CODE)
print(f"Wrote: {OUT}")

cmd = [str(BT), str(OUT), "4-1", "4-2", "4-3", "--data", str(DATA), "--no-out", "--no-progress"]
proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
out = proc.stdout

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
if len(days) > 3: days = days[:-1]

products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_4000","VEV_4500",
            "VEV_5000","VEV_5100","VEV_5200","VEV_5300","VEV_5400","VEV_5500",
            "VEV_6000","VEV_6500"]
per = {}
for p in products:
    rgx = re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)
    per[p] = sum(int(x.replace(",", "")) for x in rgx.findall(out))

print(f"\n=== USER BASIS STANDALONE — R4 d1-d3 backtest ===")
print(f"Per-day: d1=${days[0]:,} d2=${days[1]:,} d3=${days[2]:,}")
print(f"GRAND:   ${sum(days):,}")
print(f"\nPer-product:")
for p in products:
    print(f"  {p:25s}  ${per[p]:>+10,}")

print(f"\n--- Reference comparison ---")
print(f"514793_tailbid_3tier baseline: $437,704 grand")
print(f"This standalone (only V4000 traded): expected ~$0-2k from basis trades alone")

if proc.stderr.strip():
    print(f"\n--- stderr ---\n{proc.stderr[:500]}")
