"""Sweep BS_BIAS_SCALE: blend EWMA fair with BS_fair + structural offsets."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_bsbias.py").read_text()
OUTDIR = ROOT / "grid_tmp_bsbias"
OUTDIR.mkdir(exist_ok=True)

SCALES = [0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(scale):
    src = patch_value(SRC, "BS_BIAS_SCALE", f"{scale:.2f}")
    tag = f"s{scale}".replace(".", "")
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
    strike_pnls = {}
    for K in (5000, 5100, 5200, 5300, 5400, 5500):
        strike_pnls[K] = sum(int(m.replace(",", "")) for m in re.findall(rf"VEV_{K}:\s*(-?[\d,]+)", r.stdout))
    return scale, total, per_day, strike_pnls


def main():
    print(f"Sweeping BS_BIAS_SCALE = {SCALES}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, s): s for s in SCALES}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 246477
    bd = [81138, 82310, 83030]
    print(f"{'scale':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  "
          f"{'5000':>7} {'5100':>7} {'5200':>7} {'5300':>7} {'5400':>7} {'5500':>7}  "
          f"{'vs_base':>9}  {'dom?':>5}")
    for scale, total, per_day, strike_pnls in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        s_s = "  ".join(f"{strike_pnls[K]:>+7,}" for K in (5000, 5100, 5200, 5300, 5400, 5500))
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{scale:>5.2f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {s_s}  {delta_s}  {dom:>5}")

    print(f"\nBaseline zsize (BS_BIAS=0): $246,477 per-day [81138, 82310, 83030]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best total: scale={best[0]} -> {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        dom = all(best[2][i] >= bd[i] for i in range(3))
        print(f"Best dominates? {'YES' if dom else 'NO'}")


if __name__ == "__main__":
    main()
