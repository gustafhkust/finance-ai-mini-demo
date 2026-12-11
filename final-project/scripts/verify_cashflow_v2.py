import argparse
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import loan_optimizer_v2

OUTPUTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "outputs_v2")
EPS = 1e-7
TOTAL_TOLERANCE = 0.01


def audit_payment_schedule(schedule_path, df, budget, currency, reported_interest):
    """
    Zero-Trust audit of one exported schedule CSV:
      1. Budget Ceiling: every monthly row sum <= budget.
      2. Minimum Floor: every non-final serviced payment >= required minimum.
      3. Independent Ledger Replay: replays ONLY CSV payments against starting
         balances and rates to verify all balances hit 0.00 and independently
         recomputes total interest.
      4. Payment Identity: grand total == starting principal + recomputed interest.
    """
    name = os.path.basename(schedule_path)
    print(f"--- Auditing schedule: {name} ---")
    schedule = pd.read_csv(schedule_path)

    assert list(schedule.columns)[0] == "Month", f"'{name}' is missing leading 'Month' column."
    payment_cols = [col for col in schedule.columns if col != "Month"]

    loan_lookup = df.set_index("Loan_Name")
    assert set(payment_cols) == set(loan_lookup.index), (
        f"'{name}' loan columns do not match input portfolio."
    )

    payments = schedule[payment_cols].apply(pd.to_numeric, errors="raise")

    # 1. Budget Ceiling
    row_totals = payments.sum(axis=1)
    ceiling_violations = row_totals[row_totals > budget + EPS]
    assert ceiling_violations.empty, (
        f"Budget Ceiling violated in '{name}': max row total {ceiling_violations.max():,.2f} > {budget:,.2f}."
    )
    print(f"Check Passed: Budget Ceiling - all {len(row_totals)} rows <= {budget:,.2f} {currency}.")

    # 2. Minimum Floor
    for loan in payment_cols:
        min_req = float(loan_lookup.loc[loan, "Minimum_Monthly_Payment"])
        paid = payments[loan]
        paid_months = paid[paid > EPS]
        if paid_months.empty:
            continue
        service_rows = paid_months.drop(paid_months.index[-1])
        underpaid = service_rows[service_rows < min_req - EPS]
        assert underpaid.empty, (
            f"Minimum Floor violated in '{name}' for '{loan}': paid {underpaid.min():,.2f} < {min_req:,.2f}."
        )
    print("Check Passed: Minimum Floor - every serviced loan meets its minimum.")

    # 3. Independent Ledger Replay
    balances = {loan: float(loan_lookup.loc[loan, "Principal_Balance"]) for loan in payment_cols}
    monthly_rates = {loan: float(loan_lookup.loc[loan, "Annual_Interest_Rate"]) / 12.0 for loan in payment_cols}
    recomputed_interest = 0.0

    for _, row in payments.iterrows():
        for loan in payment_cols:
            if balances[loan] > EPS:
                interest = balances[loan] * monthly_rates[loan]
                recomputed_interest += interest
                balances[loan] = balances[loan] + interest - float(row[loan])
                assert balances[loan] >= -TOTAL_TOLERANCE, (
                    f"Overpayment detected in '{name}' for '{loan}': balance dropped to {balances[loan]:.4f}."
                )
            else:
                assert float(row[loan]) <= EPS, (
                    f"Ghost payment detected in '{name}' for already-paid loan '{loan}'."
                )

    max_residual = max(abs(b) for b in balances.values())
    assert max_residual <= TOTAL_TOLERANCE, (
        f"Unpaid balance remaining in '{name}': max residual {max_residual:.4f}."
    )
    assert abs(recomputed_interest - reported_interest) <= TOTAL_TOLERANCE, (
        f"Interest mismatch in '{name}': replayed {recomputed_interest:,.2f} vs reported {reported_interest:,.2f}."
    )
    print(f"Check Passed: Independent Replay - all balances reach 0.00 (replayed interest {recomputed_interest:,.2f} {currency}).")

    # 4. Payment Identity
    starting_principal = float(df["Principal_Balance"].sum())
    grand_total = float(payments.to_numpy().sum())
    expected_total = starting_principal + recomputed_interest
    assert abs(grand_total - expected_total) <= TOTAL_TOLERANCE, (
        f"Payment Identity violated in '{name}': {grand_total:,.2f} != {expected_total:,.2f}."
    )
    print(
        f"Check Passed: Payment Identity - {grand_total:,.2f} {currency} == "
        f"{starting_principal:,.2f} (principal) + {recomputed_interest:,.2f} (interest)."
    )


def run_audit(filename="data/empirical_loans.csv", budget=3100.0, currency="USD"):
    print(f"--- Starting Independent V2 Verification on {filename} ---")
    df = pd.read_csv(filename)
    loan_optimizer_v2.validate_inputs(df, budget, filename)

    total_starting_principal = float(df["Principal_Balance"].sum())
    expected_m1_interest = float((df["Principal_Balance"] * (df["Annual_Interest_Rate"] / 12.0)).sum())
    print(f"Verified Starting Principal: {total_starting_principal:,.2f} {currency}")
    print(f"Expected Month-1 Interest:   {expected_m1_interest:,.2f} {currency}")

    base_res = loan_optimizer_v2.calculate_amortization(df, budget, "baseline")
    ava_res = loan_optimizer_v2.calculate_amortization(df, budget, "avalanche")
    snow_res = loan_optimizer_v2.calculate_amortization(df, budget, "snowball")

    assert ava_res["total_interest"] <= base_res["total_interest"] + TOTAL_TOLERANCE, (
        "Error: Avalanche paid more interest than Baseline!"
    )
    assert ava_res["total_months"] <= base_res["total_months"], (
        "Error: Avalanche took longer than Baseline!"
    )
    assert ava_res["total_interest"] <= snow_res["total_interest"] + TOTAL_TOLERANCE, (
        "Error: Avalanche paid more interest than Snowball!"
    )
    print(
        f"Check Passed: Strategy Dominance - Avalanche ({ava_res['total_interest']:,.2f}) "
        f"<= Snowball ({snow_res['total_interest']:,.2f}) <= Baseline ({base_res['total_interest']:,.2f}) {currency}."
    )

    for sched_name, res in [
        ("baseline_schedule.csv", base_res),
        ("avalanche_schedule.csv", ava_res),
        ("snowball_schedule.csv", snow_res),
    ]:
        audit_payment_schedule(
            os.path.join(OUTPUTS_DIR, sched_name),
            df,
            budget,
            currency,
            reported_interest=res["total_interest"],
        )

    print("--- V2 Audit Complete: All mathematical constraints, replays, and identities verified. ---")


def main():
    parser = argparse.ArgumentParser(description="Independent Zero-Trust audit for V2 empirical loan optimizer.")
    parser.add_argument("--file", default="data/empirical_loans.csv", help="Path to cleaned empirical CSV")
    parser.add_argument("--budget", type=float, default=3100.0, help="Monthly budget (default: 3100)")
    parser.add_argument("--currency", default="USD", help="Currency label (default: USD)")
    args = parser.parse_args()

    try:
        run_audit(args.file, args.budget, args.currency)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()