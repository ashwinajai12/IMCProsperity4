"""Sweep VEV_MR_SIZE base + MAX combinations on zsize baseline."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_zsize.py").read_text()
OUTDIR = ROOT / "grid_tmp_vbase"
OUTDIR.mkdir(exist_ok=True)

# (base, max) combos
COMBOS = [
    (30, 60),    # current baseline
    (40, 80),    # 33% larger
    (50, 100),   # 67% larger
    (60, 120),   # 2x
    (80, 160),   # 2.67x
    (100, 200),  # 3.33x — fills position limit on a single big z
    (50, 60),    # bigger base, same cap
    (60, 60),    # base = cap (basically flat-large size)
    (80, 80),    #
    (100, 100),  #
    (40, 200),   # small base, very high cap
    (30, 200),   # original base, very high cap
]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    base, mx = combo
    src = patch_value(SRC, "VEV_MR_SIZE", f"{base}")
    src = patch_value(src, "VEV_MR_SIZE_MAX", f"{mx}")
    tag = f"b{base}_m{mx}"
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
    print(f"Sweeping {len(COMBOS)} (base, max) VEV size combos...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in COMBOS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 246477
    bd = [81138, 82310, 83030]
    threshold_5pct = base * 0.05
    print(f"5% threshold = ${threshold_5pct:,.0f}\n")
    print(f"{'base':>4} {'max':>4}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV':>10}  {'vs_base':>9}  {'pct':>5}  {'dom?':>5}  {'5pct?':>5}")
    for combo, total, per_day, vev in results:
        b, mx = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta = total - base if total is not None else 0
        delta_s = f"{delta:>+9,}" if total is not None else f"{'--':>9}"
        pct = 100 * delta / base if total is not None else 0
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        five = "YES" if delta > threshold_5pct else "no"
        print(f"{b:>4} {mx:>4}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}  {delta_s}  {pct:>+4.1f}%  {dom:>5}  {five:>5}")

    print(f"\nBaseline zsize (30, 60): $246,477")


if __name__ == "__main__":
    main()
