"""
Test undercutting Mark 22/49 on VEF — three variants vs baseline.

Variants tested by patching the passive-quote block of _market_make()
in 493709_combo.py.

  V0 baseline:    passive_a = max(ba - 1, fair_int + 1)
                  passive_b = min(bb + 1, fair_int - 1)
  V1 safe:        passive_a = max(ba - 1, fair_int)        # floor relaxed by 1
                  passive_b = min(bb + 1, fair_int)
  V2 aggressive:  passive_a = ba - 1 if ba > bb + 1 else max(ba - 1, fair_int + 1)
                  (only on VEF; HG keeps original)
  V3 aggressive bid-side too: same as V2 but symmetric on bid.
"""
import re, subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
OUTDIR = ROOT / "grid_tmp_vef_undercut"
OUTDIR.mkdir(exist_ok=True)
SRC0 = (ROOT / "493709_combo.py").read_text()

DAYS = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
def PROD(p): return re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)

# The block we replace (the VEF/HG passive-quote section near line 667-675)
ORIGINAL_BLOCK = '''        if buy_cap > 0:
            passive_b = min(bb + 1, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))

        if sell_cap > 0:
            passive_a = max(ba - 1, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))'''

V1_BLOCK = '''        if buy_cap > 0:
            if sym == "VELVETFRUIT_EXTRACT":
                passive_b = min(bb + 1, fair_int)
            else:
                passive_b = min(bb + 1, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))

        if sell_cap > 0:
            if sym == "VELVETFRUIT_EXTRACT":
                passive_a = max(ba - 1, fair_int)
            else:
                passive_a = max(ba - 1, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))'''

V2_BLOCK = '''        if buy_cap > 0:
            passive_b = min(bb + 1, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))

        if sell_cap > 0:
            if sym == "VELVETFRUIT_EXTRACT" and ba > bb + 1:
                passive_a = ba - 1
            else:
                passive_a = max(ba - 1, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))'''

V3_BLOCK = '''        if buy_cap > 0:
            if sym == "VELVETFRUIT_EXTRACT" and ba > bb + 1:
                passive_b = bb + 1
            else:
                passive_b = min(bb + 1, fair_int - 1)
            if passive_b >= 1 and passive_b < ba:
                orders.append(Order(sym, passive_b, min(buy_cap, MM_PASSIVE_SIZE)))

        if sell_cap > 0:
            if sym == "VELVETFRUIT_EXTRACT" and ba > bb + 1:
                passive_a = ba - 1
            else:
                passive_a = max(ba - 1, fair_int + 1)
            if passive_a > bb:
                orders.append(Order(sym, passive_a, -min(sell_cap, MM_PASSIVE_SIZE)))'''


def make_variant(tag, block):
    src = SRC0.replace(ORIGINAL_BLOCK, block)
    if src == SRC0 and not tag.startswith("v0"):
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


VARIANTS = [
    ("v0_baseline",   ORIGINAL_BLOCK),
    ("v1_safe",       V1_BLOCK),
    ("v2_aggressive", V2_BLOCK),
    ("v3_aggressive_bid_too", V3_BLOCK),
]


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    paths = [(tag, make_variant(tag, blk)) for tag, blk in VARIANTS]
    results = [run_one(tag, fp) for tag, fp in paths]
    print(f"{'tag':>26} | {'d1':>9} {'d2':>9} {'d3':>9} | {'GRAND':>9} | {'VEF':>9} | {'HG':>9}")
    print("-" * 102)
    base_grand = None
    for tag, days, vef, hg in results:
        grand = sum(days)
        vef_t = sum(vef)
        hg_t  = sum(hg)
        if tag == "v0_baseline": base_grand = grand
        delta = "" if base_grand is None or tag == "v0_baseline" else f"  ({grand - base_grand:+,})"
        print(f"{tag:>26s} | " + " ".join(f"{x:>9,}" for x in days)
              + f" | {grand:>9,}{delta}")
        print(f"  {'VEF per day:':>24s} " + " ".join(f"{x:>9,}" for x in vef)
              + f" | sum {vef_t:>7,}")
        print(f"  {'HG per day:':>24s} " + " ".join(f"{x:>9,}" for x in hg)
              + f" | sum {hg_t:>7,}")


if __name__ == "__main__":
    main()
