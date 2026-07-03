"""
Cluster-aware variants on 514793.py.

Insight from Stage 6 EDA: option strikes are mechanically linked clusters.
When ANY trade fires on V4500/V5000/V5100/V5200..V6500, related strikes are
6-14× more likely to fire within ±10 ticks (1000 ts).

Each variant detects "cluster fire" (any TRADE_STRIKE option trade in last 10
ticks via traderData persistence) and modifies option behavior during the
cluster window.

Variants:
  V0 baseline:                                        no cluster awareness
  V1 cluster_undercut_1: in cluster window,           MARK22_UNDERCUT_TICKS = 1 (greedier; was 2 always)
  V2 cluster_undercut_3: in cluster window,           MARK22_UNDERCUT_TICKS = 3 (more conservative)
  V3 cluster_size_2x:    in cluster window,           OPTION_PASSIVE_SIZE × 2
  V4 cluster_take_aggro: in cluster window,           IV_THRESHOLD = 0.06 (was 0.12)
  V5 cluster_size_+take: V3 + V4 combined
  V6 cluster_window_5k:  same as V0 but window=5k ts (5×wider): tests window sensitivity
"""
import re, subprocess
from pathlib import Path

ROOT = Path("/Users/ashwinajai/Documents/IMC Prosperity 4")
BT   = ROOT / "imc-prosperity-4" / "backtester" / ".venv" / "bin" / "prosperity3bt"
DATA = ROOT / "imc-prosperity-4" / "data"
SRC  = (ROOT / "eda_round4_hydrogel" / "514793.py").read_text()
OUTDIR = ROOT / "grid_tmp_cluster"
OUTDIR.mkdir(exist_ok=True)

DAYS = ["4-1", "4-2", "4-3"]
DAY_TOTAL = re.compile(r"^Total profit:\s*(-?[\d,]+)\s*$", re.M)
def PROD(p): return re.compile(rf"^{p}:\s*(-?[\d,]+)\s*$", re.M)


# ── Cluster instrumentation: applied to ALL variants ─────────────────────
# Add cluster_until to traderData and detect cluster fires from market_trades.

CLUSTER_ADD_BLOCK_INSERT_BEFORE = "        m55_ema: float = td.get(\"m55_ema\", 0.0)"

CLUSTER_ADD_BLOCK = (
    "        # Cluster detection: any option-strike trade activates a window.\n"
    "        cluster_until: int = td.get(\"cluster_until\", 0)\n"
    "        cluster_window_ts: int = CLUSTER_WINDOW_TS\n"
    "        # Update cluster_until from this tick's market_trades on option strikes.\n"
    "        _option_strikes = [4000, 4500, 5000, 5100, 5200, 5300, 5400, 5500, 6000, 6500]\n"
    "        for _k in _option_strikes:\n"
    "            _sym = f\"VEV_{_k}\"\n"
    "            if (state.market_trades or {}).get(_sym):\n"
    "                cluster_until = state.timestamp + cluster_window_ts\n"
    "                break\n"
    "        cluster_active: bool = state.timestamp < cluster_until\n"
    "        td[\"cluster_until\"] = cluster_until\n"
    "        \n"
)


def add_cluster_constant(src, window=1000):
    return src.replace(
        "OPTION_PASSIVE_SIZE = 60",
        f"OPTION_PASSIVE_SIZE = 60\nCLUSTER_WINDOW_TS = {window}"
    )


def add_cluster_detect(src):
    return src.replace(CLUSTER_ADD_BLOCK_INSERT_BEFORE,
                       CLUSTER_ADD_BLOCK + CLUSTER_ADD_BLOCK_INSERT_BEFORE)


def add_cluster_pass_to_option(src):
    """Modify the _trade_option call site to pass cluster_active."""
    src = src.replace(
        "orders = self._trade_option(state, sym, K, S, T,\n"
        "                                        m01_was_active=m01_active_last.get(sym, False),\n"
        "                                        close_mode=option_close_mode)",
        "orders = self._trade_option(state, sym, K, S, T,\n"
        "                                        m01_was_active=m01_active_last.get(sym, False),\n"
        "                                        close_mode=option_close_mode,\n"
        "                                        cluster_active=cluster_active)"
    )
    src = src.replace(
        "    def _trade_option(\n"
        "        self,\n"
        "        state: TradingState,\n"
        "        sym: str,\n"
        "        K: int,\n"
        "        S: float,\n"
        "        T: float,\n"
        "        m01_was_active: bool = False,\n"
        "        close_mode: bool = False,\n"
        "    ) -> List[Order]:",
        "    def _trade_option(\n"
        "        self,\n"
        "        state: TradingState,\n"
        "        sym: str,\n"
        "        K: int,\n"
        "        S: float,\n"
        "        T: float,\n"
        "        m01_was_active: bool = False,\n"
        "        close_mode: bool = False,\n"
        "        cluster_active: bool = False,\n"
        "    ) -> List[Order]:"
    )
    return src


def make_baseline_with_detection(window=1000):
    """V0: instrument cluster detection but don't change behavior. Used as
    null-effect baseline to verify the instrumentation alone doesn't move PnL."""
    src = SRC
    src = add_cluster_constant(src, window)
    src = add_cluster_detect(src)
    src = add_cluster_pass_to_option(src)
    return src


# ── V1: undercut tighter during cluster ──────────────────────────────────
def v1_undercut_1(window=1000):
    src = make_baseline_with_detection(window)
    src = src.replace(
        "passive_ask = int(fair_passive) - MARK22_UNDERCUT_TICKS",
        "passive_ask = int(fair_passive) - (1 if cluster_active else MARK22_UNDERCUT_TICKS)"
    )
    return src


def v2_undercut_3(window=1000):
    src = make_baseline_with_detection(window)
    src = src.replace(
        "passive_ask = int(fair_passive) - MARK22_UNDERCUT_TICKS",
        "passive_ask = int(fair_passive) - (3 if cluster_active else MARK22_UNDERCUT_TICKS)"
    )
    return src


def v3_size_2x(window=1000):
    src = make_baseline_with_detection(window)
    src = src.replace(
        "passive_size = OPTION_PASSIVE_SIZE",
        "passive_size = OPTION_PASSIVE_SIZE * (2 if cluster_active else 1)"
    )
    return src


def v4_take_aggro(window=1000):
    src = make_baseline_with_detection(window)
    src = src.replace(
        "if buy_cap > 0 and buy_dev > IV_THRESHOLD:",
        "_iv_thr = (0.06 if cluster_active else IV_THRESHOLD)\n"
        "        if buy_cap > 0 and buy_dev > _iv_thr:"
    )
    src = src.replace(
        "if sell_cap > 0 and sell_dev > IV_THRESHOLD:",
        "if sell_cap > 0 and sell_dev > _iv_thr:"
    )
    return src


def v5_size_take_combined(window=1000):
    src = v3_size_2x(window)  # already has cluster instrumentation
    src = src.replace(
        "if buy_cap > 0 and buy_dev > IV_THRESHOLD:",
        "_iv_thr = (0.06 if cluster_active else IV_THRESHOLD)\n"
        "        if buy_cap > 0 and buy_dev > _iv_thr:"
    )
    src = src.replace(
        "if sell_cap > 0 and sell_dev > IV_THRESHOLD:",
        "if sell_cap > 0 and sell_dev > _iv_thr:"
    )
    return src


VARIANTS = [
    ("v0_baseline_no_inst",      lambda: SRC),
    ("v0_baseline_with_inst",    lambda: make_baseline_with_detection(1000)),
    ("v1_undercut_1",            lambda: v1_undercut_1(1000)),
    ("v2_undercut_3",            lambda: v2_undercut_3(1000)),
    ("v3_size_2x",               lambda: v3_size_2x(1000)),
    ("v4_take_aggro",            lambda: v4_take_aggro(1000)),
    ("v5_size_take_combined",    lambda: v5_size_take_combined(1000)),
    ("v6_window_5000",           lambda: make_baseline_with_detection(5000)),
]


def run(tag, fpath):
    cmd = [str(BT), str(fpath), *DAYS, "--data", str(DATA), "--no-out", "--no-progress"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout
    err = proc.stderr
    days = [int(x.replace(",", "")) for x in DAY_TOTAL.findall(out)]
    if len(days) > len(DAYS): days = days[:-1]
    if not days:
        print(f"  ERROR: no days parsed for {tag}")
        print(f"  stdout tail: {out[-500:]}")
        print(f"  stderr tail: {err[-500:]}")
    return tag, days


def main():
    for f in OUTDIR.glob("*.py"): f.unlink()
    paths = []
    for tag, t in VARIANTS:
        src = t()
        fp = OUTDIR / f"{tag}.py"
        fp.write_text(src)
        paths.append((tag, fp))
    results = []
    for tag, fp in paths:
        print(f"running {tag}...", flush=True)
        results.append(run(tag, fp))

    print(f"\n{'tag':>26} | {'d1':>9} {'d2':>9} {'d3':>9} | {'GRAND':>10}")
    print("-" * 72)
    base_grand = None
    for tag, days in results:
        if not days: continue
        grand = sum(days)
        if tag == "v0_baseline_no_inst": base_grand = grand
        delta = grand - base_grand if base_grand is not None else 0
        delta_str = f" ({delta:+,})" if tag != "v0_baseline_no_inst" else ""
        print(f"{tag:>26s} | " + " ".join(f"{x:>9,}" for x in days)
              + f" | {grand:>10,}{delta_str}")


if __name__ == "__main__":
    main()
