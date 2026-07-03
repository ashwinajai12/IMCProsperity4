"""Sweep VEV_MR_SIZE_SCALE_LONG vs SHORT separately."""
import re, subprocess, time, itertools
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_combo5.py").read_text()
OUTDIR = ROOT / "grid_tmp_asymsize"
OUTDIR.mkdir(exist_ok=True)

LONG_SCALES  = [1.0, 2.0, 3.0, 4.0, 6.0]
SHORT_SCALES = [1.0, 2.0, 3.0, 4.0, 6.0]
COMBOS = list(itertools.product(LONG_SCALES, SHORT_SCALES))


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    sl, ss = combo
    src = patch_value(SRC, "VEV_MR_SIZE_SCALE_LONG",  f"{sl}")
    src = patch_value(src, "VEV_MR_SIZE_SCALE_SHORT", f"{ss}")
    tag = f"l{sl}_s{ss}".replace(".", "")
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
    vev = sum(int(m.replace(",", "")) for m in re.findall(r"VELVETFRUIT_EXTRACT:\s*(-?[\d,]+)", r.stdout))
    return combo, total, per_day, vev


def main():
    print(f"Sweeping {len(COMBOS)} (long_scale, short_scale) combos...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in COMBOS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 251400  # combo2 baseline
    bd_combo = [83355, 83952, 84093]
    threshold_5pct_zsize = 246477 * 0.05
    print(f"5% threshold (vs zsize): ${threshold_5pct_zsize:,.0f}\n")
    print(f"{'long':>5} {'short':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV':>10}  {'vs_zsize':>9}  {'pct':>5}  {'5pct?':>5}")
    for combo, total, per_day, vev in results:
        sl, ss = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta = total - 246477 if total is not None else 0
        delta_s = f"{delta:>+9,}" if total is not None else f"{'--':>9}"
        pct = 100 * delta / 246477 if total is not None else 0
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        five = "YES" if delta > threshold_5pct_zsize else "no"
        print(f"{sl:>5.1f} {ss:>5.1f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}  {delta_s}  {pct:>+4.1f}%  {five:>5}")

    print(f"\nBaseline zsize: $246,477. Combo2: $251,400.")


if __name__ == "__main__":
    main()
