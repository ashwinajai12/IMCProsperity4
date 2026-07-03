"""Walk-forward: for each parameter variant, show per-day ASH PnL breakdown."""
import re, subprocess, tempfile, os
from pathlib import Path

BASE = Path("ashwin_trader1.py")
DATA = "bt_data"
SRC = BASE.read_text()

def run_day(src, day):
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, dir="/tmp") as f:
        f.write(src); path = f.name
    out = subprocess.run(["prosperity4btest", path, f"1-{day}", "--data", DATA, "--no-out"],
                         capture_output=True, text=True, timeout=60).stdout
    os.unlink(path)
    m = re.search(r"ASH_COATED_OSMIUM:\s*([-\d,]+)", out)
    return int(m.group(1).replace(",","")) if m else 0

variants = [
    ("BASELINE skew=0.012",    lambda s: s),
    ("skew=0.008",             lambda s: s.replace("pos * 0.012", "pos * 0.008")),
    ("skew=0.016",             lambda s: s.replace("pos * 0.012", "pos * 0.016")),
    ("skew=0.020",             lambda s: s.replace("pos * 0.012", "pos * 0.020")),
    ("BASELINE depth=4",       lambda s: s),
    ("depth=2",                lambda s: s.replace("[top_bid, top_bid-1, top_bid-2, top_bid-3]","[top_bid, top_bid-1]").replace("[bot_ask, bot_ask+1, bot_ask+2, bot_ask+3]","[bot_ask, bot_ask+1]")),
    ("depth=3",                lambda s: s.replace("[top_bid, top_bid-1, top_bid-2, top_bid-3]","[top_bid, top_bid-1, top_bid-2]").replace("[bot_ask, bot_ask+1, bot_ask+2, bot_ask+3]","[bot_ask, bot_ask+1, bot_ask+2]")),
    ("depth=5",                lambda s: s.replace("[top_bid, top_bid-1, top_bid-2, top_bid-3]","[top_bid, top_bid-1, top_bid-2, top_bid-3, top_bid-4]").replace("[bot_ask, bot_ask+1, bot_ask+2, bot_ask+3]","[bot_ask, bot_ask+1, bot_ask+2, bot_ask+3, bot_ask+4]")),
    ("BASELINE conc=60%",      lambda s: s),
    ("conc=40%",               lambda s: s.replace("(cap * 6) // 10","(cap * 4) // 10")),
    ("conc=50%",               lambda s: s.replace("(cap * 6) // 10","(cap * 5) // 10")),
    ("conc=70%",               lambda s: s.replace("(cap * 6) // 10","(cap * 7) // 10")),
]

print(f"{'Variant':<30s}  {'Day-2':>8s}  {'Day-1':>8s}  {'Day 0':>8s}  {'Total':>8s}  {'Rank stab.':>10s}")
print("="*82)
for label, tfm in variants:
    if label.startswith("BASELINE"):
        print()
    src = tfm(SRC)
    d = {day: run_day(src, day) for day in (-2, -1, 0)}
    ranks_ok = "consistent" if d[-2] > 0 and d[-1] > 0 and d[0] > 0 else "NEGATIVE DAY"
    print(f"{label:<30s}  {d[-2]:>8,d}  {d[-1]:>8,d}  {d[0]:>8,d}  {sum(d.values()):>8,d}  {ranks_ok}")
