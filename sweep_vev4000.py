"""
Sweep SYN_PASSIVE_EDGE, SYN_PASSIVE_SIZE, SYN_TAKE_THRESHOLD on 493709_combo
specifically to optimize VEV_4000 PnL.
"""
import re
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "493709_combo.py").read_text()
OUTDIR = ROOT / "grid_tmp_vev4000"
OUTDIR.mkdir(exist_ok=True)

DAYS = ["4-1", "4-2", "4-3"]

DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
PROD_LINE_4000  = re.compile(r"^VEV_4000:\s*(-?[\d,]+)\s*$", re.M)


def patch(src: str, name: str, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]+"
    rep = rf"\g<1>{value}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1:
        raise RuntimeError(f"failed to patch {name}, n={n}")
    return new


def run_one(combo):
    edge, size, thr = combo
    src = SRC
    src = patch(src, "SYN_PASSIVE_EDGE", edge)
    src = patch(src, "SYN_PASSIVE_SIZE", size)
    src = patch(src, "SYN_TAKE_THRESHOLD", thr)
    fpath = OUTDIR / f"e{edge}_s{size}_t{int(thr*10)}.py"
    fpath.write_text(src)

    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    out = proc.stdout
    days_total = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    v4k_per_day = [int(x.replace(",", "")) for x in PROD_LINE_4000.findall(out)]
    if len(days_total) >= 4:
        grand = days_total[-1]
    else:
        grand = sum(days_total)
    return combo, v4k_per_day, sum(v4k_per_day), grand


GRID = []
for edge in [6, 7, 8, 9, 10]:
    for size in [40, 80, 150]:
        for thr in [0.0, 0.25, 0.5, 1.0]:
            GRID.append((edge, size, thr))


def main():
    print(f"Running {len(GRID)} configs on {len(DAYS)} days...")
    results = []
    with ProcessPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(run_one, g): g for g in GRID}
        for f in as_completed(futs):
            try:
                combo, v4k, v4k_total, grand = f.result()
            except Exception as e:
                print("err:", futs[f], e); continue
            results.append((combo, v4k, v4k_total, grand))
    return results


if __name__ == "__main__":
    results = main()
    # Sort by VEV_4000 total
    results.sort(key=lambda r: r[2], reverse=True)
    print(f"\n{'edge':>4} {'size':>4} {'thr':>4} | {'d1':>7} {'d2':>7} {'d3':>7} | {'V4K_total':>9} | {'GRAND':>8}")
    print("-"*72)
    for (edge, sz, thr), v4k, v4k_total, grand in results:
        d1, d2, d3 = (v4k + [0,0,0])[:3]
        print(f"{edge:>4} {sz:>4} {thr:>4} | {d1:>7,} {d2:>7,} {d3:>7,} | {v4k_total:>9,} | {grand:>8,}")
