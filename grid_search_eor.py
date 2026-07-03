"""Sweep HYDROGEL_EOR_ANCHOR_WEIGHT — pull toward 10000 vs wall during last 1% of day."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_combo.py").read_text()
OUTDIR = ROOT / "grid_tmp_eor"
OUTDIR.mkdir(exist_ok=True)

WEIGHTS = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(weight):
    src = patch_value(SRC, "HYDROGEL_EOR_ANCHOR_WEIGHT", f"{weight}")
    tag = f"w{weight}".replace(".", "")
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
    return weight, total, per_day, hyd


def main():
    print(f"Sweeping HYDROGEL_EOR_ANCHOR_WEIGHT = {WEIGHTS}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, w): w for w in WEIGHTS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 249878  # combo baseline
    bd_combo = [83318, 83328, 83233]  # combo per-day
    bd_zsize = [81138, 82310, 83030]
    threshold_5pct = 246477 * 0.05
    print(f"5% threshold (vs zsize): ${threshold_5pct:,.0f}\n")
    print(f"{'EOR_w':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYD':>10}  {'vs_zsize':>9}  {'pct':>5}  {'vs_combo':>9}  {'5pct?':>5}")
    for weight, total, per_day, hyd in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_zsize = total - 246477 if total is not None else 0
        delta_combo = total - 249878 if total is not None else 0
        delta_zs = f"{delta_zsize:>+9,}" if total is not None else f"{'--':>9}"
        delta_co = f"{delta_combo:>+9,}" if total is not None else f"{'--':>9}"
        pct = 100 * delta_zsize / 246477 if total is not None else 0
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        five = "YES" if delta_zsize > threshold_5pct else "no"
        print(f"{weight:>5.1f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {hyd:>+10,}  {delta_zs}  {pct:>+4.1f}%  {delta_co}  {five:>5}")

    print(f"\nBaseline zsize: $246,477")
    print(f"Baseline combo (current): $249,878")


if __name__ == "__main__":
    main()
