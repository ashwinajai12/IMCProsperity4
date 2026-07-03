"""Sweep REGIME_DIV_THRESHOLD × skew variant on EMA divergence regime detector."""
import re, subprocess, time, itertools
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_regime2.py").read_text()
OUTDIR = ROOT / "grid_tmp_regime2"
OUTDIR.mkdir(exist_ok=True)

# Threshold values to sweep. 9999 = effectively never fires (must match baseline).
THRESHOLDS = [5, 8, 10, 15, 20, 30, 50, 9999]
# Skew variants: "keep" = 5/5 (current default), "swap" = user spec (1 normal, 5 drift)
SKEW_VARIANTS = [
    ("keep", 5.0, 5.0),
    ("swap", 1.0, 5.0),
]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    thr, variant, sn, sd = combo
    src = patch_value(SRC, "REGIME_DIV_THRESHOLD", f"{thr:.1f}")
    src = patch_value(src, "REGIME_SKEW_NORMAL",  f"{sn:.1f}")
    src = patch_value(src, "REGIME_SKEW_DRIFT",   f"{sd:.1f}")
    tag = f"thr{thr}_{variant}"
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run(
        [str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"],
        capture_output=True, text=True,
    )
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    hyd = sum(int(m.replace(",", "")) for m in re.findall(r"HYDROGEL_PACK:\s*(-?[\d,]+)", r.stdout))
    return combo, total, per_day, hyd


def main():
    combos = []
    for thr in THRESHOLDS:
        for variant, sn, sd in SKEW_VARIANTS:
            combos.append((thr, variant, sn, sd))
    print(f"Sweeping {len(combos)} (threshold × skew_variant) combos...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in combos}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    # Sort by threshold then variant
    results.sort(key=lambda r: (r[0][0], r[0][1]))

    print(f"{'thr':>5} {'variant':>7}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYD':>10}  {'vs_base':>9}")
    base = 223227
    for combo, total, per_day, hyd in results:
        thr, variant, sn, sd = combo
        d = (per_day + [None] * 3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta = total - base if total is not None else None
        delta_s = f"{delta:>+9,}" if delta is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        print(f"{thr:>5} {variant:>7}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {hyd:>+10,}  {delta_s}")

    print(f"\nBaseline (surfgate.py): $223,227")
    # Per-day domination check on best total
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best total: thr={best[0][0]} variant={best[0][1]} → {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        baseline_per_day = [73390, 76296, 73542]
        dominates = all(best[2][i] > baseline_per_day[i] for i in range(3))
        print(f"Dominates baseline on all 3 days? {'YES' if dominates else 'NO'}")


if __name__ == "__main__":
    main()
