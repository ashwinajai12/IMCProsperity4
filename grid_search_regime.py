"""Sweep HYDR_REGIME_DIV_LOW × HYDR_REGIME_DIV_HIGH on the regime detector."""
import re, subprocess, time, itertools
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_regime.py").read_text()
OUTDIR = ROOT / "grid_tmp_regime"
OUTDIR.mkdir(exist_ok=True)

# LOW, HIGH pairs where HIGH > LOW
LOWS  = [5, 10, 15, 20, 30, 50]
HIGHS = [15, 20, 30, 50, 80, 120, 200]

def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new

def run_one(combo):
    low, high = combo
    src = patch(SRC, "HYDR_REGIME_DIV_LOW",  f"{low:.1f}")
    src = patch(src, "HYDR_REGIME_DIV_HIGH", f"{high:.1f}")
    tag = f"lo{low}_hi{high}"
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run([str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"], capture_output=True, text=True)
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    hyd = re.findall(r"HYDROGEL_PACK:\s*(-?[\d,]+)", r.stdout)
    hyd_total = sum(int(h.replace(",", "")) for h in hyd)
    return combo, total, per_day, hyd_total

def main():
    combos = [(l, h) for l, h in itertools.product(LOWS, HIGHS) if h > l]
    print(f"Sweeping {len(combos)} LOW×HIGH combos on regime detector...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=10) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in combos}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: (r[1] is None, -(r[1] or 0)))
    print(f"{'LOW':>4} {'HIGH':>4}  {'Total':>10}  {'HYD':>9}  {'D0':>9} {'D1':>9} {'D2':>9}")
    for combo, total, per_day, hyd in results:
        l, h = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        print(f"{l:>4} {h:>4}  {total:>10,}  {hyd:>+9,}  {d_s[0]} {d_s[1]} {d_s[2]}")

    print(f"\nStatic baseline (no detector): $225,993")
    best = max(results, key=lambda r: r[1] or -1)
    print(f"Best combo found: LOW={best[0][0]} HIGH={best[0][1]} → {best[1]:,} (delta {best[1]-225993:+,})")

if __name__ == "__main__":
    main()
