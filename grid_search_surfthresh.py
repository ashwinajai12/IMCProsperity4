"""Sweep the spread-tightness threshold for the surface gate."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_surfgate2.py").read_text()
OUTDIR = ROOT / "grid_tmp_surfthresh"
OUTDIR.mkdir(exist_ok=True)

# Threshold values: 1 (very tight), 2 (current), 3 (loose), 4 (essentially off)
THRESHOLDS = [1, 2, 3, 4, 5]

def patch_threshold(src, t):
    # Replace "<= 2" with "<= t" in the surface_tight checks (in 4 places — both methods × 2 strikes)
    return src.replace("(sp_5200 <= 2) and (sp_5300 <= 2)", f"(sp_5200 <= {t}) and (sp_5300 <= {t})")

def run_one(t):
    src = patch_threshold(SRC, t)
    tag = f"thr{t}"
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run([str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"], capture_output=True, text=True)
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    vev = re.findall(r"VELVETFRUIT_EXTRACT:\s*(-?[\d,]+)", r.stdout)
    vev_total = sum(int(v.replace(",", "")) for v in vev)
    return t, total, per_day, vev_total

def main():
    print(f"Sweeping spread thresholds = {THRESHOLDS}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, t): t for t in THRESHOLDS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    print(f"{'thr':>4}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV_total':>10}")
    for t, total, per_day, vev in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        print(f"{t:>4}  {total:>10,}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}")

    print(f"\nBaseline (no gate): $225,993")
    print(f"Live result with thr=2: $4,766")

if __name__ == "__main__":
    main()
