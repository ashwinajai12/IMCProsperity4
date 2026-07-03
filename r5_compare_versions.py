from pathlib import Path

from r5_experiment import run_src


FILES = [
    "galaxy_trader_v1.py",
    "galaxy_trader_v2.py",
    "galaxy_trader_v3.py",
    "galaxy_trader_v4.py",
    "snackpack_basket_mr.py",
    "snackpack_basket_mr_v2.py",
    "pebbles_submission.py",
]


def main():
    for path in FILES:
        p = Path(path)
        if not p.exists():
            continue
        r = run_src(p.read_text(), path)
        print(f"{path:<28} {str(r['total']):>12} days={r['by_day']} rc={r['returncode']}", flush=True)


if __name__ == "__main__":
    main()
