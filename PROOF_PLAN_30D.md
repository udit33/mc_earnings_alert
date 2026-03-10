# Ghost Trader — 30 Day Proof Plan

Start date: 2026-02-25
Owner: Udit + Z
Goal: Prove measurable ROI from the assistant in 30 days.

## Success Metrics (KPI)

1. Breakout confirmation rate (%)
2. Executed trade win rate (%)
3. Avg R per trade
4. Max drawdown (%)
5. Rule adherence (%)
6. Daily time saved (minutes)

## Baseline (Day 0)

- Capital: ₹100,000 (editable)
- Risk per trade: 1.5%
- Max trades/day: 1 (Ghost Trader sniper mode)
- Current active bot: `ghost_trader.py`

## Operating Rules

- Enter only on breakout close + follow-through.
- No averaging losers.
- Hard SL mandatory.
- If setup unclear: no trade.

## 4-Phase Plan

### Phase 1 (Days 1–3) — Stabilize
- Validate Ghost Trader outputs daily.
- Log every recommendation.
- Verify entry/SL/target/qty consistency.

### Phase 2 (Days 4–10) — Risk Guardrails
- Add execution guard module:
  - max daily loss
  - max open positions
  - sector cap
  - kill switch
- Add no-trade detector threshold.

### Phase 3 (Days 11–20) — Quality Tuning
- Tune scoring weights:
  - news weight
  - momentum weight
  - confirmation strictness
- Reduce false breakouts.

### Phase 4 (Days 21–30) — ROI Audit
- Weekly + final performance report.
- Keep / Kill / Pivot decisions on strategy components.

## Daily Routine (10–15 min)

1. Read Ghost brief.
2. Validate breakout conditions.
3. Execute only if all rules pass.
4. Log outcome in journal.
5. End-of-day note: valid / invalid / lesson.

## Weekly Review Template

- Trades taken:
- Wins/Losses:
- Avg R:
- Max DD:
- Biggest mistake:
- Rule adherence:
- Changes for next week:

## Final Day-30 Decision

- If KPIs improved and DD controlled → scale gradually.
- If not → adjust model + filters before scaling.
