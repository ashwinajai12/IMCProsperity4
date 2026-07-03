"""Sweep SYN_PASSIVE_EDGE — diagnosing why VEV_4000 made only $182 live D2 vs $11,679 backtest D2.
Live trade log shows our passive quotes at fair±9 sit outside competitive BBO."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_synedge.py").read_text()
OUTDIR = ROOT / "grid_tmp_synedge"
OUTDIR.mkdir(exist_ok=True)

EDGES = [2, 3, 4, 5, 6, 7, 8, 9, 12]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(edge):
    src = patch_value(SRC, "SYN_PASSIVE_EDGE", f"{edge}")
    tag = f"e{edge}"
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
    pnl_4000 = sum(int(m.replace(",", "")) for m in re.findall(r"VEV_4000:\s*(-?[\d,]+)", r.stdout))
    return edge, total, per_day, pnl_4000


def main():
    print(f"Sweeping SYN_PASSIVE_EDGE = {EDGES}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, e): e for e in EDGES}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 233140  # current obiopt baseline
    bd = [75852, 79428, 77860]  # per-day baseline
    print(f"{'edge':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV_4000':>10}  {'vs_base':>9}  {'dom?':>5}")
    for edge, total, per_day, p4k in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{edge:>5}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {p4k:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline obiopt (edge=9): $233,140 per-day [75852, 79428, 77860]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best total: edge={best[0]} -> {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        dom = all(best[2][i] >= bd[i] for i in range(3))
        print(f"Best dominates baseline on all 3 days? {'YES' if dom else 'NO'}")


if __name__ == "__main__":
    main()
