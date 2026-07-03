#!/bin/bash
cd "/Users/ashwinajai/Documents/IMC Prosperity 4"
source imc-prosperity-4/backtester/.venv/bin/activate

run() {
    OUT=$(prosperity3bt 493709_follow.py 4 --data imc-prosperity-4/data --no-out --no-progress 2>&1)
    HG=$(echo "$OUT" | grep "^HYDROGEL_PACK:" | awk -F: '{gsub(/,/,"",$2); s+=$2} END {printf "%d",s}')
    VEF=$(echo "$OUT" | grep "^VELVETFRUIT_EXTRACT:" | awk -F: '{gsub(/,/,"",$2); s+=$2} END {printf "%d",s}')
    V40=$(echo "$OUT" | grep "^VEV_4000:" | awk -F: '{gsub(/,/,"",$2); s+=$2} END {printf "%d",s}')
    TOTAL=$(echo "$OUT" | grep "^Total profit:" | tail -1 | awk -F: '{gsub(/[, ]/,"",$2); print $2}')
    echo "  $1  HG=${HG}  VEF=${VEF}  V40=${V40}  Total=${TOTAL}"
}

echo "baseline (combo, full strategy):  Total=356,489"
echo "default follow (scale=1.0, max=50, reset_on_day):  Total=-136,117"
echo

echo "=== Sweep TARGET SCALE (max_aggro=50) ==="
for SCALE in 0.1 0.3 0.5 0.7 1.0 2.0; do
    sed -i '' "s/^HG_SCALE  = .*/HG_SCALE  = ${SCALE}/" 493709_follow.py
    sed -i '' "s/^VEF_SCALE = .*/VEF_SCALE = ${SCALE}/" 493709_follow.py
    sed -i '' "s/^V40_SCALE = .*/V40_SCALE = ${SCALE}/" 493709_follow.py
    run "scale=${SCALE}"
done

echo
echo "=== Sweep MAX_AGGRO_SIZE (scale=1.0) ==="
sed -i '' "s/^HG_SCALE  = .*/HG_SCALE  = 1.0/" 493709_follow.py
sed -i '' "s/^VEF_SCALE = .*/VEF_SCALE = 1.0/" 493709_follow.py
sed -i '' "s/^V40_SCALE = .*/V40_SCALE = 1.0/" 493709_follow.py
for SIZE in 5 10 25 50 100; do
    sed -i '' "s/^MAX_AGGRO_SIZE = .*/MAX_AGGRO_SIZE = ${SIZE}/" 493709_follow.py
    run "max=${SIZE}"
done

echo
echo "=== RESET_ON_DAY=False ==="
sed -i '' "s/^MAX_AGGRO_SIZE = .*/MAX_AGGRO_SIZE = 50/" 493709_follow.py
sed -i '' "s/^RESET_ON_DAY = True/RESET_ON_DAY = False/" 493709_follow.py
run "no-reset"

echo
echo "=== Per-product (only follow ONE at a time) ==="
sed -i '' "s/^RESET_ON_DAY = False/RESET_ON_DAY = True/" 493709_follow.py
sed -i '' "s/^HG_SCALE  = .*/HG_SCALE  = 0/" 493709_follow.py
sed -i '' "s/^VEF_SCALE = .*/VEF_SCALE = 0/" 493709_follow.py
sed -i '' "s/^V40_SCALE = .*/V40_SCALE = 1.0/" 493709_follow.py
run "only V40"
sed -i '' "s/^V40_SCALE = .*/V40_SCALE = 0/" 493709_follow.py
sed -i '' "s/^VEF_SCALE = .*/VEF_SCALE = 1.0/" 493709_follow.py
run "only VEF"
sed -i '' "s/^VEF_SCALE = .*/VEF_SCALE = 0/" 493709_follow.py
sed -i '' "s/^HG_SCALE  = .*/HG_SCALE  = 1.0/" 493709_follow.py
run "only HG"

echo
echo "=== Reset ==="
sed -i '' "s/^HG_SCALE  = .*/HG_SCALE  = 1.0/" 493709_follow.py
sed -i '' "s/^VEF_SCALE = .*/VEF_SCALE = 1.0/" 493709_follow.py
sed -i '' "s/^V40_SCALE = .*/V40_SCALE = 1.0/" 493709_follow.py
echo "  defaults restored"
