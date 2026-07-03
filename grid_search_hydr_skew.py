import re
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "383721_tuned.py").read_text()
OUTDIR = ROOT / "grid_tmp_hydr"
OUTDIR.mkdir(exist_ok=True)

VALUES = [1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 15.0, 20.0, 30.0, 50.0]

def patch(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new

def run_one(skew):
    src = patch(SRC, "HYDROGEL_INVENTORY_SKEW", skew)
    tag = f"hsk{skew}".replace(".", "p")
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
    hydr = re.findall(r"HYDROGEL_PACK:\s*(-?[\d,]+)", r.stdout)
    hydr = [int(h.replace(",", "")) for h in hydr]
    return skew, total, per_day, hydr

def main():
    print(f"Sweeping HYDROGEL_INVENTORY_SKEW (MM_INVENTORY_SKEW kept at 1.0)")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(run_one, s): s for s in VALUES}
        for fut in as_completed(futures):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    print(f"{'HSKEW':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYDR_total':>12}  {'HYDR_D0':>9} {'HYDR_D1':>9} {'HYDR_D2':>9}")
    for skew, total, per_day, hydr in results:
        d = (per_day + [None]*3)[:3]
        h = (hydr + [None]*3)[:3]
        ht = sum(x for x in h if x is not None)
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        h_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in h]
        print(f"{skew:>5}  {total:>10,}  {d_s[0]} {d_s[1]} {d_s[2]}  {ht:>12,}  {h_s[0]} {h_s[1]} {h_s[2]}")

if __name__ == "__main__":
    main()
