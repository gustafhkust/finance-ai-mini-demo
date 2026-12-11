---
name: loan-repayment-optimizer
description: Compare Baseline, Avalanche, and Snowball repayment strategies for fixed-installment loan portfolios, generate schedules and charts, and run a decoupled Zero-Trust ledger replay audit.
---

# Loan Repayment Optimizer Skill

## Scope & Limitations
- **Supported scope:** Multi-loan portfolios of fixed-term installment debts with constant annual interest rates (APR), fixed monthly minimum payments, monthly compounding (`APR / 12`), and zero prepayment penalties.
- **Out of scope (stop and warn user):** Variable/floating APRs, expiring 0% promotional rates or deferred-interest cliffs, sliding percentage minimums, prepayment fees, or negative-amortization loans where the minimum payment does not cover Month-1 interest.

## Dependencies
- Python 3 with `pandas`, `numpy`, and `matplotlib`.
- Helper scripts live relative to this skill directory (`<SKILL_DIR>`):
  - `<SKILL_DIR>/scripts/optimize_loans.py`
  - `<SKILL_DIR>/scripts/verify_schedules.py`
  - `<SKILL_DIR>/examples/sample_loans.csv` (small test portfolio)

## Required User Inputs
Obtain all four items fresh for every run (never reuse cached inputs, outputs, or prior approvals):
1. **Loan portfolio:** Either a path to a CSV file or an inline table/list of loans containing loan name, principal balance, annual interest rate (APR), and minimum monthly payment.
2. **Monthly budget:** Total monthly cash flow available for debt repayment (must be `>=` sum of minimums).
3. **Currency label:** e.g., `USD`, `EUR`, `SEK`.
4. **Output directory:** Target folder path where the report, CSV schedules, and PNG charts will be saved.

## Input Normalization & Refusal Rules
The Python engine requires a CSV with exact columns:
`Loan_Name,Principal_Balance,Annual_Interest_Rate,Minimum_Monthly_Payment`

- **Allowed transformations (must disclose explicitly before running):**
  - Renaming unambiguous columns (e.g., `Balance` -> `Principal_Balance`, `APR` -> `Annual_Interest_Rate`, `Min_Payment` -> `Minimum_Monthly_Payment`).
  - Stripping currency symbols (`$`, `€`, commas) and `%` signs.
  - Converting percentage APRs (e.g., `19.5%` or `19.5`) to decimals (`0.195`) when the user clearly states the values are annual percentages.
  - Saving the normalized CSV inside `<OUTPUT_DIR>/normalized_loans.csv` so raw user files remain unmodified.
- **Mandatory refusal (never invent or silently drop data):**
  - If any loan is missing a balance, APR, or minimum payment, stop and ask the user.
  - If it is ambiguous whether a rate is monthly or annual, stop and confirm before proceeding.
  - If duplicate loan names, negative values, negative amortization, or an insufficient budget occur, report the exact validation error and stop.

## Execution Procedure
1. **Inspect & Normalize:** Read the user's input, verify units and completeness, and identify any needed column/percentage conversions.
2. **Plan & Request Approval:** Present a concise summary table of the normalized loans, total principal, total minimums, monthly budget, currency, and target `<OUTPUT_DIR>`. Wait for explicit user approval before running scripts.
3. **Run Optimization:** Execute:

    python3 "<SKILL_DIR>/scripts/optimize_loans.py" --file "<NORMALIZED_CSV>" --budget <BUDGET> --currency "<CURRENCY>" --output-dir "<OUTPUT_DIR>"

4. **Run Independent Verification:** Execute the decoupled audit script:

    python3 "<SKILL_DIR>/scripts/verify_schedules.py" --file "<NORMALIZED_CSV>" --budget <BUDGET> --currency "<CURRENCY>" --output-dir "<OUTPUT_DIR>"

5. **Report Results:** Summarize verified payoff months, total interest, interest saved (Avalanche vs. Baseline and Avalanche vs. Snowball), confirmation that all verification checks passed, and the exact paths of generated artifacts.

## Required Verification Checks
Never declare success until `verify_schedules.py` exits with code `0` and confirms all five checks:
1. **Budget Ceiling:** Every monthly payment row sum `<= budget`.
2. **Minimum Floor:** Every non-final serviced loan payment `>= minimum`.
3. **Independent Ledger Replay:** Replaying only the exported CSV payments from starting balances reaches `0.00` (tolerance `0.01`) with zero overpayments or ghost payments, matching `optimization_report.txt`.
4. **Payment Identity:** `sum(all_payments) == starting_principal + replayed_interest` (tolerance `0.01`).
5. **Strategy Dominance:** Avalanche interest `<=` Snowball `<=` Baseline, and Avalanche months `<=` Baseline.

## Failure Handling
- If `optimize_loans.py` exits non-zero, print the exact `ERROR:` message and explain which input constraint failed (missing column, non-decimal APR, duplicate loan name, negative amortization, or budget below minimums).
- If `verify_schedules.py` exits non-zero, flag the run as `FAILED`, report the exact assertion error, and do not present unverified numbers as valid results.
