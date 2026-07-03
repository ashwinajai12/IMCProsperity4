"""Sweep VEV_MR_EXIT on 395824_zsize.py base ($235,071 baseline)."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_zsize.py").read_text()
OUTDIR = ROOT / "grid_tmp_vexit"
OUTDIR.mkdir(exist_ok=True)

EXITS = [0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(exit_z):
    src = patch_value(SRC, "VEV_MR_EXIT", f"{exit_z:.2f}")
    tag = f"e{exit_z}".replace(".", "")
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
    return exit_z, total, per_day, vev


def main():
    print(f"Sweeping VEV_MR_EXIT = {EXITS}")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, e): e for e in EXITS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 235071
    bd = [76282, 79614, 79174]
    print(f"{'exit':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV':>10}  {'vs_base':>9}  {'dom?':>5}")
    for exit_z, total, per_day, vev in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{exit_z:>5.2f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline zsize (exit=0.5): $235,071 per-day [76282, 79614, 79174]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best total: exit={best[0]} -> {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        dom = all(best[2][i] >= bd[i] for i in range(3))
        print(f"Best dominates baseline on all 3 days? {'YES' if dom else 'NO'}")


if __name__ == "__main__":
    main()
