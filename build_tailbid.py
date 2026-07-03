"""
Build 514793_tailbid.py: bid AT 1 (lift the ask) on V6000/V6500.

Difference vs deep_wing:
  - bid at 1 instead of 0 (so we cross the ask, actually fill)
  - sell only if BS > 1 (don't flip flat against our $1 cost basis)
  - position settles at $1 cost basis × shares; convex upside if S spikes
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC = (ROOT / "eda_round4_hydrogel" / "514793.py").read_text()
OUT_FILE = ROOT / "514793_tailbid.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"

src = SRC

# Expand TRADE_STRIKES
src = re.sub(
    r"^TRADE_STRIKES\s*=\s*\[5200,\s*5300,\s*5400,\s*5500\][^\n]*$",
    "TRADE_STRIKES  = [5200, 5300, 5400, 5500, 6000, 6500]  # +deep wings (lift at 1, hold for tail)",
    src, count=1, flags=re.M)
assert "5200, 5300, 5400, 5500, 6000, 6500" in src

# Insert bypass at top of _trade_option
ANCHOR = "        bb, ba = _best_bid_ask(depth)\n        if bb is None or ba is None:\n            return orders\n"
INSERT = (
    "        bb, ba = _best_bid_ask(depth)\n"
    "        if bb is None or ba is None:\n"
    "            return orders\n"
    "\n"
    "        # Deep-wing tail bid (K >= 6000): pay $1 to lift the offer.\n"
    "        # Cost basis = 1 per share. Position bounded at limit (300).\n"
    "        # Max loss = 300 × 1 = $300 per strike. Asymmetric upside if S spikes.\n"
    "        # Only offer to exit if BS > 1 (above cost), otherwise hold to expiry.\n"
    "        if K >= 6000:\n"
    "            if buy_cap > 0:\n"
    "                orders.append(Order(sym, 1, min(buy_cap, OPTION_PASSIVE_SIZE)))\n"
    "            if sell_cap > 0 and pos > 0:\n"
    "                sigma_k = MARK22_SIGMA_BY_STRIKE.get(K, 0.245)\n"
    "                fair_p_k = bs_call(S, K, T, sigma_k)\n"
    "                if fair_p_k > 1.0:\n"
    "                    sell_px = int(fair_p_k) + 1\n"
    "                    orders.append(Order(sym, sell_px, -min(sell_cap, pos)))\n"
    "            return orders\n"
)
src = src.replace(ANCHOR, INSERT, 1)
assert "Deep-wing tail bid" in src

OUT_FILE.write_text(src)
print(f"Wrote: {OUT_FILE}")

# Backtest
print(f"\nBacktesting on R4 days 1-3...\n")
cmd = [str(BT), str(OUT_FILE), "4-1", "4-2", "4-3", "--data", str(DATA),
       "--no-out", "--no-progress"]
proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
out = proc.stdout

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
if len(days) >= 4: grand = days[-1]; days = days[:-1]
else: grand = sum(days)

products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_4000","VEV_4500",
            "VEV_5000","VEV_5100","VEV_5200","VEV_5300","VEV_5400","VEV_5500",
            "VEV_6000","VEV_6500"]
per = {}
for p in products:
    rgx = re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)
    per[p] = sum(int(x.replace(",", "")) for x in rgx.findall(out))

print(f"=== 514793_tailbid.py ===")
print(f"Per-day: d1=${days[0]:,} d2=${days[1]:,} d3=${days[2]:,}")
print(f"GRAND:   ${grand:,}  (vs 514793 baseline $438,605, Δ={grand-438605:+,})")
print(f"\nPer-product:")
for p in products:
    print(f"  {p:25s}  ${per[p]:>+10,}")
