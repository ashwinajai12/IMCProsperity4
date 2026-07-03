"""Feature removal experiments on 467230.py — find what can be subtracted to gain backtest."""
import re, subprocess, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "467230.py").read_text()
OUTDIR = ROOT / "grid_tmp_remove"
OUTDIR.mkdir(exist_ok=True)


def variant_baseline(src):
    return src


def variant_no_imbalance_bias(src):
    return src.replace("ENABLE_IMBALANCE_BIAS = True", "ENABLE_IMBALANCE_BIAS = False")


def variant_imbalance_zero(src):
    return re.sub(r"^IMBALANCE_SHIFT_SCALE\s*=\s*[^\n#]*", "IMBALANCE_SHIFT_SCALE = 0.0", src, count=1, flags=re.M)


def variant_sym_entry(src):
    return re.sub(r"^VEV_MR_ENTRY_SHORT\s*=\s*[^\n#]*", "VEV_MR_ENTRY_SHORT      = 2.0", src, count=1, flags=re.M)


def variant_no_4500(src):
    return src.replace("[4500, 5000, 5100, 5200, 5300, 5400, 5500]", "[5000, 5100, 5200, 5300, 5400, 5500]")


def variant_no_hg_takes(src):
    return src.replace("HG_TAKES_ENABLED     = True", "HG_TAKES_ENABLED     = False")


def variant_autocorr_loose(src):
    return re.sub(r"^AUTOCORR_GATE\s*=\s*[^\n#]*", "AUTOCORR_GATE         = 0.0", src, count=1, flags=re.M)


def variant_autocorr_strict(src):
    return re.sub(r"^AUTOCORR_GATE\s*=\s*[^\n#]*", "AUTOCORR_GATE         = -0.10", src, count=1, flags=re.M)


def variant_lower_skew(src):
    return re.sub(r"^HG_INVENTORY_SKEW\s*=\s*[^\n#]*", "HG_INVENTORY_SKEW    = 2.0", src, count=1, flags=re.M)


def variant_higher_skew(src):
    return re.sub(r"^HG_INVENTORY_SKEW\s*=\s*[^\n#]*", "HG_INVENTORY_SKEW    = 4.0", src, count=1, flags=re.M)


def variant_no_anchor(src):
    return re.sub(r"^HG_ANCHOR_WEIGHT\s*=\s*[^\n#]*", "HG_ANCHOR_WEIGHT     = 0.0", src, count=1, flags=re.M)


def variant_full_anchor(src):
    return re.sub(r"^HG_ANCHOR_WEIGHT\s*=\s*[^\n#]*", "HG_ANCHOR_WEIGHT     = 1.0", src, count=1, flags=re.M)


VARIANTS = {
    "baseline":            variant_baseline,
    "no_imbalance_bias":   variant_no_imbalance_bias,
    "sym_entry":           variant_sym_entry,
    "no_4500":             variant_no_4500,
    "no_hg_takes":         variant_no_hg_takes,
    "autocorr_loose_0":    variant_autocorr_loose,
    "autocorr_strict":     variant_autocorr_strict,
    "lower_skew_2":        variant_lower_skew,
    "higher_skew_4":       variant_higher_skew,
}


def run_one(name_fn):
    name, fn = name_fn
    src = fn(SRC)
    subdir = OUTDIR / name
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
    return name, total, per_day


def main():
    print(f"Testing {len(VARIANTS)} feature-removal variants on 467230 base ($250,933, $7,200 live)...")
    t0 = time.time()
    results = []
    with ProcessPoolExecutor(max_workers=8) as ex:
        for fut in as_completed({ex.submit(run_one, item): item for item in VARIANTS.items()}):
            results.append(fut.result())
    print(f"Done in {time.time()-t0:.0f}s\n")

    order = list(VARIANTS.keys())
    results.sort(key=lambda r: order.index(r[0]))
    base_total = 250933
    base_pd = [85358, 77620, 87956]
    print(f"{'variant':>22}  {'Total':>10}  {'D0':>9} {'D1':>9} {'D2':>9}  {'vs_base':>9}  {'pct':>5}  {'dom?':>5}")
    for name, total, per_day in results:
        d = (per_day + [None]*3)[:3]
        d_s = [f"{x:>9,}" if x is not None else f"{'--':>9}" for x in d]
        delta = total - base_total if total is not None else 0
        delta_s = f"{delta:>+9,}" if total is not None else f"{'--':>9}"
        pct = 100 * delta / base_total if total is not None else 0
        total_s = f"{total:>10,}" if total is not None else f"{'--':>10}"
        dom = "YES" if (per_day and all(per_day[i] >= base_pd[i] for i in range(3))) else "no"
        print(f"{name:>22}  {total_s}  {d_s[0]} {d_s[1]} {d_s[2]}  {delta_s}  {pct:>+4.1f}%  {dom:>5}")

    print(f"\nBaseline 467230: $250,933, $7,200 live")
    print(f"Hunting for: variants that BEAT baseline (suggest removing that feature)")


if __name__ == "__main__":
    main()
