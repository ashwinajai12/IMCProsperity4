"""Sweep (VEV_MR_ENTRY_LONG, VEV_MR_ENTRY_SHORT) — asymmetric entries."""
import re, subprocess, time, itertools
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_zsize.py").read_text()
OUTDIR = ROOT / "grid_tmp_asymentry"
OUTDIR.mkdir(exist_ok=True)

VALUES = [1.75, 2.0, 2.25, 2.5]
COMBOS = list(itertools.product(VALUES, VALUES))


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    elong, eshort = combo
    src = patch_value(SRC, "VEV_MR_ENTRY_LONG",  f"{elong:.2f}")
    src = patch_value(src, "VEV_MR_ENTRY_SHORT", f"{eshort:.2f}")
    tag = f"l{elong}_s{eshort}".replace(".", "")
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
    print(f"Sweeping {len(COMBOS)} (long, short) entry combos...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in COMBOS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 242348
    bd = [80472, 79914, 81962]
    print(f"{'long':>5} {'short':>5}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'VEV':>10}  {'vs_base':>9}  {'dom?':>5}")
    for combo, total, per_day, vev in results:
        elong, eshort = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{elong:>5.2f} {eshort:>5.2f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {vev:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline (long=short=2.0): $242,348 per-day [80472, 79914, 81962]")
    best = max(results, key=lambda r: r[1] or -10**9)
    print(f"Best: long={best[0][0]} short={best[0][1]} -> {best[1]:,} (delta {best[1]-base:+,})")
    if best[2]:
        dom = all(best[2][i] >= bd[i] for i in range(3))
        print(f"Best dominates? {'YES' if dom else 'NO'}")

    # Best dominant
    dominant = [r for r in results if r[2] and all(r[2][i] >= bd[i] for i in range(3))]
    if dominant:
        best_dom = max(dominant, key=lambda r: r[1])
        print(f"Best DOMINANT: long={best_dom[0][0]} short={best_dom[0][1]} -> {best_dom[1]:,} (delta {best_dom[1]-base:+,})")


if __name__ == "__main__":
    main()
