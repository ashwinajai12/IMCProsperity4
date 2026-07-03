from r5_experiment import BASE, run_src


def main():
    base = BASE.read_text()
    variants = [("baseline", base)]
    for clip in [1, 2, 3, 5, 7]:
        variants.append((f"default_clip{clip}", base.replace(
            '''        DEFAULT_MM = {
            "SKEW_FACTOR": 0.0,
            "MIN_DEALER_SPREAD": 0,
            "MAX_DEALER_SPREAD": 999,
            "PIN_TIMEOUT_TICKS": 999,
        }''',
            f'''        DEFAULT_MM = {{
            "SKEW_FACTOR": 0.0,
            "MIN_DEALER_SPREAD": 0,
            "MAX_DEALER_SPREAD": 999,
            "PIN_TIMEOUT_TICKS": 999,
            "CLIP_SIZE": {clip},
        }}'''
        )))
    for clip in [3, 5, 7, 10]:
        variants.append((f"all_existing_clip2_to_{clip}", base.replace('"CLIP_SIZE": 2,', f'"CLIP_SIZE": {clip},')))

    results = []
    for label, src in variants:
        r = run_src(src, label)
        results.append(r)
        print(f"{label:<28} {r['total']:>10,} days={r['by_day']}", flush=True)
    print("\nSorted:")
    b = results[0]["total"]
    for r in sorted(results, key=lambda x: x["total"], reverse=True):
        print(f"{r['label']:<28} {r['total']:>10,} delta={r['total']-b:+,}")


if __name__ == "__main__":
    main()
