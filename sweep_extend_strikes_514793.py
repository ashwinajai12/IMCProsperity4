"""
Test extending TRADE_STRIKES on the 514793 baseline.

Variants:
  V0: baseline as-is (TRADE_STRIKES=[5200..5500], EWMA=[5000,5100])
  V1: move 5000 from EWMA to TRADE
  V2: move 5100 from EWMA to TRADE
  V3: move both
  V4: add 5000/5100 to TRADE, keep also in EWMA (EWMA writes second, wins) — sanity null
  V5: add 6000/6500 to TRADE (predicted: no-op)

For V1-V3 we fall back to σ_passive = σ_take (0.235) for 5000/5100 since
MARK22_SIGMA_PASSIVE_BASE doesn't have entries. The code's `.get(K, sigma)`
fallback handles this naturally.

Key per-product PnL reported: HG, VEF, all VEV_*, plus GRAND.
"""
import re, subprocess, shutil
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
SRC_FILE = ROOT / "eda_round4_hydrogel" / "514793.py"
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
OUTDIR = ROOT / "grid_tmp_extend_strikes"
OUTDIR.mkdir(exist_ok=True)
SRC0 = SRC_FILE.read_text()

DAYS = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
def PROD(p): return re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)

# Patches: each maps a name to a tuple of (TRADE_STRIKES_value, EWMA_STRIKES_value)
VARIANTS = {
    "v0_baseline":    ("[5200, 5300, 5400, 5500]",       "[5000, 5100]"),
    "v1_add_5000":    ("[5000, 5200, 5300, 5400, 5500]", "[5100]"),
    "v2_add_5100":    ("[5100, 5200, 5300, 5400, 5500]", "[5000]"),
    "v3_add_both":    ("[5000, 5100, 5200, 5300, 5400, 5500]", "[]"),
    "v4_add_5000_dual": ("[5000, 5200, 5300, 5400, 5500]", "[5000, 5100]"),
    "v5_add_6000_6500": ("[5200, 5300, 5400, 5500, 6000, 6500]", "[5000, 5100]"),
}


def patch(src, ts_val, es_val):
    src = re.sub(r'^TRADE_STRIKES\s*=\s*\[[^\]]*\][^\n]*$',
                 f'TRADE_STRIKES  = {ts_val}',
                 src, count=1, flags=re.M)
    src = re.sub(r'^EWMA_STRIKES\s*=\s*\[[^\]]*\][^\n]*$',
                 f'EWMA_STRIKES         = {es_val}',
                 src, count=1, flags=re.M)
    return src


def make(tag, ts, es):
    src = patch(SRC0, ts, es)
    fpath = OUTDIR / f"{tag}.py"
    fpath.write_text(src)
    # sanity check that both lines were patched
    assert f"TRADE_STRIKES  = {ts}" in src, f"failed TRADE_STRIKES patch in {tag}"
    assert f"EWMA_STRIKES         = {es}" in src, f"failed EWMA patch in {tag}"
    return fpath


def run_one(tag, fpath):
    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout
    days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days) > len(DAYS):
        days = days[:-1]
    products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT",
                "VEV_4000","VEV_4500","VEV_5000","VEV_5100",
                "VEV_5200","VEV_5300","VEV_5400","VEV_5500","VEV_6000","VEV_6500"]
    per_prod = {}
    for p in products:
        vals = [int(x.replace(",", "")) for x in PROD(p).findall(out)]
        per_prod[p] = sum(vals) if vals else 0
    return tag, days, per_prod, proc.stderr


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    paths = [(tag, ts, es, make(tag, ts, es)) for tag, (ts, es) in VARIANTS.items()]
    results = []
    for tag, ts, es, fp in paths:
        print(f"running {tag}...", flush=True)
        results.append(run_one(tag, fp))

    # Header
    print(f"\n{'tag':>22} | {'d1':>9} {'d2':>9} {'d3':>9} | {'GRAND':>10} | {'5000':>7} {'5100':>7} {'5200':>7} {'5300':>7} {'5400':>7} {'5500':>7} {'6000':>5} {'6500':>5}")
    print("-" * 145)
    base_grand = None
    for tag, days, prod, _ in results:
        grand = sum(days)
        if tag == "v0_baseline": base_grand = grand
        delta = "" if base_grand is None or tag == "v0_baseline" else f"  ({grand - base_grand:+,})"
        line = f"{tag:>22s} | " + " ".join(f"{x:>9,}" for x in days) + f" | {grand:>10,}{delta}"
        print(line)
        print(f"{'   per-strike →':>22s} |          |          |          |             "
              f"| {prod['VEV_5000']:>7,} {prod['VEV_5100']:>7,} "
              f"{prod['VEV_5200']:>7,} {prod['VEV_5300']:>7,} "
              f"{prod['VEV_5400']:>7,} {prod['VEV_5500']:>7,} "
              f"{prod['VEV_6000']:>5,} {prod['VEV_6500']:>5,}")
        print(f"{'   HG/VEF/SYN →':>22s} | HG {prod['HYDROGEL_PACK']:>8,} | VEF {prod['VELVETFRUIT_EXTRACT']:>8,} | "
              f"V4K {prod['VEV_4000']:>6,} | V45 {prod['VEV_4500']:>6,}")


if __name__ == "__main__":
    main()
