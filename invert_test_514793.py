"""
Inversion test on 514793.py: flip suspect bot-direction signals to opposite sign.

For each "bot signal" component, three variants:
  STRIPPED: signal turned off (= 0)
  ORIGINAL: signal as in 514793 baseline
  INVERTED: signal flipped (= -original)

Interpretation:
  If ORIGINAL > STRIPPED > INVERTED (roughly symmetric around stripped):
    -> signal is fitting directional drift (could be real OR mechanical sim
       artifact). Original sign happens to match the drift direction in local sim.

  If INVERTED ≈ STRIPPED:
    -> signal is uncorrelated noise (no directional content at all).
       Adding or flipping the bias is just random.

  If INVERTED ≈ ORIGINAL:
    -> signal direction is irrelevant; just having any clip might help/hurt
       (e.g., volatility tax). Unlikely.

Components inverted:
  V1: MARK_SIGNAL (HG tape) — biggest candidate, $59k local
  V2: MARK67_BIAS + MARK55_BIAS_SCALE (VEF mark fair shifters) — $13k
  V4: M14_HG inline single-tick — $1k
  V5: VEF inline (M49 + M01 mults) — $3k
  V6: HG EMAs (M14, M38) — $2k
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "eda_round4_hydrogel" / "514793.py").read_text()
OUTDIR = ROOT / "grid_tmp_invert"
OUTDIR.mkdir(exist_ok=True)

DAYS = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)


# ── V1 MARK_SIGNAL strips/inverts ────────────────────────────────────────
def v1_strip(src):
    block = re.search(r"MARK_SIGNAL: Dict\[str, float\] = \{[^}]+\}", src, re.S).group(0)
    new = ('MARK_SIGNAL: Dict[str, float] = {\n'
           '    "Mark 14":  0.0,\n    "Mark 01":  0.0,\n    "Mark 67":  0.0,\n'
           '    "Mark 38":  0.0,\n    "Mark 55":  0.0,\n}')
    return src.replace(block, new)

def v1_invert(src):
    block = re.search(r"MARK_SIGNAL: Dict\[str, float\] = \{[^}]+\}", src, re.S).group(0)
    new = ('MARK_SIGNAL: Dict[str, float] = {\n'
           '    "Mark 14":  -2.0,\n    "Mark 01":  -0.3,\n    "Mark 67":  -0.36,\n'
           '    "Mark 38":  -1.0,\n    "Mark 55":  -0.8,\n}')
    return src.replace(block, new)


# ── V2 MARK67_BIAS + MARK55_BIAS_SCALE ───────────────────────────────────
def patch_const(src, name, value):
    pat = rf"^({re.escape(name)}\s*=\s*)[^\n#]+"
    rep = rf"\g<1>{value} "
    new, n = re.subn(pat, rep, src, count=1, flags=re.M)
    if n != 1: raise RuntimeError(f"failed const {name}")
    return new

def v2_strip(src):
    return patch_const(patch_const(src, "MARK67_BIAS", "0.0"),
                       "MARK55_BIAS_SCALE", "0.0")
def v2_invert(src):
    return patch_const(patch_const(src, "MARK67_BIAS", "-1.4"),
                       "MARK55_BIAS_SCALE", "-0.025")


# ── V4 M14_HG inline ─────────────────────────────────────────────────────
def v4_strip(src):
    src = src.replace("m14_hg_signal -= _m14_scale_tod * qty_t / 50.0",
                      "m14_hg_signal -= 0.0 * qty_t / 50.0")
    src = src.replace("m14_hg_signal += 2.0 * qty_t / 50.0",
                      "m14_hg_signal += 0.0 * qty_t / 50.0")
    return src

def v4_invert(src):
    src = src.replace("m14_hg_signal -= _m14_scale_tod * qty_t / 50.0",
                      "m14_hg_signal += _m14_scale_tod * qty_t / 50.0")
    src = src.replace("m14_hg_signal += 2.0 * qty_t / 50.0",
                      "m14_hg_signal -= 2.0 * qty_t / 50.0")
    return src


# ── V5 VEF inline (M49 + M01) ────────────────────────────────────────────
def v5_strip(src):
    src = src.replace("_m49_s = 0.5 if qty < 11 else 2.0",
                      "_m49_s = 0.0 if qty < 11 else 0.0")
    src = src.replace("m01_vef_signal += 1.0 * qty / 50.0",
                      "m01_vef_signal += 0.0 * qty / 50.0")
    src = src.replace("m01_vef_signal -= 1.0 * qty / 50.0",
                      "m01_vef_signal -= 0.0 * qty / 50.0")
    return src

def v5_invert(src):
    src = src.replace("_m49_s = 0.5 if qty < 11 else 2.0",
                      "_m49_s = -0.5 if qty < 11 else -2.0")
    src = src.replace("m01_vef_signal += 1.0 * qty / 50.0",
                      "m01_vef_signal += -1.0 * qty / 50.0")
    src = src.replace("m01_vef_signal -= 1.0 * qty / 50.0",
                      "m01_vef_signal -= -1.0 * qty / 50.0")
    return src


# ── V6 HG EMAs ───────────────────────────────────────────────────────────
def v6_strip(src):
    src = src.replace("m14_hg_ema_bias = max(-3.0, min(3.0, 0.05 * m14_hg_ema))",
                      "m14_hg_ema_bias = 0.0")
    src = src.replace("m38_hg_ema_bias = max(-3.0, min(3.0, -0.1 * m38_hg_ema))",
                      "m38_hg_ema_bias = 0.0")
    return src

def v6_invert(src):
    src = src.replace("m14_hg_ema_bias = max(-3.0, min(3.0, 0.05 * m14_hg_ema))",
                      "m14_hg_ema_bias = max(-3.0, min(3.0, -0.05 * m14_hg_ema))")
    src = src.replace("m38_hg_ema_bias = max(-3.0, min(3.0, -0.1 * m38_hg_ema))",
                      "m38_hg_ema_bias = max(-3.0, min(3.0, 0.1 * m38_hg_ema))")
    return src


VARIANTS = [
    ("v0_baseline",    lambda s: s),
    ("v1_strip",       v1_strip),
    ("v1_invert",      v1_invert),
    ("v2_strip",       v2_strip),
    ("v2_invert",      v2_invert),
    ("v4_strip",       v4_strip),
    ("v4_invert",      v4_invert),
    ("v5_strip",       v5_strip),
    ("v5_invert",      v5_invert),
    ("v6_strip",       v6_strip),
    ("v6_invert",      v6_invert),
]


def run(tag, fpath):
    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout
    days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days) > len(DAYS): days = days[:-1]
    return tag, days


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    paths = []
    for tag, t in VARIANTS:
        fp = OUTDIR / f"{tag}.py"
        fp.write_text(t(SRC))
        paths.append((tag, fp))
    results = []
    for tag, fp in paths:
        print(f"running {tag}...", flush=True)
        results.append(run(tag, fp))

    base_grand = sum(results[0][1])
    print(f"\nbaseline: ${base_grand:,}\n")
    print(f"{'component':>15} | {'strip':>11} | {'baseline':>11} | {'invert':>11} | {'sym':>8}")
    print("-" * 75)
    by_tag = {tag: sum(days) for tag, days in results}
    for v in ["v1", "v2", "v4", "v5", "v6"]:
        s_grand = by_tag[f"{v}_strip"]
        i_grand = by_tag[f"{v}_invert"]
        baseline_minus_strip = base_grand - s_grand
        invert_minus_strip   = i_grand - s_grand
        # if symmetric: baseline_minus_strip == -invert_minus_strip (signal is real/mechanical)
        # if uncorrelated: invert_minus_strip ≈ 0 (signal is noise)
        sym_ratio = invert_minus_strip / -baseline_minus_strip if baseline_minus_strip != 0 else 0
        print(f"{v:>15s} | {s_grand:>11,} | {base_grand:>11,} | {i_grand:>11,} | {sym_ratio:>7.2f}")
    print("\nLEGEND:")
    print("  sym = (invert - strip) / -(baseline - strip)")
    print("  sym ≈ 1.0  → SYMMETRIC: signal fits directional drift (real OR sim mechanical)")
    print("  sym ≈ 0.0  → NOISE: invert ≈ strip; signal is uncorrelated random")
    print("  sym ≈ -1.0 → invert helps even more than baseline (rare; signal pointed wrong way)")


if __name__ == "__main__":
    main()
