import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "galaxy_trader_v3.py"
BACKTESTER = ROOT / "imc-prosperity-4/backtester/.venv/bin/prosperity3bt"
DATA = ROOT / "imc-prosperity-4/data"

PRODUCT_RE = re.compile(r"^([A-Z0-9_]+):\s*(-?[\d,]+)$", re.M)
DAY_RE = re.compile(r"^Round 5 day (\d+):\s*(-?[\d,]+)$", re.M)
TOTAL_RE = re.compile(r"^Total profit:\s*(-?[\d,]+)$", re.M)


def _num(s: str) -> int:
    return int(s.replace(",", ""))


def run_src(src: str, label: str = "variant", timeout: int = 180):
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, dir="/tmp") as f:
        f.write(src)
        path = f.name
    env = {**os.environ, "PYTHONPATH": str(ROOT / "imc-prosperity-4/backtester/prosperity3bt")}
    try:
        res = subprocess.run(
            [str(BACKTESTER), path, "5", "--data", str(DATA), "--no-out", "--no-progress"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            env=env,
            timeout=timeout,
        )
    finally:
        os.unlink(path)
    out = res.stdout + res.stderr
    totals = TOTAL_RE.findall(out)
    final_total = _num(totals[-1]) if totals else None
    by_day = {int(d): _num(v) for d, v in DAY_RE.findall(out)}
    product_totals = {}
    for product, value in PRODUCT_RE.findall(out):
        product_totals[product] = product_totals.get(product, 0) + _num(value)
    return {
        "label": label,
        "total": final_total,
        "by_day": by_day,
        "products": product_totals,
        "out": out,
        "returncode": res.returncode,
    }


def patch_default_products(src: str, products: list[str]) -> str:
    start = src.index("        DEFAULT_PRODUCTS = [")
    end = src.index("        for prod in DEFAULT_PRODUCTS:", start)
    lines = ["        DEFAULT_PRODUCTS = ["]
    for p in products:
        lines.append(f'            "{p}",')
    lines.append("        ]\n")
    return src[:start] + "\n".join(lines) + src[end:]


def main():
    src = BASE.read_text()
    r = run_src(src, "baseline")
    print(f"{r['label']}: {r['total']:,}  days={r['by_day']}")
    print("\nProduct totals:")
    for product, pnl in sorted(r["products"].items(), key=lambda kv: kv[1]):
        print(f"{product:<34} {pnl:>9,}")


if __name__ == "__main__":
    main()
