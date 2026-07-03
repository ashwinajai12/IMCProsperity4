"""Sweep VEV_MR_SIZE_MAX with SCALE=2.0 (mid of dominant plateau).
Test whether higher cap captures more alpha when the SCALE expression hits the cap."""
import re, subprocess, time, itertools
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_zsize.py").read_text()
OUTDIR = ROOT / "grid_tmp_zsizemax"
OUTDIR.mkdir(exist_ok=True)

# (scale, max_size) pairs
COMBOS = [
    (2.0,  60),  (2.0,  90),  (2.0, 120), (2.0, 150),
    (3.0,  60),  (3.0,  90),  (3.0, 120), (3.0, 150),
    (1.5, 120), (1.5, 150),
]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    scale, mx = combo
    src = patch_value(SRC, "VEV_MR_SIZE_SCALE", f"{scale:.2f}")
    src = patch_value(src, "VEV_MR_SIZE_MAX", f"{mx}")
    tag = f"s{scale}_m{mx}".replace(".", "")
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
    print(f"Sweeping (scale, max) combos: {COMBOS}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in COMBOS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 233140
    bd = [75852, 79428, 77860]
    print(f"{'scale':>5} {'max':>4}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV':>10}  {'vs_base':>9}  {'dom?':>5}")
    for combo, total, per_day, vev in results:
        scale, mx = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{scale:>5.1f} {mx:>4}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline obiopt: $233,140 per-day [75852, 79428, 77860]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best: scale={best[0][0]} max={best[0][1]} -> {best[1]:,} (delta {best[1]-base:+,})")


if __name__ == "__main__":
    main()
