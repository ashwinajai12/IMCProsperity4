"""
Test loosening the VEF take threshold from 1 to lower values.

Mechanism: combo's _market_make has hardcoded `if ask_p < fair - 1` for take.
With VEF anchor pulling fair toward 5250 (often 1-3 ticks above current mid),
this threshold of 1 means we miss takes where fair is slightly above the inside
ask. Lowering to 0.5 or 0 would catch Mark 22's offers when our fair model
predicts the trade is +EV.

This is the take version of the change we tried as undercut (which failed because
it gave zero edge). Take with positive (fair - ask) gives positive expected edge
by construction.
"""
import re, subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
OUTDIR = ROOT / "grid_tmp_vef_take"
OUTDIR.mkdir(exist_ok=True)
SRC0 = (ROOT / "493709_combo.py").read_text()

DAYS = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
def PROD(p): return re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)

ORIGINAL_TAKE_BLOCK = '''        # Aggressive takes
        for ask_p in sorted(depth.sell_orders.keys()):
            room = limit - pos_start - buy_used
            if room <= 0:
                break
            if ask_p < fair - 1:
                qty = min(-depth.sell_orders[ask_p], room)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_used += qty

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            room = limit + pos_start - sell_used
            if room <= 0:
                break
            if bid_p > fair + 1:
                qty = min(depth.buy_orders[bid_p], room)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_used += qty'''


def make_block(thr_vef):
    return f'''        # Aggressive takes (VEF take threshold = {thr_vef})
        _take_thr = {thr_vef} if sym == "VELVETFRUIT_EXTRACT" else 1
        for ask_p in sorted(depth.sell_orders.keys()):
            room = limit - pos_start - buy_used
            if room <= 0:
                break
            if ask_p < fair - _take_thr:
                qty = min(-depth.sell_orders[ask_p], room)
                if qty > 0:
                    orders.append(Order(sym, ask_p, qty)); buy_used += qty

        for bid_p in sorted(depth.buy_orders.keys(), reverse=True):
            room = limit + pos_start - sell_used
            if room <= 0:
                break
            if bid_p > fair + _take_thr:
                qty = min(depth.buy_orders[bid_p], room)
                if qty > 0:
                    orders.append(Order(sym, bid_p, -qty)); sell_used += qty'''


def make_variant(tag, thr_vef):
    block = make_block(thr_vef)
    src = SRC0.replace(ORIGINAL_TAKE_BLOCK, block)
    if src == SRC0:
        raise RuntimeError(f"patch failed for {tag}")
    fpath = OUTDIR / f"{tag}.py"
    fpath.write_text(src)
    return fpath


def run_one(tag, fpath):
    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = proc.stdout
    days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days) > len(DAYS):
        days = days[:-1]
    vef = [int(x.replace(",", "")) for x in PROD("VELVETFRUIT_EXTRACT").findall(out)]
    hg  = [int(x.replace(",", "")) for x in PROD("HYDROGEL_PACK").findall(out)]
    return tag, days, vef, hg


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    THRESHOLDS = [-0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0, 1.5]
    paths = []
    for thr in THRESHOLDS:
        tag = f"vthr_{int(thr*100)}"
        paths.append((tag, thr, make_variant(tag, thr)))
    results = [(thr, *run_one(tag, fp)) for tag, thr, fp in paths]
    print(f"{'thr':>5} | {'d1':>9} {'d2':>9} {'d3':>9} | {'GRAND':>9} | {'VEF':>9} | {'HG':>9}")
    print("-" * 95)
    base_idx = next(i for i, r in enumerate(results) if r[0] == 1.0)
    base_grand = sum(results[base_idx][2])
    for thr, _, days, vef, hg in results:
        grand = sum(days)
        delta = grand - base_grand
        print(f"{thr:>5.2f} | " + " ".join(f"{x:>9,}" for x in days)
              + f" | {grand:>9,} | {sum(vef):>9,} | {sum(hg):>9,}  ({delta:+,})")


if __name__ == "__main__":
    main()
