"""
Build 514793_strip_B.py: variant B = strip V1 (MARK_SIGNAL), V4 (M14_HG
single-tick), V6 (HG EMAs) from 514793.py. Then backtest to verify.
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "eda_round4_hydrogel" / "514793.py"
OUT_FILE = ROOT / "514793_strip_B.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"

src = SRC_FILE.read_text()

# V1: zero MARK_SIGNAL
block = re.search(r"MARK_SIGNAL: Dict\[str, float\] = \{[^}]+\}", src, re.S).group(0)
new_block = ('MARK_SIGNAL: Dict[str, float] = {\n'
             '    # STRIPPED (variant B): all weights set to 0.\n'
             '    # Stage 5 EDA proved HG bot trades have zero predictive content\n'
             '    # beyond mechanical book-bookkeeping drift. Inversion test (sym=0.94)\n'
             '    # confirmed local PnL is fitting sim mechanical drift, not real signal.\n'
             '    "Mark 14":  0.0,\n'
             '    "Mark 01":  0.0,\n'
             '    "Mark 67":  0.0,\n'
             '    "Mark 38":  0.0,\n'
             '    "Mark 55":  0.0,\n'
             '}')
src = src.replace(block, new_block)

# V4: zero M14_HG inline single-tick
src = src.replace(
    "                        m14_hg_signal -= _m14_scale_tod * qty_t / 50.0",
    "                        m14_hg_signal -= 0.0 * qty_t / 50.0  # V4 stripped: noise (sym=0.06)"
)
src = src.replace(
    "                        m14_hg_signal += 2.0 * qty_t / 50.0",
    "                        m14_hg_signal += 0.0 * qty_t / 50.0  # V4 stripped: noise (sym=0.06)"
)

# V6: zero HG EMA biases
src = src.replace(
    "        m14_hg_ema_bias = max(-3.0, min(3.0, 0.05 * m14_hg_ema))",
    "        m14_hg_ema_bias = 0.0  # V6 stripped: sim mechanical fit (sym=1.40)"
)
src = src.replace(
    "        m38_hg_ema_bias = max(-3.0, min(3.0, -0.1 * m38_hg_ema))  # contrarian: dumb taker, opposite signal",
    "        m38_hg_ema_bias = 0.0  # V6 stripped: sim mechanical fit (sym=1.40)"
)

OUT_FILE.write_text(src)
print(f"Wrote: {OUT_FILE}")

# Verify backtest
print("\nVerifying backtest on R4 days 1-3...\n")
cmd = [str(BT), str(OUT_FILE), "4-1", "4-2", "4-3", "--data", str(DATA),
       "--no-out", "--no-progress"]
proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
out = proc.stdout
print(out)
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
if len(days) >= 4:
    grand = days[-1]
    days = days[:-1]
else:
    grand = sum(days)

base_grand = 438605
print(f"\n{'='*60}")
print(f"BASELINE 514793:    ${base_grand:,}")
print(f"514793_strip_B:     ${grand:,}")
print(f"Local Δ:            ${grand - base_grand:+,}")
print(f"Per-day:            d1=${days[0]:,} d2=${days[1]:,} d3=${days[2]:,}")
print(f"\nExpected live Δ (using deflation: HG ~89×, VEF ~12×):")
print(f"  ~${(grand - base_grand) / 60:+,.0f}  (rough — most of the loss is HG-deflated)")
