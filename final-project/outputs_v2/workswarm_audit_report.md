# V2 Empirical Pipeline — Red-Team Audit Report

- Audit script: `scripts/workswarm_audit_v2.py`
- Budget constraint: **$3,100.00 USD / month**
- Input portfolio: `data/empirical_loans.csv` (5 loans, $82,000.00 USD total principal, $2,327.86 USD/month total minimums)
- Result: **ALL CHECKS PASSED** (28 / 28 checks)

## Pass/Fail Summary

| Suite | Description | Checks | Passed | Failed |
|---|---|---|---|---|
| S1 | Decoupled Ledger & Report Reconciliation | 17 | 17 | 0 |
| S2 | Priority Targeting Audit | 4 | 4 | 0 |
| S3 | Adversarial Edge-Case Unit Tests | 7 | 7 | 0 |
| **Total** | | **28** | **28** | **0** |

## Reconciled Baseline / Avalanche / Snowball Numbers

| Strategy | Reported Months | Replayed Months | Expected Months | Reported Interest (USD) | Replayed Interest (USD) | Expected Interest (USD) |
|---|---|---|---|---|---|---|
| Baseline | 60 | 60 | 60 | 30,176.29 | 30,176.29 | 30,176.29 |
| Avalanche | 32 | 32 | 32 | 14,700.16 | 14,700.16 | 14,700.16 |
| Snowball | 33 | 33 | 33 | 19,774.85 | 19,774.85 | 19,774.85 |

## Per-Check Detail

| Check | Description | Result | Detail |
|---|---|---|---|
| S1.0 | input structural sanity (5 loans, $82,000 principal, $2,327.86 minimums) | PASS | loans=5, principal=82,000.00, minimums=2,327.86 |
| S1.0b | optimization_report.txt parsed (all three strategies found) | PASS | found=['avalanche', 'baseline', 'snowball'] |
| S1.a | baseline: budget ceiling | PASS | rows=60, max row total=2,327.86 |
| S1.b | baseline: minimum floor | PASS | violations=[] |
| S1.c | baseline: clean payoff | PASS | neg=[], ghost=[], terminal={'Debt Consolidation (Grade C)': 0.0, 'Major Purchase (Grade F)': 0.0, 'Home Improvement (Grade B)': 0.0, 'Credit Card (Grade A)': 0.0, 'Other (Grade A)': 0.0} |
| S1.d | baseline: payment identity | PASS | grand total=112,176.29, principal+interest=112,176.29 |
| S1.e | baseline: report reconciliation | PASS | months: report=60, replay=60, expected=60; interest: report=30,176.29, replay=30,176.29, expected=30,176.29 |
| S1.a | avalanche: budget ceiling | PASS | rows=32, max row total=3,100.00 |
| S1.b | avalanche: minimum floor | PASS | violations=[] |
| S1.c | avalanche: clean payoff | PASS | neg=[], ghost=[], terminal={'Major Purchase (Grade F)': 0.0, 'Debt Consolidation (Grade C)': 0.0, 'Home Improvement (Grade B)': 0.0, 'Other (Grade A)': 0.0, 'Credit Card (Grade A)': 0.0} |
| S1.d | avalanche: payment identity | PASS | grand total=96,700.16, principal+interest=96,700.16 |
| S1.e | avalanche: report reconciliation | PASS | months: report=32, replay=32, expected=32; interest: report=14,700.16, replay=14,700.16, expected=14,700.16 |
| S1.a | snowball: budget ceiling | PASS | rows=33, max row total=3,100.00 |
| S1.b | snowball: minimum floor | PASS | violations=[] |
| S1.c | snowball: clean payoff | PASS | neg=[], ghost=[], terminal={'Home Improvement (Grade B)': 0.0, 'Other (Grade A)': 0.0, 'Credit Card (Grade A)': 0.0, 'Debt Consolidation (Grade C)': 0.0, 'Major Purchase (Grade F)': 0.0} |
| S1.d | snowball: payment identity | PASS | grand total=101,774.85, principal+interest=101,774.85 |
| S1.e | snowball: report reconciliation | PASS | months: report=33, replay=33, expected=33; interest: report=19,774.85, replay=19,774.85, expected=19,774.85 |
| S2.a | avalanche: schedule column order matches priority (tie-breaks applied) | PASS | columns=['Major Purchase (Grade F)', 'Debt Consolidation (Grade C)', 'Home Improvement (Grade B)', 'Other (Grade A)', 'Credit Card (Grade A)'] |
| S2.b | avalanche: 100% of surplus routed strictly in priority order among active loans | PASS | surplus months audited=32, mismatches=[] |
| S2.c | snowball: schedule column order matches priority (tie-breaks applied) | PASS | columns=['Home Improvement (Grade B)', 'Other (Grade A)', 'Credit Card (Grade A)', 'Debt Consolidation (Grade C)', 'Major Purchase (Grade F)'] |
| S2.d | snowball: 100% of surplus routed strictly in priority order among active loans | PASS | surplus months audited=33, mismatches=[] |
| S3.a | validate_inputs rejects budget strictly below total minimums | PASS | budget=2,327.85 < minimums=2,327.86 |
| S3.b | validate_inputs rejects negative amortization (min <= Month-1 interest) | PASS | month-1 interest=300.00 >= min=250.00 |
| S3.c | validate_inputs rejects duplicate Loan_Name values | PASS | first two names duplicated |
| S3.d | validate_inputs rejects missing column or negative numeric field | PASS | missing_col_rejected=True, negative_value_rejected=True |
| S3.e1 | budget == total minimums: synthetic equal-maturity portfolio gives identical months and total interest across strategies | PASS | months: baseline=12, avalanche=12, snowball=12; interest=[1546.73, 1546.73, 1546.73] |
| S3.e2 | budget == total minimums: empirical rollover effect holds (Avalanche < Snowball < Baseline) | PASS | months: avalanche=47, snowball=48, baseline=60; interest: [27227.64, 27669.44, 30176.29] |
| S3.f | two loans with identical APR and different balances amortize cleanly to $0.00 | PASS | all strategies amortized; terminal balances={'SameA': 0.0, 'SameB': 0.0} |

## Conclusion

**Zero discrepancies.** The exported V2 schedules satisfy the budget ceiling, minimum floor, clean payoff, and payment identity constraints; the report reconciles exactly with the independently replayed payoff months and total interest; surplus cash is routed strictly in the declared priority order; and the V2 optimizer correctly rejects all adversarial edge cases.
