"""
Test: add 6000/6500 to TRADE_STRIKES with bid-at-0 bypass on top of 514793.

Per the suggestion, expand TRADE_STRIKES and bypass BSM for K >= 6000.
We bid at price 0 to intercept Mark 22's sell flow (price-0 trades).
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "eda_round4_hydrogel" / "514793.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
OUTDIR = ROOT / "grid_tmp_deep_wing"
OUTDIR.mkdir(exist_ok=True)

src = SRC_FILE.read_text()

# 1) Expand TRADE_STRIKES
src1 = re.sub(
    r"^TRADE_STRIKES\s*=\s*\[5200,\s*5300,\s*5400,\s*5500\][^\n]*$",
    "TRADE_STRIKES  = [5200, 5300, 5400, 5500, 6000, 6500]  # +deep wings (Mark 22 sells at 0)",
    src, count=1, flags=re.M)
assert "5200, 5300, 5400, 5500, 6000, 6500" in src1, "TRADE_STRIKES patch failed"

# 2) Insert bypass at top of _trade_option, right after the early bb/ba return.
# Anchor: the line returning early on missing book.
ANCHOR = "        bb, ba = _best_bid_ask(depth)\n        if bb is None or ba is None:\n            return orders\n"
INSERT = (
    "        bb, ba = _best_bid_ask(depth)\n"
    "        if bb is None or ba is None:\n"
    "            return orders\n"
    "\n"
    "        # Deep-wing bypass (K >= 6000): Mark 22 sells at price 0 to Mark 01.\n"
    "        # Bid 0 to intercept that flow. Position settles at 0 cash cost,\n"
    "        # MTM credit at mid (~0.5) until expiry.\n"
    "        if K >= 6000:\n"
    "            if buy_cap > 0:\n"
    "                orders.append(Order(sym, 0, min(buy_cap, OPTION_PASSIVE_SIZE)))\n"
    "            return orders\n"
)
src2 = src1.replace(ANCHOR, INSERT, 1)
assert "Deep-wing bypass" in src2, "bypass insert failed"

(OUTDIR / "v_deep_wing.py").write_text(src2)
(OUTDIR / "v0_baseline.py").write_text(src)

# Run both
def run(tag):
    fpath = OUTDIR / f"{tag}.py"
    cmd = [str(BT), str(fpath), "4-1", "4-2", "4-3", "--data", str(DATA), "--no-out", "--no-progress"]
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
    return tag, days, per

for tag in ["v0_baseline", "v_deep_wing"]:
    name, days, per = run(tag)
    grand = sum(days)
    print(f"\n=== {name} ===")
    print(f"  per-day:   d1={days[0]:,} d2={days[1]:,} d3={days[2]:,}")
    print(f"  GRAND:     ${grand:,}")
    print(f"  V6000:     ${per['VEV_6000']:,}")
    print(f"  V6500:     ${per['VEV_6500']:,}")
    print(f"  V5200-5500: ${per['VEV_5200'] + per['VEV_5300'] + per['VEV_5400'] + per['VEV_5500']:,}")
    print(f"  HG:        ${per['HYDROGEL_PACK']:,}")
    print(f"  VEF:       ${per['VELVETFRUIT_EXTRACT']:,}")
