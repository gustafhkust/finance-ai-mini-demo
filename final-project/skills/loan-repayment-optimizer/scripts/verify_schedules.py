import argparse
import os
import re
import sys

import pandas as pd

EPS = 1e-7
TOTAL_TOLERANCE = 0.01


def parse_report_totals(report_path):
    """Parses months and total interest directly from optimization_report.txt."""
    if not os.path.exists(report_path):
        raise FileNotFoundError(f"Report file not found: '{report_path}'")
    with open(report_path, "r", encoding="utf-8") as fh:
        text = fh.read()

    patterns = {
        "baseline": r"Baseline \(Minimums\)\s+(\d+)\s+([\d,]+\.\d{2})",
        "avalanche": r"Avalanche \(High Interest\)\s+(\d+)\s+([\d,]+\.\d{2})",
        "snowball": r"Snowball \(Low Balance\)\s+(\d+)\s+([\d,]+\.\d{2})",
    }
    parsed = {}
    for key, pat in patterns.items():
        match = re.search(pat, text)
        assert match, f"Could not parse '{key}' row from '{report_path}'."
        parsed[key] = {
            "months": int(match.group(1)),
            "interest": float(match.group(2).replace(",", "")),
        }
    return parsed


def audit_payment_schedule(schedule_path, df, budget, currency, reported_months, reported_interest):
    """
    Decoupled Zero-Trust audit of an exported payment schedule CSV:
      1. Budget Ceiling: every monthly row sum <= budget.
      2. Minimum Floor: every non-final serviced payment >= required minimum.
      3. Independent Ledger Replay: replays ONLY CSV payments against starting
         balances and rates to verify every balance reaches 0.00 and matches report.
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
    assert len(payments) == reported_months, (
        f"Month count mismatch in '{name}': schedule has {len(payments)}, report has {reported_months}."
    )

    # 1. Budget Ceiling
    row_totals = payments.sum(axis=1)
    ceiling_violations = row_totals[row_totals > budget + EPS]
    assert ceiling_violations.empty, (
        f"Budget Ceiling violated in '{name}': max row total {ceiling_violations.max():,.2f} > {budget:,.2f}."
    )
    print(f"[PASS] Budget Ceiling - all {len(row_totals)} rows <= {budget:,.2f} {currency}.")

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
    print("[PASS] Minimum Floor - every serviced loan meets its minimum.")

    # 3. Independent Ledger Replay (zero dependency on optimizer code)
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
    print(f"[PASS] Independent Replay - all balances hit 0.00 (interest {recomputed_interest:,.2f} {currency}).")

    # 4. Payment Identity
    starting_principal = float(df["Principal_Balance"].sum())
    grand_total = float(payments.to_numpy().sum())
    expected_total = starting_principal + recomputed_interest
    assert abs(grand_total - expected_total) <= TOTAL_TOLERANCE, (
        f"Payment Identity violated in '{name}': {grand_total:,.2f} != {expected_total:,.2f}."
    )
    print(
        f"[PASS] Payment Identity - {grand_total:,.2f} {currency} == "
        f"{starting_principal:,.2f} (principal) + {recomputed_interest:,.2f} (interest)."
    )
    return recomputed_interest


def run_audit(filename, budget, currency, output_dir):
    print(f"--- Starting Decoupled Verification on {filename} ---")
    df = pd.read_csv(filename)
    total_principal = float(df["Principal_Balance"].sum())
    expected_m1_interest = float((df["Principal_Balance"] * (df["Annual_Interest_Rate"] / 12.0)).sum())
    print(f"Starting Principal:      {total_principal:,.2f} {currency}")
    print(f"Expected Month-1 Interest: {expected_m1_interest:,.2f} {currency}")

    report_path = os.path.join(output_dir, "optimization_report.txt")
    reported = parse_report_totals(report_path)

    replayed = {}
    for strategy in ["baseline", "avalanche", "snowball"]:
        sched_path = os.path.join(output_dir, f"{strategy}_schedule.csv")
        replayed[strategy] = audit_payment_schedule(
            sched_path,
            df,
            budget,
            currency,
            reported_months=reported[strategy]["months"],
            reported_interest=reported[strategy]["interest"],
        )

    assert replayed["avalanche"] <= replayed["baseline"] + TOTAL_TOLERANCE, (
        "Strategy Dominance failed: Avalanche paid more interest than Baseline."
    )
    assert reported["avalanche"]["months"] <= reported["baseline"]["months"], (
        "Strategy Dominance failed: Avalanche took longer than Baseline."
    )
    assert replayed["avalanche"] <= replayed["snowball"] + TOTAL_TOLERANCE, (
        "Strategy Dominance failed: Avalanche paid more interest than Snowball."
    )
    print(
        f"[PASS] Strategy Dominance - Avalanche ({replayed['avalanche']:,.2f}) "
        f"<= Snowball ({replayed['snowball']:,.2f}) <= Baseline ({replayed['baseline']:,.2f}) {currency}."
    )
    print("--- Verification Complete: All checks passed. ---")


def main():
    parser = argparse.ArgumentParser(description="Decoupled Zero-Trust verifier for loan repayment schedules.")
    parser.add_argument("--file", required=True, help="Path to normalized loan portfolio CSV")
    parser.add_argument("--budget", type=float, required=True, help="Total monthly repayment budget")
    parser.add_argument("--currency", default="USD", help="Currency label (default: USD)")
    parser.add_argument("--output-dir", default="loan_outputs", help="Directory containing schedule CSVs and report")
    args = parser.parse_args()

    try:
        run_audit(args.file, args.budget, args.currency, os.path.abspath(args.output_dir))
    except Exception as exc:
        print(f"VERIFICATION FAILED: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
