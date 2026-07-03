"""Sweep HYDROGEL_INVENTORY_SKEW on the obiopt base.
Live log 446414: HYD ran +200 long (limit) all day during sustained drift below 10000.
Stronger skew should back off earlier and reduce drawdown."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_obiopt.py").read_text()
OUTDIR = ROOT / "grid_tmp_hydskew"
OUTDIR.mkdir(exist_ok=True)

SKEWS = [3.0, 5.0, 7.0, 10.0, 12.0, 15.0, 20.0, 25.0]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(skew):
    src = patch_value(SRC, "HYDROGEL_INVENTORY_SKEW", f"{skew:.1f}")
    tag = f"sk{skew}".replace(".", "")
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
    return skew, total, per_day, hyd


def main():
    print(f"Sweeping HYDROGEL_INVENTORY_SKEW = {SKEWS}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, s): s for s in SKEWS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 233140  # obiopt baseline (with skew=5.0)
    bd = [75852, 79428, 77860]
    print(f"{'skew':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYD':>10}  {'vs_base':>9}  {'dom?':>5}")
    for skew, total, per_day, hyd in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{skew:>5.1f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {hyd:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline obiopt (skew=5): $233,140 per-day [75852, 79428, 77860]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best total: skew={best[0]} -> {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        dom = all(best[2][i] >= bd[i] for i in range(3))
        print(f"Best dominates baseline on all 3 days? {'YES' if dom else 'NO'}")


if __name__ == "__main__":
    main()
