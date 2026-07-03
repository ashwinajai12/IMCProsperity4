import argparse
from r5_experiment import BASE, run_src


def product_only_src(product: str, cfg: dict) -> str:
    src = BASE.read_text()
    # Keep product-only sweeps independent from PEBBLES helper orders.
    src = src.replace("        self._mm_pebbles(state, result)\n", "        # product-only sweep: PEBBLES disabled\n")
    cfg_text = repr(cfg)
    anchor = "        self.TARGET_PRODUCTS = list(self.PARAMS.keys())"
    repl = (
        f'        self.PARAMS["{product}"] = {cfg_text}\n'
        f'        self.TARGET_PRODUCTS = ["{product}"]'
    )
    return src.replace(anchor, repl)


def configs():
    base = {"SKEW_FACTOR": 0.0, "MIN_DEALER_SPREAD": 0, "MAX_DEALER_SPREAD": 999, "PIN_TIMEOUT_TICKS": 999}
    out = [("dyn", dict(base))]
    for sk in [0.1, 0.25, 0.5, -0.1, -0.25]:
        c = dict(base); c["SKEW_FACTOR"] = sk
        out.append((f"dyn_sk{sk}", c))
    for clip in [2, 5]:
        c = dict(base); c["CLIP_SIZE"] = clip
        out.append((f"dyn_clip{clip}", c))
    for pad in [1, 2, 3]:
        c = dict(base); c["PADDING"] = pad
        out.append((f"dyn_pad{pad}", c))
    for sw in [8.0, 10.0, 12.0, 14.0, 16.0]:
        c = dict(base); c["SPREAD_WIDTH"] = sw
        out.append((f"static_sw{sw:g}", c))
        c = dict(base); c["SPREAD_WIDTH"] = sw; c["SKEW_FACTOR"] = 0.25
        out.append((f"static_sw{sw:g}_sk25", c))
    for slow in [20, 40, 100]:
        for thr in [15, 30, 45]:
            c = dict(base)
            c.update({"TREND_MA_FAST": 10, "TREND_MA_SLOW": slow, "TREND_THRESHOLD": thr, "CLIP_SIZE": 5})
            out.append((f"trend_s{slow}_t{thr}_clip5", c))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("products", nargs="+")
    ap.add_argument("--top", type=int, default=8)
    args = ap.parse_args()

    for product in args.products:
        print(f"\n=== {product} ===", flush=True)
        results = []
        for label, cfg in configs():
            r = run_src(product_only_src(product, cfg), f"{product}:{label}")
            pnl = r["products"].get(product, 0)
            results.append((pnl, label, cfg, r["by_day"]))
            print(f"{label:<24} {pnl:>9,} days={r['by_day']}", flush=True)
        print(f"\nTop {args.top} for {product}:")
        for pnl, label, cfg, days in sorted(results, reverse=True)[:args.top]:
            print(f"  {pnl:>9,}  {label:<24} days={days} cfg={cfg}")


if __name__ == "__main__":
    main()
