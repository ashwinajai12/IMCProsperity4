import ast
import csv
from pathlib import Path

from r5_experiment import BASE, run_src


SCAN = Path(__file__).resolve().parent / "leadlag_scan_candidates.csv"


def parse_current_takes(src: str):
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
    start, end, _ = parse_current_takes(src)
    return src[:start] + render_takes(takes) + src[end:]


def load_candidates(limit=30):
    rows = []
    with SCAN.open() as f:
        for row in csv.DictReader(f):
            if row["current"] == "True":
                continue
            if row["cross_family"] != "True":
                continue
            if int(row["pos_days"]) != 3:
                continue
            if float(row["min_day"]) <= 0:
                continue
            rows.append(row)
    rows.sort(key=lambda r: (float(r["score"]), float(r["total"])), reverse=True)
    return rows[:limit]


def as_take(row):
    return (
        row["leader"],
        row["follower"],
        int(row["horizon"]),
        int(row["eff_sign"]),
        float(row["mean"]),
    )


def label(row):
    return f"{row['leader']}->{row['follower']}_h{row['horizon']}_s{int(row['eff_sign']):+d}"


def main():
    src = BASE.read_text()
    _, _, base_takes = parse_current_takes(src)
    base = run_src(src, "base")
    baseline = base["total"]
    print(f"{'base':<76} {baseline:>10,} days={base['by_day']}")

    candidates = load_candidates()
    scored = []
    for row in candidates:
        take = as_take(row)
        variant = patch_takes(src, base_takes + [take])
        r = run_src(variant, label(row), timeout=240)
        delta = r["total"] - baseline
        scored.append((delta, r, row, [take]))
        print(f"{label(row):<76} {r['total']:>10,} delta={delta:+,} days={r['by_day']}", flush=True)

    print("\nIndividual positives:")
    positives = [x for x in scored if x[0] > 0]
    for delta, r, row, _ in sorted(positives, reverse=True, key=lambda x: x[0]):
        print(f"{label(row):<76} delta={delta:+,} total={r['total']:,}")

    selected = []
    current_src = src
    current_takes = list(base_takes)
    current_total = baseline
    for _, _, row, _ in sorted(scored, reverse=True, key=lambda x: x[0]):
        take = as_take(row)
        trial_takes = current_takes + [take]
        r = run_src(patch_takes(src, trial_takes), "greedy_" + label(row), timeout=240)
        delta = r["total"] - current_total
        if delta > 0:
            selected.append((row, delta, r))
            current_takes = trial_takes
            current_total = r["total"]
            current_src = patch_takes(src, current_takes)
            print(f"GREEDY add {label(row):<60} new_total={current_total:,} step={delta:+,}")

    print("\nGreedy selected:")
    for row, delta, r in selected:
        print(f"{label(row):<76} step={delta:+,} total={r['total']:,}")
    print(f"greedy_total={current_total:,} delta={current_total - baseline:+,}")


if __name__ == "__main__":
    main()
