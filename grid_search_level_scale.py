"""Sweep LEVEL_SCALE for the aggregate smile-level overlay."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_tuned.py").read_text()
OUTDIR = ROOT / "grid_tmp_level"
OUTDIR.mkdir(exist_ok=True)

VALUES = [0.0, 0.025, 0.05, 0.075, 0.1, 0.15, 0.2, 0.3, 0.5]

def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new

def run_one(scale):
    src = patch(SRC, "LEVEL_SCALE", scale)
    tag = f"ls{scale}".replace(".", "p")
    subdir = OUTDIR / tag
    subdir.mkdir(exist_ok=True)
    fpath = subdir / "trader_grid.py"
    fpath.write_text(src)
    r = subprocess.run([str(BT), str(fpath), "3", "--data", str(DATA), "--no-out", "--no-progress"], capture_output=True, text=True)
    matches = re.findall(r"Total profit:\s*(-?[\d,]+)", r.stdout)
    total = int(matches[-1].replace(",", "")) if matches else None
    per_day = [int(m.replace(",", "")) for m in matches[:-1]] if len(matches) >= 4 else []
    # Options total (VEV_5000..5500)
    opt_pnl = 0
    for K in [5000,5100,5200,5300,5400,5500]:
        m = re.findall(rf"VEV_{K}:\s*(-?[\d,]+)", r.stdout)
        opt_pnl += sum(int(x.replace(",", "")) for x in m)
    return scale, total, per_day, opt_pnl

def main():
    print(f"Sweeping LEVEL_SCALE = {VALUES}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, s): s for s in VALUES}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    print(f"{'SCALE':>6}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'Opt_total':>10}")
    for scale, total, per_day, opt in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        print(f"{scale:>6}  {total:>10,}  {d_s[0]} {d_s[1]} {d_s[2]}  {opt:>+10,}")

if __name__ == "__main__":
    main()
