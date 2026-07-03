import ast
import csv
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from r5_experiment import BASE, run_src


OUT = Path(__file__).resolve().parent / "r5_param_sweep_new_results.csv"
SCAN = Path(__file__).resolve().parent / "leadlag_scan_candidates.csv"


def parse_takes(src: str):
    start = src.index("LEADLAG_TAKES:")
    assign = src.index("=", start)
    list_start = src.index("[", assign)
    end = src.index("\nENABLE_LEADLAG_TAKE", list_start)
    return start, end, ast.literal_eval(src[list_start:end])


def render_takes(takes):
    lines = ["LEADLAG_TAKES: list[tuple[str, str, int, int, float]] = ["]
    for leader, follower, horizon, sign, note in takes:
        lines.append(f'    ("{leader}", "{follower}", {horizon}, {sign:+d}, {float(note):.1f}),')
    lines.append("]")
    return "\n".join(lines)


def patch_takes(src: str, takes) -> str:
    start, end, _ = parse_takes(src)
    return src[:start] + render_takes(takes) + src[end:]


def patch_const(src: str, name: str, value) -> str:
    if isinstance(value, bool):
        rendered = "True" if value else "False"
    elif isinstance(value, float):
        rendered = repr(value)
    else:
        rendered = str(value)
    return re.sub(rf"^{name}\s*=\s*[-+0-9_.A-Za-z]+", f"{name} = {rendered}", src, count=1, flags=re.M)


def patch_dropped(src: str, products: set[str]) -> str:
    lines = ["DROPPED_PRODUCTS: set[str] = {"]
    for product in sorted(products):
        lines.append(f'    "{product}",')
    lines.append("}")
    start = src.index("DROPPED_PRODUCTS: set[str] = {")
    end = src.index("\n\nTOXICITY_FILTERS", start)
    return src[:start] + "\n".join(lines) + src[end:]


def load_scan_candidates(limit=80):
    if not SCAN.exists():
        return []
    rows = []
    with SCAN.open() as f:
        for row in csv.DictReader(f):
            if row["cross_family"] != "True":
                continue
            if int(row["pos_days"]) != 3:
                continue
            if float(row["min_day"]) <= 0:
                continue
            rows.append(row)
    rows.sort(key=lambda r: (float(r["score"]), float(r["total"])), reverse=True)
    return rows[:limit]


def take_from_row(row):
    return (
        row["leader"],
        row["follower"],
        int(row["horizon"]),
        int(row["eff_sign"]),
        float(row["mean"]),
    )


def take_label(take):
    leader, follower, horizon, sign, _ = take
    return f"{leader}->{follower}_h{horizon}_s{sign:+d}"


def run_variant(item):
    label, src = item
    result = run_src(src, label, timeout=260)
    return {
        "label": label,
        "total": result["total"],
        "d2": result["by_day"].get(2),
        "d3": result["by_day"].get(3),
        "d4": result["by_day"].get(4),
        "returncode": result["returncode"],
    }


def main():
    base_src = BASE.read_text()
    _, _, base_takes = parse_takes(base_src)
    base_result = run_src(base_src, "base", timeout=260)
    baseline = base_result["total"]
    print(f"base {baseline:,} days={base_result['by_day']}", flush=True)

    variants = {}

    def add(label, src):
        if label not in variants:
            variants[label] = src

    # Lead-lag take removals: the quickest way to prune overfit.
    for i, take in enumerate(base_takes):
        add(f"remove_take_{i:02d}_{take_label(take)}", patch_takes(base_src, base_takes[:i] + base_takes[i + 1:]))

    # Remove groups: old seed takes vs newly discovered takes.
    add("remove_original_3_takes", patch_takes(base_src, base_takes[3:]))
    add("only_original_3_takes", patch_takes(base_src, base_takes[:3]))
    add("disable_all_leadlag", patch_const(base_src, "ENABLE_LEADLAG_TAKE", False))

    # Global lead-lag parameters.
    for lookback in [20, 30, 40, 50, 60, 75, 100]:
        add(f"ll_lookback_{lookback}", patch_const(base_src, "LEADLAG_LOOKBACK", lookback))
    for z in [1.4, 1.6, 1.8, 2.0, 2.2, 2.4, 2.8, 3.2]:
        add(f"ll_z_{z:g}", patch_const(base_src, "LEADLAG_Z_ENTRY", z))
    for alpha in [0.005, 0.01, 0.02, 0.05, 0.10]:
        add(f"ll_alpha_{alpha:g}", patch_const(base_src, "LEADLAG_VAR_ALPHA", alpha))
    for size in [1, 2]:
        add(f"ll_size_{size}", patch_const(base_src, "LEADLAG_SIZE", size))

    # Small grid around the current event detector.
    for lookback in [30, 40, 50, 60, 75]:
        for z in [1.6, 1.8, 2.0, 2.2, 2.4]:
            src = patch_const(base_src, "LEADLAG_LOOKBACK", lookback)
            src = patch_const(src, "LEADLAG_Z_ENTRY", z)
            add(f"ll_grid_lb{lookback}_z{z:g}", src)

    # EOD flatten timing.
    for eod in [900_000, 925_000, 950_000, 970_000, 980_000, 990_000, 999_900]:
        add(f"eod_bt_{eod}", patch_const(base_src, "EOD_BT_TS", eod))

    # Product drop toggles.
    current_drops = {"PANEL_4X4", "MICROCHIP_TRIANGLE"}
    drop_candidates = [
        "GALAXY_SOUNDS_SOLAR_WINDS",
        "MICROCHIP_RECTANGLE",
        "MICROCHIP_SQUARE",
        "OXYGEN_SHAKE_MINT",
        "ROBOT_MOPPING",
        "ROBOT_VACUUMING",
        "TRANSLATOR_SPACE_GRAY",
        "UV_VISOR_MAGENTA",
    ]
    for product in drop_candidates:
        add(f"drop_{product}", patch_dropped(base_src, current_drops | {product}))
    for product in sorted(current_drops):
        add(f"undrop_{product}", patch_dropped(base_src, current_drops - {product}))

    # Additional candidates from the current scan, beyond those already present.
    base_take_keys = {(a, b, h, s) for a, b, h, s, _ in base_takes}
    for row in load_scan_candidates(limit=80):
        take = take_from_row(row)
        key = (take[0], take[1], take[2], take[3])
        if key in base_take_keys:
            continue
        add(f"add_take_{take_label(take)}", patch_takes(base_src, base_takes + [take]))

    items = sorted(variants.items())
    print(f"running {len(items)} variants", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(run_variant, item): item[0] for item in items}
        for future in as_completed(futures):
            row = future.result()
            row["delta"] = row["total"] - baseline if row["total"] is not None else None
            results.append(row)
            print(
                f"{row['label']:<72} {row['total']:>10,} "
                f"delta={row['delta']:+,} days=({row['d2']},{row['d3']},{row['d4']})",
                flush=True,
            )

    results.sort(key=lambda r: r["total"] if r["total"] is not None else -10**18, reverse=True)
    with OUT.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["label", "total", "delta", "d2", "d3", "d4", "returncode"])
        writer.writeheader()
        writer.writerows(results)

    print("\nTop variants:")
    for row in results[:25]:
        print(
            f"{row['label']:<72} {row['total']:>10,} "
            f"delta={row['delta']:+,} days=({row['d2']},{row['d3']},{row['d4']})"
        )
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
