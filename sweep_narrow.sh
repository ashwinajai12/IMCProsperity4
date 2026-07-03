#!/bin/bash
cd "/Users/ashwinajai/Documents/IMC Prosperity 4"
source imc-prosperity-4/backtester/.venv/bin/activate

# Variant A: suppress passive size, no fair bias
echo "=== Variant A: suppress passive size only (bias=0) ==="
sed -i '' 's/^ENABLE_NARROW_SPREAD_LOGIC.*/ENABLE_NARROW_SPREAD_LOGIC       = True/' 395824_obiopt.py
sed -i '' 's/^HYDROGEL_NARROW_FAIR_BIAS.*/HYDROGEL_NARROW_FAIR_BIAS        = 0.0/' 395824_obiopt.py

for SIZE in 0 5 10 15 20 30; do
    sed -i '' "s/^HYDROGEL_NARROW_PASSIVE_SIZE.*/HYDROGEL_NARROW_PASSIVE_SIZE     = $SIZE/" 395824_obiopt.py
    TOTAL=$(prosperity3bt 395824_obiopt.py 3 --data imc-prosperity-4/data --no-out --no-progress 2>&1 | grep "^Total profit:" | tail -1)
    echo "  size=$SIZE  $TOTAL"
done

echo
echo "=== Variant B: fair bias only (size=30, no suppression) ==="
sed -i '' 's/^HYDROGEL_NARROW_PASSIVE_SIZE.*/HYDROGEL_NARROW_PASSIVE_SIZE     = 30/' 395824_obiopt.py
for BIAS in 0.0 0.3 0.5 1.0 2.0 3.0; do
    sed -i '' "s/^HYDROGEL_NARROW_FAIR_BIAS.*/HYDROGEL_NARROW_FAIR_BIAS        = $BIAS/" 395824_obiopt.py
    TOTAL=$(prosperity3bt 395824_obiopt.py 3 --data imc-prosperity-4/data --no-out --no-progress 2>&1 | grep "^Total profit:" | tail -1)
    echo "  bias=$BIAS  $TOTAL"
done

echo
echo "=== Reset to baseline ==="
sed -i '' 's/^ENABLE_NARROW_SPREAD_LOGIC.*/ENABLE_NARROW_SPREAD_LOGIC       = False/' 395824_obiopt.py
sed -i '' 's/^HYDROGEL_NARROW_PASSIVE_SIZE.*/HYDROGEL_NARROW_PASSIVE_SIZE     = 30/' 395824_obiopt.py
sed -i '' 's/^HYDROGEL_NARROW_FAIR_BIAS.*/HYDROGEL_NARROW_FAIR_BIAS        = 0.0/' 395824_obiopt.py
TOTAL=$(prosperity3bt 395824_obiopt.py 3 --data imc-prosperity-4/data --no-out --no-progress 2>&1 | grep "^Total profit:" | tail -1)
echo "  baseline  $TOTAL"
