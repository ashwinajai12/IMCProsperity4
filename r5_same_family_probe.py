import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from r5_experiment import BASE, run_src
from r5_param_sweep_new import parse_takes, patch_const, patch_takes, take_label


SCAN = Path(__file__).resolve().parent / "leadlag_scan_candidates.csv"


def load_candidates(limit=40):
    src = BASE.read_text()
    _, _, current = parse_takes(src)
    current_keys = {(a, b, h, s) for a, b, h, s, _ in current}
    rows = []
    with SCAN.open() as f:
        for row in csv.DictReader(f):
            key = (row["leader"], row["follower"], int(row["horizon"]), int(row["eff_sign"]))
            if key in current_keys:
                continue
            if row["cross_family"] == "True":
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


def run_one(args):
    label, src = args
    try:
        r = run_src(src, label, timeout=260)
        return label, r["total"], r["by_day"], None
    except Exception as exc:
        return label, None, {}, repr(exc)


def main():
    src = BASE.read_text()
    _, _, base_takes = parse_takes(src)
    base = run_src(src, "base", timeout=260)
    baseline = base["total"]
    print(f"base {baseline:,} days={base['by_day']}")

    variants = []
    variants.append(("eod_1000000_no_flatten", patch_const(src, "EOD_BT_TS", 1_000_000)))
    variants.append(("leadlag_size_2", patch_const(src, "LEADLAG_SIZE", 2)))
    variants.append(("leadlag_z_2p1", patch_const(src, "LEADLAG_Z_ENTRY", 2.1)))
    variants.append(("leadlag_z_1p9", patch_const(src, "LEADLAG_Z_ENTRY", 1.9)))

    for row in load_candidates():
        take = as_take(row)
        variants.append(("add_same_" + take_label(take), patch_takes(src, base_takes + [take])))

    results = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(run_one, item) for item in variants]
        for future in as_completed(futures):
            label, total, days, err = future.result()
            if err:
                print(f"{label:<72} ERROR {err}", flush=True)
                continue
            delta = total - baseline
            results.append((total, delta, label, days))
            print(f"{label:<72} {total:>10,} delta={delta:+,} days={days}", flush=True)

    print("\nTop:")
    for total, delta, label, days in sorted(results, reverse=True)[:20]:
        print(f"{label:<72} {total:>10,} delta={delta:+,} days={days}")


if __name__ == "__main__":
    main()
