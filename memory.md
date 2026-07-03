 ---
  name: IMC Prosperity 4 trading strategy notes
  description: Key validated findings from backtesting on
  ASH_COATED_OSMIUM and INTARIAN_PEPPER_ROOT
  type: project
  originSessionId: 55a5cd23-a2c3-4494-93dc-8f2320764769
  ---
  Working files: `122617.py`, `ashwin_trader1.py`. Live PnL best:
  ~10.2k.

  **Products:**
  - ASH_COATED_OSMIUM: mean-reversion around fair=10,000,
  market-making with aggressive takes + passive ladder
  - INTARIAN_PEPPER_ROOT: strong linear uptrend (~10,000→13,000
  over 3 days), strategy is hold max long always

  **Validated: aggressive take deadband (ASH_COATED_OSMIUM)**
  ±2 beat ±1 by ~$17. ±3+ showed no further gain. Current live
  version uses `ask < fair` (zero buffer) combined with ladder
  constrained to positive-edge-only levels — that formulation works
   too.

  **Validated: ladder inside offset (ASH_COATED_OSMIUM)**
  `+1/-1` (`best_mkt_bid + 1` / `best_mkt_ask - 1`) beats `+2/-2`
  by ~$300 (10.2k → 9.9k when tried).

  **Why:** On ASH, strategy is queue-priority-constrained, not
  edge-constrained. Moving 1 tick closer to fair reduced fill rate
  more than it added edge per fill. Log analysis confirmed big PnL
  jumps happen on thin books where top-of-queue position matters
  most.

  **How to apply:** Keep ladder at `+1/-1`. Don't chase
  edge-per-fill at the cost of queue priority on this product.

  **Validated: top-level concentration (ASH_COATED_OSMIUM)**
  60% (`cap * 6 // 10`) beats 70% by ~$30. Reverted.

  **Validated: ladder depth (ASH_COATED_OSMIUM)**
  4 levels beats 3 levels by ~$700 (10.2k → 9.5k when tried).
  Initial hypothesis (deeper levels are dead weight) was wrong —
  they act as a safety net during thin-book walk-throughs and catch
   opportunistic fills that drive big PnL jumps.

  **How to apply:** Keep ladder at 4 levels. Pattern: single-lever
  changes away from current config (offset ±1, concentration 60%, 4
   levels) consistently hurt — ladder mechanics are at a local
  optimum.

  **Validated: skew multiplier (ASH_COATED_OSMIUM)**
  - 0.008: -$7 (negligible)
  - 0.012: baseline best (10.2k) ✓
  - 0.018: -$275

  0.012 is confirmed optimum. Asymmetry: over-correcting (0.018)
  hurts far more than under-correcting (0.008). Keep at 0.012.

  **Validated: INTARIAN_PEPPER_ROOT entry — fully aggressive is
  optimal**
  Tested 40/40 core+tail. PnL dropped $1.1k (10.2k → 9.12k). Log
  confirmed ~zero organic sell flow — passive tail filled only ~5
  units in 30,000 timestamps. Position stuck at 40, earning 4/step
  instead of 8/step. Entry savings (~$248) erased by t=8000, fell
  behind rest of day. Do not revisit passive entry on this product.

  **Log-derived insights (day 0):**
  - ASH aggressive takes almost never fire (asks consistently
  10008-10013, rarely dip below 10000). Entire ASH PnL is passive
  ladder.
  - INTARIAN entry cost ~$545 (crossing spread to go max long),
  recovered by t=7700, then earns clean +8/step (80 units × 0.1
  tick/step). No organic sell flow — passive entry is a dead end.
  - Big ASH PnL jumps (+50 to +100 in one tick) happen when book is
   thin/one-sided — someone walks through resting bids.

  **Testing methodology caveat:** User has tuned 5+ hyperparameters
   (aggressive edge, skew, ladder offset, concentration %, ladder
  depth) on limited data. Overfitting risk is real. When suggesting
   parameter changes, recommend one-at-a-time testing and
  sensitivity checks (±10-20%) before committing.

  This is your detailed trading strategy memory from IMC Prosperity
   4 — includes validated findings for both products and
  backtesting results showing your best PnL of ~10.2k.

❯ can you update this after my monte carlo finishes                

⏺ I can help update your memory file once the monte carlo finishes!
   To do that, I need a bit more info:

  1. What results should I add? (e.g., new validated parameters,
  backtest findings, PnL updates?)
  2. How will I know when it's done? Should I:
    - Wait for you to tell me in chat when it finishes?
    - Monitor a specific file or log for completion?
    - Watch for a file to appear in a particular location?

  Let me know and I'll grab the results and update your memory
  file.

※ recap: You're tracking IMC Prosperity 4 trading strategy findings
   in memory. Next: run your monte carlo and let me know when it
  finishes so I can update the memory file with results. (disable
  recaps in /config)

❯ show me my memory.md                                             

⏺ Here's your memory index:

  # Memory Index

  - [project_imc_prosperity.md](project_imc_prosperity.md) — IMC
  Prosperity 4 trading competition context and strategy notes

  And here's the full project memory:

  ---
  name: IMC Prosperity 4 trading strategy notes
  description: Key validated findings from backtesting on
  ASH_COATED_OSMIUM and INTARIAN_PEPPER_ROOT
  type: project
  originSessionId: 55a5cd23-a2c3-4494-93dc-8f2320764769
  ---
  Working files: `122617.py`, `ashwin_trader1.py`. Live PnL best:
  ~10.2k.

  **Products:**
  - ASH_COATED_OSMIUM: mean-reversion around fair=10,000,
  market-making with aggressive takes + passive ladder
  - INTARIAN_PEPPER_ROOT: strong linear uptrend (~10,000→13,000
  over 3 days), strategy is hold max long always

  **Validated: aggressive take deadband (ASH_COATED_OSMIUM)**
  ±2 beat ±1 by ~$17. ±3+ showed no further gain. Current live
  version uses `ask < fair` (zero buffer) combined with ladder
  constrained to positive-edge-only levels — that formulation works
   too.

  **Validated: ladder inside offset (ASH_COATED_OSMIUM)**
  `+1/-1` (`best_mkt_bid + 1` / `best_mkt_ask - 1`) beats `+2/-2`
  by ~$300 (10.2k → 9.9k when tried).

  **Why:** On ASH, strategy is queue-priority-constrained, not
  edge-constrained. Moving 1 tick closer to fair reduced fill rate
  more than it added edge per fill. Log analysis confirmed big PnL
  jumps happen on thin books where top-of-queue position matters
  most.

  **How to apply:** Keep ladder at `+1/-1`. Don't chase            
  edge-per-fill at the cost of queue priority on this product.
                                                                   
  **Validated: top-level concentration (ASH_COATED_OSMIUM)**       
  60% (`cap * 6 // 10`) beats 70% by ~$30. Reverted.
                                                                   
  **Validated: ladder depth (ASH_COATED_OSMIUM)**                  
  4 levels beats 3 levels by ~$700 (10.2k → 9.5k when tried).      
  Initial hypothesis (deeper levels are dead weight) was wrong —   
  they act as a safety net during thin-book walk-throughs and catch
   opportunistic fills that drive big PnL jumps.                   
                                                            
  **How to apply:** Keep ladder at 4 levels. Pattern: single-lever 
  changes away from current config (offset ±1, concentration 60%, 4
   levels) consistently hurt — ladder mechanics are at a local     
  optimum.                                                  

  **Validated: skew multiplier (ASH_COATED_OSMIUM)**
  - 0.008: -$7 (negligible)
  - 0.012: baseline best (10.2k) ✓                                 
  - 0.018: -$275
                                                                   
  0.012 is confirmed optimum. Asymmetry: over-correcting (0.018)   
  hurts far more than under-correcting (0.008). Keep at 0.012.
                                                                   
  **Validated: INTARIAN_PEPPER_ROOT entry — fully aggressive is 
  optimal**
  Tested 40/40 core+tail. PnL dropped $1.1k (10.2k → 9.12k). Log
  confirmed ~zero organic sell flow — passive tail filled only ~5  
  units in 30,000 timestamps. Position stuck at 40, earning 4/step
  instead of 8/step. Entry savings (~$248) erased by t=8000, fell  
  behind rest of day. Do not revisit passive entry on this product.

  **Log-derived insights (day 0):**
  - ASH aggressive takes almost never fire (asks consistently
  10008-10013, rarely dip below 10000). Entire ASH PnL is passive  
  ladder.
  - INTARIAN entry cost ~$545 (crossing spread to go max long),    
  recovered by t=7700, then earns clean +8/step (80 units × 0.1    
  tick/step). No organic sell flow — passive entry is a dead end.
  - Big ASH PnL jumps (+50 to +100 in one tick) happen when book is
   thin/one-sided — someone walks through resting bids.     

  **Testing methodology caveat:** User has tuned 5+ hyperparameters
   (aggressive edge, skew, ladder offset, concentration %, ladder
  depth) on limited data. Overfitting risk is real. When suggesting
   parameter changes, recommend one-at-a-time testing and   
  sensitivity checks (±10-20%) before committing.