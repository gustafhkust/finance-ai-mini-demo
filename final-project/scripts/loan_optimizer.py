import argparse
import os
import sys

import pandas as pd
import numpy as np

import matplotlib
matplotlib.use("Agg")  # headless backend: chart is saved to a file, never displayed
import matplotlib.pyplot as plt

REQUIRED_COLUMNS = ["Loan_Name", "Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]
NUMERIC_COLUMNS = ["Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]


def generate_synthetic_loans(filename="synthetic_loans.csv"):
    """Generates a synthetic loan portfolio."""
    data = {
        "Loan_Name": ["Student Loan", "Car Loan", "Credit Card A", "Credit Card B"],
        "Principal_Balance": [150000, 80000, 25000, 15000],
        "Annual_Interest_Rate": [0.085, 0.065, 0.189, 0.225],
        "Minimum_Monthly_Payment": [1500, 2000, 750, 450]
    }
    df = pd.DataFrame(data)
    df.to_csv(filename, index=False)
    print(f"Synthetic data saved to {filename}")
    return df


def validate_inputs(df, monthly_budget, source):
    """
    Declared pre-analysis validation rule:
    Stop execution with a clear explanation (never silently drop data) when:
      1. Any required column is missing from the input,
      2. Required numeric fields are non-numeric or negative,
      3. The monthly budget is below the total minimum payments.
    """
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(
            f"Validation failed for '{source}': missing required column(s) "
            f"{', '.join(missing)}. Execution stopped - no analysis performed."
        )

    for col in NUMERIC_COLUMNS:
        try:
            df[col] = pd.to_numeric(df[col], errors="raise")
        except (ValueError, TypeError):
            raise ValueError(
                f"Validation failed for '{source}': column '{col}' contains "
                f"non-numeric values. Execution stopped - no analysis performed."
            )
        if (df[col] < 0).any():
            raise ValueError(
                f"Validation failed for '{source}': column '{col}' contains "
                f"negative values. Execution stopped - no analysis performed."
            )

    total_minimums = float(df["Minimum_Monthly_Payment"].sum())
    if monthly_budget < total_minimums:
        raise ValueError(
            f"Validation failed for '{source}': monthly budget ({monthly_budget:,.2f}) "
            f"is below the total minimum payments ({total_minimums:,.2f}). "
            f"Execution stopped - no analysis performed."
        )


def calculate_amortization(df, monthly_budget, strategy="baseline"):
    """
    Calculates the amortization schedule based on a chosen strategy.
    Strategies:
      - 'baseline': Pays only the minimums.
      - 'avalanche': Allocates extra funds to the highest interest rate first.
      - 'snowball': Allocates extra funds to the lowest balance first.
    """

    # Validation constraint check
    total_minimums = df["Minimum_Monthly_Payment"].sum()
    if monthly_budget < total_minimums:
        raise ValueError(f"Monthly budget ({monthly_budget}) must be at least the total minimum payments ({total_minimums}).")

    loans = df.copy()

    if strategy == "avalanche":
        loans = loans.sort_values(by="Annual_Interest_Rate", ascending=False).reset_index(drop=True)
    elif strategy == "snowball":
        loans = loans.sort_values(by="Principal_Balance", ascending=True).reset_index(drop=True)
    else: # baseline
        pass

    total_interest_paid = 0
    total_months = 0
    monthly_payments = []  # NEW: total payment made each month (visualization tracking)
    loan_payments_by_month = []  # NEW: exact payment to EACH loan, per month
    balances = loans["Principal_Balance"].to_numpy(dtype=float)
    rates = loans["Annual_Interest_Rate"].to_numpy(dtype=float) / 12  # Monthly rate
    mins = loans["Minimum_Monthly_Payment"].to_numpy(dtype=float)

    while np.sum(balances) > 0:
        total_months += 1

        # Calculate interest for the month
        interest = balances * rates
        total_interest_paid += np.sum(interest)

        # Add interest to balances
        balances += interest

        if strategy == "baseline":
            # Just pay minimums, cap at remaining balance
            payments = np.minimum(mins, balances)
            balances -= payments
        else:
            # Allocate payments
            remaining_budget = monthly_budget
            payments = np.zeros(len(balances))

            # 1. Pay all minimums first
            for i in range(len(balances)):
                if balances[i] > 0:
                    payment = min(mins[i], balances[i], remaining_budget)
                    payments[i] = payment
                    balances[i] -= payment
                    remaining_budget -= payment

            # 2. Allocate extra budget according to strategy priority
            for i in range(len(balances)):
                 if balances[i] > 0 and remaining_budget > 0:
                     extra = min(balances[i], remaining_budget)
                     balances[i] -= extra
                     payments[i] += extra
                     remaining_budget -= extra

        # NEW: record this month's total payment (both branches define `payments`)
        monthly_payments.append(float(payments.sum()))
        loan_payments_by_month.append(payments.tolist())  # NEW: per-loan vector

    return {
        "strategy": strategy,
        "total_interest": round(total_interest_paid, 2),
        "total_months": total_months,
        "monthly_payments": monthly_payments,
        "loan_names": loans["Loan_Name"].tolist(),  # NEW key: names in simulation order
        "loan_payments_by_month": loan_payments_by_month  # NEW key: per-loan payments
    }


def build_report(budget, res_base, res_ava, res_snow):
    """Builds the formatted comparison table and key insights (identical to printed output)."""
    lines = []
    lines.append("")
    lines.append("=" * 60)
    lines.append(f" LOAN OPTIMIZATION REPORT (Monthly Budget: {budget:,.0f} SEK)")
    lines.append("=" * 60)

    summary_data = [
        ["Baseline (Minimums)", res_base['total_months'], f"{res_base['total_interest']:,.2f}"],
        ["Avalanche (High Interest)", res_ava['total_months'], f"{res_ava['total_interest']:,.2f}"],
        ["Snowball (Low Balance)", res_snow['total_months'], f"{res_snow['total_interest']:,.2f}"]
    ]
    df_summary = pd.DataFrame(summary_data, columns=["Strategy", "Months to Payoff", "Total Interest (SEK)"])
    lines.append(df_summary.to_string(index=False))

    lines.append(f"\n{'-'*60}")
    lines.append(" KEY INSIGHTS:")

    ava_saved = res_base['total_interest'] - res_ava['total_interest']
    ava_months = res_base['total_months'] - res_ava['total_months']
    lines.append(f" * The Avalanche strategy saves {ava_saved:,.2f} SEK and {ava_months} months compared to Baseline.")

    if res_ava['total_interest'] < res_snow['total_interest']:
        diff = res_snow['total_interest'] - res_ava['total_interest']
        lines.append(f" * RECOMMENDATION: Use the Avalanche strategy. It mathematically beats Snowball by {diff:,.2f} SEK.")
    elif res_snow['total_interest'] < res_ava['total_interest']:
        diff = res_ava['total_interest'] - res_snow['total_interest']
        lines.append(f" * RECOMMENDATION: Use the Snowball strategy. It mathematically beats Avalanche by {diff:,.2f} SEK.")
    else:
        lines.append(" * RECOMMENDATION: Avalanche and Snowball yield identical mathematical results for this portfolio.")
    lines.append("=" * 60)
    lines.append("")
    return "\n".join(lines)


def plot_monthly_payments(results, budget, output_path):
    """
    Generates a multi-line chart of the monthly total payment trajectories
    for each strategy and saves it to output_path. Pure visualization: it only
    reads the tracked monthly payments and never alters amortization math.
    """
    strategy_labels = {
        "baseline": "Baseline (Minimums)",
        "avalanche": "Avalanche (High Interest)",
        "snowball": "Snowball (Low Balance)",
    }
    fig, ax = plt.subplots(figsize=(10, 6))
    for res in results:
        months = list(range(1, len(res["monthly_payments"]) + 1))
        ax.plot(months, res["monthly_payments"],
                label=strategy_labels.get(res["strategy"], res["strategy"]),
                linewidth=2)
    ax.axhline(budget, color="gray", linestyle="--", linewidth=1.2,
               label=f"Monthly Budget ({budget:,.0f} SEK)")
    ax.set_xlabel("Month")
    ax.set_ylabel("Total Monthly Payment (SEK)")
    ax.set_title("Monthly Payment Trajectories by Debt Repayment Strategy")
    ax.legend(loc="upper right")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    print(f"Chart saved to {os.path.normpath(output_path)}")


def plot_allocation_chart(res, budget, output_path, title):
    """
    Stacked area chart of the exact monthly payment made to each individual
    debt under a given strategy. Reads tracked per-loan payments only; never
    alters amortization math.
    """
    loan_names = res["loan_names"]
    payments_by_month = res["loan_payments_by_month"]  # list of per-loan payment lists
    months = list(range(1, len(payments_by_month) + 1))
    data = np.array(payments_by_month)  # shape (months, n_loans)

    fig, ax = plt.subplots(figsize=(10, 6))
    ax.stackplot(months, data.T, labels=loan_names, alpha=0.85)
    ax.axhline(budget, color="gray", linestyle="--", linewidth=1.2,
               label=f"Monthly Budget ({budget:,.0f} SEK)")
    ax.set_xlabel("Month")
    ax.set_ylabel("Monthly Payment (SEK)")
    ax.set_title(title)
    ax.legend(loc="upper right")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    print(f"Chart saved to {os.path.normpath(output_path)}")


def export_payment_schedule(res, output_path):
    """
    Exports the month-by-month payment allocation schedule for one strategy
    (rows = Month, columns = individual loans) as a CSV file. Pure file I/O on
    the already-tracked chart data; does not alter amortization math or charts.
    """
    loan_names = res["loan_names"]
    payments_by_month = res["loan_payments_by_month"]  # list of per-loan payment lists
    schedule = pd.DataFrame(payments_by_month, columns=loan_names)
    schedule.insert(0, "Month", [f"Month {i+1}" for i in range(len(schedule))])
    schedule.to_csv(output_path, index=False)
    print(f"Schedule saved to {os.path.normpath(output_path)}")


def main():
    parser = argparse.ArgumentParser(
        description="Loan amortization optimizer comparing Baseline, Avalanche, and Snowball strategies."
    )
    parser.add_argument("--file", default="data/synthetic_loans.csv",
                        help="Path to the loan portfolio CSV (default: data/synthetic_loans.csv)")
    parser.add_argument("--budget", type=float, default=6000.0,
                        help="Monthly payment budget in SEK (default: 6000)")
    args = parser.parse_args()

    try:
        df = pd.read_csv(args.file)
    except FileNotFoundError:
        print(f"ERROR: Input file '{args.file}' not found. Execution stopped.")
        sys.exit(1)
    except Exception as exc:  # e.g. empty file or parse error
        print(f"ERROR: Could not read input file '{args.file}': {exc}. Execution stopped.")
        sys.exit(1)

    try:
        validate_inputs(df, args.budget, args.file)
    except ValueError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    # Run the math (unchanged amortization engine)
    res_base = calculate_amortization(df, args.budget, strategy="baseline")
    res_ava = calculate_amortization(df, args.budget, strategy="avalanche")
    res_snow = calculate_amortization(df, args.budget, strategy="snowball")

    report = build_report(args.budget, res_base, res_ava, res_snow)
    print(report)

    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "outputs")
    os.makedirs(output_dir, exist_ok=True)

    # Save the standard text summary
    report_path = os.path.join(output_dir, "optimization_report.txt")
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(report)
    print(f"Report saved to {os.path.normpath(report_path)}")

    # Figure 1: multi-line comparison of total monthly payments (existing style)
    plot_monthly_payments([res_base, res_ava, res_snow], args.budget,
                          os.path.join(output_dir, "comparison_chart.png"))

    # Figures 2-4: stacked area charts of exact payments to each individual debt
    plot_allocation_chart(res_base, args.budget,
                          os.path.join(output_dir, "baseline_allocation.png"),
                          "Baseline: Monthly Payments to Each Debt")
    plot_allocation_chart(res_ava, args.budget,
                          os.path.join(output_dir, "avalanche_allocation.png"),
                          "Avalanche: Monthly Payments to Each Debt")
    plot_allocation_chart(res_snow, args.budget,
                          os.path.join(output_dir, "snowball_allocation.png"),
                          "Snowball: Monthly Payments to Each Debt")

    # Export month-by-month payment schedules (one CSV per strategy)
    export_payment_schedule(res_base, os.path.join(output_dir, "baseline_schedule.csv"))
    export_payment_schedule(res_ava, os.path.join(output_dir, "avalanche_schedule.csv"))
    export_payment_schedule(res_snow, os.path.join(output_dir, "snowball_schedule.csv"))


if __name__ == "__main__":
    main()
