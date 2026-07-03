from pathlib import Path

from r5_experiment import run_src


OLD = '''            if timeout_active:
                if current_position > 0:
                    max_buy_qty = 0
                    my_ask = best_bid       # cross the dealer's bid → instant fill
                else:
                    max_sell_qty = 0
                    my_bid = best_ask       # cross the dealer's ask → instant fill
'''

NEW = '''            if timeout_active:
                if current_position > 0:
                    max_buy_qty = 0
                    max_sell_qty = -current_position
                    my_ask = best_bid       # cross the dealer's bid → instant flatten
                else:
                    max_buy_qty = -current_position
                    max_sell_qty = 0
                    my_bid = best_ask       # cross the dealer's ask → instant flatten
'''


def main():
    src = Path("galaxy_trader_v3.py").read_text()
    if OLD not in src:
        raise SystemExit("timeout block not found")
    base = run_src(src, "current")
    variant = run_src(src.replace(OLD, NEW), "timeout_flatten_only")
    for r in (base, variant):
        print(f"{r['label']:<22} {r['total']:>10,} days={r['by_day']}")
        for product in ("GALAXY_SOUNDS_BLACK_HOLES", "GALAXY_SOUNDS_DARK_MATTER", "ROBOT_LAUNDRY"):
            print(f"  {product:<32} {r['products'].get(product, 0):>8,}")


if __name__ == "__main__":
    main()
