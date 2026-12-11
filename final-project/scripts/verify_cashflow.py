import argparse
import os
import sys

import pandas as pd
import numpy as np

# Allow `import loan_optimizer` to resolve regardless of the working directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import loan_optimizer

REQUIRED_COLUMNS = ["Loan_Name", "Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]

# The schedule CSVs are written into the project outputs/ directory (sibling of scripts/).
OUTPUTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "outputs")
SCHEDULE_FILES = ["baseline_schedule.csv", "avalanche_schedule.csv", "snowball_schedule.csv"]
EPS = 1e-9  # float comparison tolerance
TOTAL_TOLERANCE = 0.01  # SEK; accommodates the 2-decimal rounding of reported interest


def load_required_minimums(filename):
    """Reads the required minimum monthly payment per loan from the source CSV."""
    df = pd.read_csv(filename)
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(
            f"Input file '{filename}' is missing required column(s): "
            f"{', '.join(missing)}. No analysis performed."
        )
    df["Minimum_Monthly_Payment"] = pd.to_numeric(df["Minimum_Monthly_Payment"], errors="raise")
    return dict(zip(df["Loan_Name"], df["Minimum_Monthly_Payment"]))


def audit_payment_schedule(schedule_path, budget, minimums, total_interest, total_starting_principal):
    """
    Zero-Trust structural audit of one exported schedule CSV:
      - Budget Ceiling: the sum of payments across all loans in EVERY row must be
        <= the monthly budget.
      - Minimum Floor: whenever a loan receives a payment in a month, that payment
        must be >= the loan's required minimum -- EXCEPT the loan's final payoff
        payment, which is capped by the remaining balance (a terminal settlement,
        not a minimum obligation).
      - Payment Identity: the grand total of ALL payments in the schedule must
        equal total_starting_principal + total_interest (every payment goes to
        principal or interest, and all principal is eventually repaid).
    Any violation raises an AssertionError (the script crashes).
    """
    print(f"--- Auditing schedule: {os.path.basename(schedule_path)} ---")
    schedule = pd.read_csv(schedule_path)

    assert list(schedule.columns)[0] == "Month", (
        f"Schedule '{schedule_path}' is missing the leading 'Month' column."
    )
    payment_cols = [col for col in schedule.columns if col != "Month"]
    missing_min = [col for col in payment_cols if col not in minimums]
    assert not missing_min, (
        f"Schedule '{schedule_path}' has loan column(s) with no defined minimum: "
        f"{', '.join(missing_min)}."
    )

    payments = schedule[payment_cols].apply(pd.to_numeric, errors="raise")

    # --- Budget Ceiling ---
    row_totals = payments.sum(axis=1)
    ceiling_violations = row_totals[row_totals > budget + EPS]
    assert ceiling_violations.empty, (
        f"Budget Ceiling violated in '{os.path.basename(schedule_path)}': "
        f"{len(ceiling_violations)} row(s) exceed the budget of {budget:,.2f} SEK "
        f"(max row total {ceiling_violations.max():,.2f})."
    )
    print(f"Check Passed: Budget Ceiling - all {len(row_totals)} rows total <= {budget:,.2f} SEK.")

    # --- Minimum Floor ---
    for loan in payment_cols:
        paid = payments[loan]
        paid_months = paid[paid > EPS]
        if paid_months.empty:
            continue
        last_payoff_idx = paid_months.index[-1]  # final payoff is capped by remaining balance
        service_rows = paid_months.drop(last_payoff_idx)
        underpaid = service_rows[service_rows < minimums[loan] - EPS]
        assert underpaid.empty, (
            f"Minimum Floor violated in '{os.path.basename(schedule_path)}': "
            f"loan '{loan}' received {underpaid.min():,.2f} SEK in a service month "
            f"(required minimum {minimums[loan]:,.2f} SEK)."
        )
    print("Check Passed: Minimum Floor - every serviced loan receives >= its required minimum.")

    # --- Payment Identity ---
    grand_total = float(payments.to_numpy().sum())
    expected_total = total_starting_principal + total_interest
    assert abs(grand_total - expected_total) <= TOTAL_TOLERANCE, (
        f"Payment Identity violated in '{os.path.basename(schedule_path)}': "
        f"grand total of all payments ({grand_total:,.2f} SEK) != "
        f"starting principal ({total_starting_principal:,.2f}) + total interest ({total_interest:,.2f}) "
        f"= {expected_total:,.2f} SEK."
    )
    print(f"Check Passed: Payment Identity - grand total {grand_total:,.2f} SEK == "
          f"{total_starting_principal:,.2f} (principal) + {total_interest:,.2f} (interest).")


def run_audit(filename="data/synthetic_loans.csv", budget=6000):
    print(f"--- Starting Independent Verification on {filename} ---")

    # Load inputs directly from the generated file to ensure data integrity
    df = pd.read_csv(filename)

    # Declared validation rule: stop with a clear explanation if required fields
    # are missing or the budget cannot cover minimums.
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(
            f"Audit stopped: '{filename}' is missing required column(s): "
            f"{', '.join(missing)}. No analysis performed."
        )
    for col in ["Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]:
        try:
            df[col] = pd.to_numeric(df[col], errors="raise")
        except (ValueError, TypeError):
            raise ValueError(
                f"Audit stopped: column '{col}' in '{filename}' contains "
                f"non-numeric values. No analysis performed."
            )
    total_minimums = df["Minimum_Monthly_Payment"].sum()
    if budget < total_minimums:
        raise ValueError(
            f"Audit stopped: budget ({budget:,.2f}) is below total minimum payments "
            f"({total_minimums:,.2f}). No analysis performed."
        )

    minimums = dict(zip(df["Loan_Name"], df["Minimum_Monthly_Payment"]))

    total_starting_principal = df["Principal_Balance"].sum()
    print(f"Verified Starting Principal: {total_starting_principal}")

    # 1. Independent Math Check: First Month Interest
    # We calculate the expected interest for Month 1 independently of the optimizer loop
    rates = df["Annual_Interest_Rate"] / 12
    expected_first_month_interest = (df["Principal_Balance"] * rates).sum()
    print(f"Expected First Month Interest: {expected_first_month_interest:.2f}")

    # 2. Execute the optimizer strategies
    base_res = loan_optimizer.calculate_amortization(df, budget, "baseline")
    ava_res = loan_optimizer.calculate_amortization(df, budget, "avalanche")
    snow_res = loan_optimizer.calculate_amortization(df, budget, "snowball")

    # 3. Existing cash-flow assertions
    # Rule A: Optimization must yield lower total interest than the baseline
    interest_saved = base_res["total_interest"] - ava_res["total_interest"]
    assert ava_res["total_interest"] < base_res["total_interest"], "Error: Avalanche did not save interest over Baseline!"
    print(f"Check Passed: Avalanche successfully saves {interest_saved:.2f} in interest compared to Baseline.")

    # Rule B: Optimization timeline must be equal to or shorter than the baseline
    assert ava_res["total_months"] <= base_res["total_months"], "Error: Avalanche took longer than Baseline!"
    print(f"Check Passed: Avalanche timeline is {ava_res['total_months']} months (Baseline: {base_res['total_months']} months).")

    # Rule C: Compare Avalanche vs Snowball (Behavioral vs Mathematical)
    print(f"Comparison: Avalanche total interest ({ava_res['total_interest']:.2f}) vs Snowball total interest ({snow_res['total_interest']:.2f})")

    # 4. NEW Zero-Trust audit of the exported schedule CSVs
    schedule_strategies = [
        ("baseline_schedule.csv", base_res),
        ("avalanche_schedule.csv", ava_res),
        ("snowball_schedule.csv", snow_res),
    ]
    for sched_name, res in schedule_strategies:
        audit_payment_schedule(
            os.path.join(OUTPUTS_DIR, sched_name), budget, minimums,
            total_interest=res["total_interest"],
            total_starting_principal=total_starting_principal,
        )

    print("--- Audit Complete: All mathematical constraints and identities verified. ---")


def main():
    parser = argparse.ArgumentParser(
        description="Independent Zero-Trust mathematical audit of the loan optimizer and its exported payment schedules."
    )
    parser.add_argument("--file", default="data/synthetic_loans.csv",
                        help="Path to the loan portfolio CSV (default: data/synthetic_loans.csv)")
    parser.add_argument("--budget", type=float, default=6000.0,
                        help="Monthly payment budget in SEK (default: 6000)")
    args = parser.parse_args()

    try:
        run_audit(args.file, args.budget)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)
    # AssertionError intentionally propagates -> the script crashes on any violation.


if __name__ == "__main__":
    main()
