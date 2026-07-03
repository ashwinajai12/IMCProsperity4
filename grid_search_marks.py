"""
Sweep the 3 Mark-tag flags (USE_MARK_HG, USE_MARK_VEV4K, USE_MARK_VEV) on R4
days 4-1, 4-2, 4-3. 8 combos, run in parallel, prints per-day + per-product table.

Decision criteria: a config is "interesting" only if it dominates baseline
on ALL 3 days, and the lift shows up on the right product (HG nudge → HG PnL up).
"""

import itertools
import re
import subprocess
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "467230_marks.py").read_text()
OUTDIR = ROOT / "grid_tmp_marks"
OUTDIR.mkdir(exist_ok=True)

FLAGS = ["USE_MARK_HG", "USE_MARK_VEV4K", "USE_MARK_VEV"]

def patch(src: str, name: str, value: bool) -> str:
    pat = rf"^({re.escape(name)}\s*=\s*)(?:True|False)"
    rep = rf"\g<1>{value}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

PRODUCT_LINE = re.compile(r"^([A-Z][A-Z_0-9]*?):\s*(-?[\d,]+)\s*$", re.M)
DAY_TOTAL    = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)

def parse_output(stdout: str):
    # Per-product totals (sum across days). Skip the "Round 4 day N: ..." lines.
    products = defaultdict(int)
    for prod, val in PRODUCT_LINE.findall(stdout):
        if prod.startswith("Round"):
            continue
        products[prod] += int(val.replace(",", ""))

    totals = [int(m.replace(",", "")) for m in DAY_TOTAL.findall(stdout)]
    # Output has N "Total profit" lines per day + 1 final summary line.
    if len(totals) >= 4:
        per_day = totals[:-1]
        grand = totals[-1]
    else:
        per_day = totals
        grand = sum(per_day) if per_day else None
    return grand, per_day, dict(products)

def run_combo(combo):
    src = SRC
    for flag, val in zip(FLAGS, combo):
        src = patch(src, flag, val)
    tag = "_".join("1" if v else "0" for v in combo)
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run(
        [str(BT), str(fpath), "4", "--data", str(DATA), "--no-out", "--no-progress"],
        capture_output=True, text=True,
    )
    grand, per_day, products = parse_output(r.stdout)
    return combo, grand, per_day, products, r.returncode, r.stderr[-300:] if r.returncode else ""

def fmt(n):
    return f"{n:>8,}" if n is not None else f"{'--':>8}"

def main():
    combos = list(itertools.product([False, True], repeat=3))
    print(f"Running {len(combos)} combos × 3 days...", flush=True)
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(run_combo, c): c for c in combos}
        done = 0
        for fut in as_completed(futures):
            combo, grand, per_day, products, rc, err = fut.result()
            results.append((combo, grand, per_day, products, rc, err))
            done += 1
            elapsed = time.time() - t0
            print(f"  {done}/{len(combos)} done  elapsed={elapsed:.0f}s  combo={combo} total={grand}", flush=True)

    # Find baseline (all flags off)
    baseline = next((r for r in results if r[0] == (False, False, False)), None)
    base_total = baseline[1] if baseline else None
    base_products = baseline[3] if baseline else {}

    # Sort by total desc
    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))

    print()
    print(f"=== Results (baseline = all-off = {base_total:,}) ===")
    print(f"{'HG':>3} {'V4K':>3} {'VEV':>3}  {'Total':>9}  {'Delta':>9}  {'D1':>8} {'D2':>8} {'D3':>8}  {'minDay':>8}  {'allUp?':>6}")
    for combo, grand, per_day, products, rc, err in results:
        flags = " ".join("Y" if v else "." for v in combo)
        delta = (grand - base_total) if (grand is not None and base_total is not None) else None
        per_day_padded = per_day + [None] * (3 - len(per_day))
        baseline_per_day = baseline[2] + [None] * (3 - len(baseline[2])) if baseline else [None]*3
        all_up = (
            grand is not None and baseline and
            all(p is not None and b is not None and p > b for p, b in zip(per_day, baseline[2]))
            and combo != (False, False, False)
        )
        min_day = min((d for d in per_day if d is not None), default=None)
        delta_str = f"{delta:+,}" if delta is not None else "--"
        print(
            f"  {('Y' if combo[0] else '.'):>1}   {('Y' if combo[1] else '.'):>1}   {('Y' if combo[2] else '.'):>1}  "
            f"{grand:>9,}  {delta_str:>9}  {fmt(per_day_padded[0])} {fmt(per_day_padded[1])} {fmt(per_day_padded[2])}  "
            f"{fmt(min_day)}  {'YES' if all_up else '':>6}"
        )

    # Per-product attribution: which products move under each flag
    print()
    print("=== Per-product PnL deltas vs baseline ===")
    interesting_products = ["HYDROGEL_PACK", "VELVETFRUIT_EXTRACT", "VEV_4000",
                            "VEV_5100", "VEV_5200", "VEV_5300"]
    print(f"{'HG':>3} {'V4K':>3} {'VEV':>3}  " + " ".join(f"{p[:10]:>11}" for p in interesting_products))
    for combo, grand, per_day, products, rc, err in results:
        deltas = []
        for p in interesting_products:
            d = products.get(p, 0) - base_products.get(p, 0)
            deltas.append(d)
        flag_chars = "  ".join(("Y" if v else ".") for v in combo)
        delta_str = " ".join(f"{d:>+11,}" for d in deltas)
        print(f"  {('Y' if combo[0] else '.'):>1}   {('Y' if combo[1] else '.'):>1}   {('Y' if combo[2] else '.'):>1}  {delta_str}")

    # Find configs that dominate per-day
    print()
    print("=== Configs dominating baseline on all 3 days ===")
    if baseline:
        bd = baseline[2]
        winners = []
        for combo, grand, per_day, products, rc, err in results:
            if combo == (False, False, False):
                continue
            if len(per_day) == 3 and all(p > b for p, b in zip(per_day, bd)):
                winners.append((combo, grand, per_day))
        if winners:
            for combo, grand, per_day in winners:
                print(f"  {combo}  total={grand:,}  days={[f'{d:,}' for d in per_day]}")
        else:
            print("  (none — no config dominates on every day)")

if __name__ == "__main__":
    main()
