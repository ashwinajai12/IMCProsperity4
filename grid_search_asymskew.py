"""Sweep HYDROGEL asymmetric inventory skew (safe, danger) pairs."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "395824_asymskew.py").read_text()
OUTDIR = ROOT / "grid_tmp_asymskew"
OUTDIR.mkdir(exist_ok=True)

# (safe, danger) pairs to test. Baseline-equivalent is (5.0, 5.0)
COMBOS = [
    (5.0, 5.0),    # baseline-symmetric (5.0/5.0)
    (4.0, 7.0),    # user spec
    (5.0, 7.0),    # raise danger only
    (3.0, 7.0),    # weaker safe + raised danger
    (5.0, 8.0),    # higher danger
    (5.0, 10.0),   # much higher danger
    (4.0, 8.0),    #
    (4.0, 6.0),    # mild asymmetry
    (3.0, 6.0),    # mild but more aggressive
    (5.0, 6.0),    # tiny danger boost
]


def patch_value(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]*"
    rep = rf"\g<1>{value}  "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}")
    return new


def run_one(combo):
    safe, danger = combo
    src = patch_value(SRC, "HYDROGEL_SKEW_DANGER", f"{danger:.1f}")
    src = patch_value(src, "HYDROGEL_SKEW_SAFE", f"{safe:.1f}")
    tag = f"s{safe}_d{danger}".replace(".", "")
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
    return combo, total, per_day, hyd


def main():
    print(f"Sweeping {len(COMBOS)} (safe, danger) skew combos...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, c): c for c in COMBOS}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    results.sort(key=lambda r: r[0])
    base = 246477
    bd = [81138, 82310, 83030]
    print(f"{'safe':>5} {'danger':>7}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'HYD':>10}  {'vs_base':>9}  {'dom?':>5}")
    for combo, total, per_day, hyd in results:
        safe, danger = combo
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta_s = f"{total-base:>+9,}" if total is not None else f"{'--':>9}"
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= bd[i] for i in range(3))) else "no"
        print(f"{safe:>5.1f} {danger:>7.1f}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {hyd:>+10,}  {delta_s}  {dom:>5}")

    print(f"\nBaseline zsize: $246,477 per-day [81138, 82310, 83030]")
    dominant = [r for r in results if r[2] and all(r[2][i] >= bd[i] for i in range(3))]
    if dominant:
        best_dom = max(dominant, key=lambda r: r[1])
        print(f"Best DOMINANT: safe={best_dom[0][0]} danger={best_dom[0][1]} -> {best_dom[1]:,} (delta {best_dom[1]-base:+,})")


if __name__ == "__main__":
    main()
