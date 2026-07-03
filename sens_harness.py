"""Sensitivity sweep harness: make variants of ashwin_trader1.py, backtest, report."""
import re, subprocess, sys, tempfile, os
from pathlib import Path

BASE = Path("/Users/ashwinajai/Documents/IMC Prosperity 4/ashwin_trader1.py")
DATA = "/Users/ashwinajai/Documents/IMC Prosperity 4/bt_data"
SRC = BASE.read_text()

def run(src: str, day: int) -> tuple[int, int, int]:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, dir="/tmp") as f:
        f.write(src); path = f.name
    try:
        out = subprocess.run(
            ["prosperity4btest", path, f"1-{day}", "--data", DATA, "--no-out"],
            capture_output=True, text=True, timeout=120,
        ).stdout
    finally:
        os.unlink(path)
    ash = re.search(r"ASH_COATED_OSMIUM:\s*([-\d,]+)", out)
    inta = re.search(r"INTARIAN_PEPPER_ROOT:\s*([-\d,]+)", out)
    tot = re.search(r"Total profit:\s*([-\d,]+)", out)
    f = lambda m: int(m.group(1).replace(",", "")) if m else 0
    return f(ash), f(inta), f(tot)

def test(label: str, transform, days=(-2, -1, 0)):
    src = transform(SRC)
    rows = [run(src, d) for d in days]
    ash_tot = sum(r[0] for r in rows)
    inta_tot = sum(r[1] for r in rows)
    tot = sum(r[2] for r in rows)
    print(f"{label:40s}  ASH={ash_tot:>7d}  INTA={inta_tot:>7d}  TOT={tot:>7d}")
    return ash_tot, inta_tot, tot

# Baseline
print("=" * 78)
base = test("BASELINE (current code)", lambda s: s)
print("=" * 78)

# 1. Skew multiplier sensitivity
for mult in [0.008, 0.010, 0.014, 0.016, 0.020]:
    test(f"skew={mult}", lambda s, m=mult: s.replace("pos * 0.012", f"pos * {m}"))

print("-" * 78)

# 2. Ladder top concentration (60% -> 40%, 50%, 70%, 80%)
for num in [4, 5, 7, 8]:
    test(f"top_concentration={num*10}%",
         lambda s, n=num: s.replace("(cap * 6) // 10", f"(cap * {n}) // 10"))

print("-" * 78)

# 3. Ladder depth (4 -> 2, 3, 5, 6)
def depth_transform(s, depth):
    new_bid = "[" + ", ".join([f"top_bid-{i}" if i else "top_bid" for i in range(depth)]) + "]"
    new_ask = "[" + ", ".join([f"bot_ask+{i}" if i else "bot_ask" for i in range(depth)]) + "]"
    s = s.replace("[top_bid, top_bid-1, top_bid-2, top_bid-3]", new_bid)
    s = s.replace("[bot_ask, bot_ask+1, bot_ask+2, bot_ask+3]", new_ask)
    return s

for d in [2, 3, 5, 6]:
    test(f"ladder_depth={d}", lambda s, dd=d: depth_transform(s, dd))

print("-" * 78)

# 4. Ladder inside offset (+1/-1 -> +2/-2, +0/-0 i.e. join)
test("offset=+2/-2",
     lambda s: s.replace("best_mkt_bid + 1", "best_mkt_bid + 2").replace("best_mkt_ask - 1", "best_mkt_ask - 2"))
test("offset=+0/-0 (join)",
     lambda s: s.replace("min(best_mkt_bid + 1,", "min(best_mkt_bid,").replace("max(best_mkt_ask - 1,", "max(best_mkt_ask,"))

print("-" * 78)

# 5. Aggressive take threshold (ask < fair_int -> ask <= fair_int - k)
for k in [1, 2]:
    test(f"agg_edge={k}",
         lambda s, kk=k: s.replace("if ask_price < fair_int:", f"if ask_price <= fair_int - {kk}:")
                          .replace("if bid_price > fair_int:", f"if bid_price >= fair_int + {kk}:"))
