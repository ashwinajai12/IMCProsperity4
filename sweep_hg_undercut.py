"""
Quick sweep over (DEFAULT_K, SIZE, SKEW_TICKS_AT_LIMIT) for hg_undercut.py
on R4 days 1-3.
"""
import re
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "hg_undercut.py").read_text()
OUTDIR = ROOT / "grid_tmp_hg_undercut"
OUTDIR.mkdir(exist_ok=True)

DAYS = ["4-1", "4-2", "4-3"]

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
PROD_LINE = re.compile(r"^HYDROGEL_PACK:\s*(-?[\d,]+)\s*$", re.M)


def patch(src: str, name: str, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]+"
    rep = rf"\g<1>{value}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    k, size, skew = combo
    src = SRC
    src = patch(src, "DEFAULT_K", k)
    src = patch(src, "SIZE", size)
    src = patch(src, "SKEW_TICKS_AT_LIMIT", f"{skew:.1f}")
    fpath = OUTDIR / f"k{k}_s{size}_sk{int(skew*10)}.py"
    fpath.write_text(src)

    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = proc.stdout
    days_total = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    hg_per_day = [int(x.replace(",", "")) for x in PROD_LINE.findall(out)]
    if len(days_total) >= 4:
        per_day = days_total[:-1]; grand = days_total[-1]
    else:
        per_day = days_total; grand = sum(per_day)
    return combo, hg_per_day, grand


GRID = []
for k in [3, 4, 5, 6, 7]:
    for size in [30, 60]:
        for skew in [0.0, 4.0, 8.0]:
            GRID.append((k, size, skew))


def main():
    print(f"Running {len(GRID)} configs on {len(DAYS)} days...")
    results = []
    with ProcessPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(run_one, g): g for g in GRID}
        for f in as_completed(futs):
            try:
                combo, hg, grand = f.result()
            except Exception as e:
                print("err:", futs[f], e); continue
            results.append((combo, hg, grand))
    return results


if __name__ == "__main__":
    results = main()
    results.sort(key=lambda r: r[2], reverse=True)
    print(f"\n{'k':>3} {'size':>5} {'skew':>5} | {'d1':>7} {'d2':>7} {'d3':>7} | {'total':>8}")
    print("-"*55)
    for (k, s, sk), hg, total in results:
        d1, d2, d3 = (hg + [0,0,0])[:3]
        print(f"{k:>3} {s:>5} {sk:>5.1f} | {d1:>7,} {d2:>7,} {d3:>7,} | {total:>8,}")
