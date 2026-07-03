"""
Strip-and-test on 514793.py: ablate suspect "signal-fitting" components
individually, then progressively. Quantifies what's structural vs noise-fit.

Stripped components:
  V1: MARK_SIGNAL (all to 0) — HG tape bias from bot identity
  V2: MARK67_BIAS, MARK55_BIAS_SCALE — VEF mark fair shifters
  V3: OBI signals — order-book imbalance scales (HG, VEF, cross-product)
  V4: M14_HG single-tick signal (the +2.0/-0.5 inline scale)
  V5: M14_VEF + M01_VEF single-tick signals (M49 + M01 multipliers)
  V6: M14_HG_EMA + M38_HG_EMA bias (slow flow signals)
  V7: TOD on VEF inventory skew (use single value -0.4)
  V8: TOD on EWMA 5000 inventory skew (use single value -0.3)
  VC: ALL of the above (the "minimal" structural strategy)
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "eda_round4_hydrogel" / "514793.py").read_text()
OUTDIR = ROOT / "grid_tmp_strip"
OUTDIR.mkdir(exist_ok=True)

DAYS = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
def PROD(p): return re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)


def patch_const(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]+"
    rep = rf"\g<1>{value}"
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed to patch {name}, n={n}")
    return new


def strip_mark_signal(src):
    """V1: zero out MARK_SIGNAL dict values."""
    pat = r"MARK_SIGNAL: Dict\[str, float\] = \{[^}]+\}"
    new_block = ('MARK_SIGNAL: Dict[str, float] = {\n'
                 '    "Mark 14":  0.0,\n    "Mark 01":  0.0,\n    "Mark 67":  0.0,\n'
                 '    "Mark 38":  0.0,\n    "Mark 55":  0.0,\n}')
    return re.sub(pat, new_block, src, flags=re.S)


def strip_mark67_55(src):
    """V2: kill MARK67_BIAS and MARK55_BIAS_SCALE."""
    src = patch_const(src, "MARK67_BIAS", "0.0")
    src = patch_const(src, "MARK55_BIAS_SCALE", "0.0")
    return src


def strip_obi(src):
    """V3: kill OBI signals — scales to 0."""
    src = patch_const(src, "OBI_SCALE_HG", "0.0")
    src = patch_const(src, "OBI_SCALE_VEF", "0.0")
    # also replace TOD-vef OBI scale and cross-product biases (in run())
    src = src.replace("if _ts_obi < 333_333 or _ts_obi >= 666_666:\n            _obi_vef_scale = 3.0\n        else:\n            _obi_vef_scale = 7.0",
                      "_obi_vef_scale = 0.0\n        if False:\n            _obi_vef_scale = 0.0")
    src = src.replace("vef_obi_hg_bias = max(-2.0, min(2.0, -1.0 * (_obi(vev_depth) if vev_depth is not None else 0.0)))",
                      "vef_obi_hg_bias = 0.0")
    src = src.replace("hg_obi_vef_bias = max(-2.0, min(2.0, -0.3 * (_obi(hg_depth) if hg_depth is not None else 0.0)))",
                      "hg_obi_vef_bias = 0.0")
    return src


def strip_m14_hg_inline(src):
    """V4: kill M14_HG inline single-tick signal (the 2.0 buy bullish + sell bearish)."""
    # Replace the inner block of the m14_hg_signal accumulator with no-ops
    src = src.replace("m14_hg_signal -= _m14_scale_tod * qty_t / 50.0",
                      "m14_hg_signal -= 0.0 * qty_t / 50.0")
    src = src.replace("m14_hg_signal += 2.0 * qty_t / 50.0",
                      "m14_hg_signal += 0.0 * qty_t / 50.0")
    return src


def strip_vef_inline(src):
    """V5: kill M14_VEF + M01_VEF inline single-tick signals (M49 + M01 multipliers)."""
    src = src.replace("_m49_s = 0.5 if qty < 11 else 2.0",
                      "_m49_s = 0.0 if qty < 11 else 0.0")
    src = src.replace("m01_vef_signal += 1.0 * qty / 50.0",
                      "m01_vef_signal += 0.0 * qty / 50.0")
    src = src.replace("m01_vef_signal -= 1.0 * qty / 50.0",
                      "m01_vef_signal -= 0.0 * qty / 50.0")
    return src


def strip_hg_emas(src):
    """V6: kill M14_HG_EMA and M38_HG_EMA biases."""
    src = src.replace("m14_hg_ema_bias = max(-3.0, min(3.0, 0.05 * m14_hg_ema))",
                      "m14_hg_ema_bias = 0.0")
    src = src.replace("m38_hg_ema_bias = max(-3.0, min(3.0, -0.1 * m38_hg_ema))",
                      "m38_hg_ema_bias = 0.0")
    return src


def strip_vef_tod_skew(src):
    """V7: replace TOD VEF inventory skew with single value -0.4."""
    target = ('if sym == "VELVETFRUIT_EXTRACT":\n'
              '            # Time-of-day adaptive VEF skew: stronger negative in mid-day (peak drift) +$542\n'
              '            _ts = state.timestamp % 1_000_000\n'
              '            if _ts < 333_333 or _ts >= 666_666:\n'
              '                skew_to_use = -0.3  # early/late: mild negative\n'
              '            else:\n'
              '                skew_to_use = -0.5  # mid-day: stronger')
    replace = ('if sym == "VELVETFRUIT_EXTRACT":\n'
               '            skew_to_use = -0.4  # stripped TOD: single value\n'
               '            if False:\n'
               '                skew_to_use = -0.5')
    new = src.replace(target, replace)
    if new == src: raise RuntimeError("V7 TOD strip failed")
    return new


def strip_ewma_tod_skew(src):
    """V8: replace TOD EWMA 5000 skew with single value -0.3."""
    target = ('if sym == "VEV_5000":\n'
              '            _ts_e = state.timestamp % 1_000_000\n'
              '            if _ts_e < 333_333 or _ts_e >= 666_666:\n'
              '                _ewma_skew = -0.1\n'
              '            else:\n'
              '                _ewma_skew = -0.5\n'
              '        else:\n'
              '            _ewma_skew = EWMA_INVENTORY_SKEW')
    replace = ('if sym == "VEV_5000":\n'
               '            _ewma_skew = -0.3  # stripped TOD: single value\n'
               '        else:\n'
               '            _ewma_skew = EWMA_INVENTORY_SKEW')
    new = src.replace(target, replace)
    if new == src: raise RuntimeError("V8 TOD EWMA strip failed")
    return new


VARIANTS = [
    ("v0_baseline",    lambda s: s),
    ("v1_no_marksig",  strip_mark_signal),
    ("v2_no_m67_m55",  strip_mark67_55),
    ("v3_no_obi",      strip_obi),
    ("v4_no_m14_hg",   strip_m14_hg_inline),
    ("v5_no_vef_inline", strip_vef_inline),
    ("v6_no_hg_emas",  strip_hg_emas),
    ("v7_no_vef_tod",  strip_vef_tod_skew),
    ("v8_no_ewma_tod", strip_ewma_tod_skew),
    ("vc_minimal",     lambda s: strip_ewma_tod_skew(strip_vef_tod_skew(strip_hg_emas(strip_vef_inline(strip_m14_hg_inline(strip_obi(strip_mark67_55(strip_mark_signal(s))))))))),
]


def make(tag, transform):
    src2 = transform(SRC)
    fpath = OUTDIR / f"{tag}.py"
    fpath.write_text(src2)
    return fpath


def run(tag, fpath):
    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout
    days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days) > len(DAYS): days = days[:-1]
    products = ["HYDROGEL_PACK","VELVETFRUIT_EXTRACT","VEV_4000","VEV_4500",
                "VEV_5000","VEV_5100","VEV_5200","VEV_5300","VEV_5400","VEV_5500"]
    per = {p: sum(int(x.replace(",", "")) for x in PROD(p).findall(out)) for p in products}
    return tag, days, per, proc.stderr


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    paths = [(tag, make(tag, t)) for tag, t in VARIANTS]
    results = []
    for tag, fp in paths:
        print(f"running {tag}...", flush=True)
        results.append(run(tag, fp))

    base_grand = None
    print(f"\n{'tag':>20} | {'d1':>9} {'d2':>9} {'d3':>9} | {'GRAND':>10} | {'Δ vs V0':>10}")
    print("-" * 80)
    for tag, days, per, _ in results:
        grand = sum(days)
        if tag == "v0_baseline": base_grand = grand
        delta = grand - base_grand if base_grand is not None else 0
        delta_str = f"{delta:+,}" if tag != "v0_baseline" else "—"
        print(f"{tag:>20s} | " + " ".join(f"{x:>9,}" for x in days)
              + f" | {grand:>10,} | {delta_str:>10}")

    # Per-product detail
    print(f"\n{'tag':>20} | {'HG':>8} {'VEF':>8} {'V4K':>7} {'V45':>7} {'V50':>7} {'V51':>7} {'V52':>7} {'V53':>7} {'V54':>7} {'V55':>7}")
    print("-" * 110)
    for tag, _, per, _ in results:
        print(f"{tag:>20s} | "
              f"{per['HYDROGEL_PACK']:>8,} {per['VELVETFRUIT_EXTRACT']:>8,} "
              f"{per['VEV_4000']:>7,} {per['VEV_4500']:>7,} "
              f"{per['VEV_5000']:>7,} {per['VEV_5100']:>7,} "
              f"{per['VEV_5200']:>7,} {per['VEV_5300']:>7,} "
              f"{per['VEV_5400']:>7,} {per['VEV_5500']:>7,}")


if __name__ == "__main__":
    main()
