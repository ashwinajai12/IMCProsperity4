"""Sweep OPTION_IMBALANCE_SCALE for VEV_5000-only OBI bias."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_obiopt.py").read_text()
OUTDIR = ROOT / "grid_tmp_obi5000"
OUTDIR.mkdir(exist_ok=True)

# Wider range — 5000 has bigger fair (~1300) so larger scales may be productive.
SCALES = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.5, 10.0]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(scale):
    src = patch_value(SRC, "OPTION_IMBALANCE_SCALE", f"{scale:.2f}")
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
    pnl_5000 = sum(int(m.replace(",", "")) for m in re.findall(r"VEV_5000:\s*(-?[\d,]+)", r.stdout))
    pnl_5100 = sum(int(m.replace(",", "")) for m in re.findall(r"VEV_5100:\s*(-?[\d,]+)", r.stdout))
    pnl_5200 = sum(int(m.replace(",", "")) for m in re.findall(r"VEV_5200:\s*(-?[\d,]+)", r.stdout))
    return scale, total, per_day, pnl_5000, pnl_5100, pnl_5200


def main():
    print(f"Sweeping OPTION_IMBALANCE_SCALE on VEV_5000 only: {SCALES}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, s): s for s in SCALES}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 230820
    bd = [75700, 78384, 76736]
    print(f"{'scale':>6}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  "
          f"{'5000':>8} {'5100':>8} {'5200':>8}  {'vs_base':>9}  {'dom?':>5}")
    for scale, total, per_day, p5000, p5100, p5200 in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{scale:>6.2f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  "
              f"{p5000:>+8,} {p5100:>+8,} {p5200:>+8,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline (395824.py): $230,820  per-day [75700, 78384, 76736]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best total: scale={best[0]:.2f} -> {best[1]:,} (delta {best[1]-base:+,})")
    # Check per-day domination of best
    best_pd = best[2]
    if best_pd:
        dominates = all(best_pd[i] >= bd[i] for i in range(3))
        print(f"Best dominates baseline on all 3 days? {'YES' if dominates else 'NO'}")
        for i in range(3):
            print(f"  D{i}: {best_pd[i]:,} vs baseline {bd[i]:,} = {best_pd[i]-bd[i]:+,}")


if __name__ == "__main__":
    main()
