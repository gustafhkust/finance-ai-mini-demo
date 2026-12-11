import argparse
import os
import sys

import pandas as pd
import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

REQUIRED_COLUMNS = ["Loan_Name", "Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]
NUMERIC_COLUMNS = ["Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]
EPS = 1e-9


def validate_inputs(df, monthly_budget, source):
    """Validates schema, numeric integrity, decimal APRs, non-negative amortization, and budget."""
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(
            f"Validation failed for '{source}': missing required column(s) "
            f"{', '.join(missing)}. Execution stopped."
        )

    for col in NUMERIC_COLUMNS:
        try:
            df[col] = pd.to_numeric(df[col], errors="raise")
        except (ValueError, TypeError):
            raise ValueError(
                f"Validation failed for '{source}': column '{col}' contains non-numeric values."
            )
        if df[col].isna().any() or (df[col] < 0).any():
            raise ValueError(
                f"Validation failed for '{source}': column '{col}' contains missing or negative values."
            )

    if df["Loan_Name"].duplicated().any():
        raise ValueError(f"Validation failed for '{source}': duplicate Loan_Name values found.")

    if (df["Annual_Interest_Rate"] > 1.0).any():
        raise ValueError(
            f"Validation failed for '{source}': Annual_Interest_Rate must be a decimal (e.g., 0.14 for 14%)."
        )

    month1_interest = df["Principal_Balance"] * (df["Annual_Interest_Rate"] / 12.0)
    neg_amort = df[df["Minimum_Monthly_Payment"] <= month1_interest]
    if not neg_amort.empty:
        bad = ", ".join(neg_amort["Loan_Name"].tolist())
        raise ValueError(
            f"Validation failed for '{source}': minimum payment does not cover Month-1 interest for: {bad}."
        )

    total_minimums = float(df["Minimum_Monthly_Payment"].sum())
    if monthly_budget < total_minimums - EPS:
        raise ValueError(
            f"Validation failed for '{source}': monthly budget ({monthly_budget:,.2f}) "
            f"is below total minimum payments ({total_minimums:,.2f})."
        )


def calculate_amortization(df, monthly_budget, strategy="baseline"):
    """
    Simulates monthly debt amortization for fixed-installment loans.
    Strategies: 'baseline', 'avalanche', 'snowball'.
    """
    loans = df.copy()

    if strategy == "avalanche":
        loans = loans.sort_values(
            by=["Annual_Interest_Rate", "Principal_Balance"], ascending=[False, True]
        ).reset_index(drop=True)
    elif strategy == "snowball":
        loans = loans.sort_values(
            by=["Principal_Balance", "Annual_Interest_Rate"], ascending=[True, False]
        ).reset_index(drop=True)
    else:
        loans = loans.reset_index(drop=True)

    balances = loans["Principal_Balance"].to_numpy(dtype=float)
    rates = loans["Annual_Interest_Rate"].to_numpy(dtype=float) / 12.0
    mins = loans["Minimum_Monthly_Payment"].to_numpy(dtype=float)

    total_interest_paid = 0.0
    total_months = 0
    monthly_payments = []
    loan_payments_by_month = []

    while np.sum(balances) > EPS:
        total_months += 1
        if total_months > 1200:
            raise RuntimeError(f"Simulation exceeded 1,200 months under '{strategy}'. Check minimums/rates.")

        interest = balances * rates
        total_interest_paid += float(np.sum(interest))
        balances += interest

        if strategy == "baseline":
            payments = np.minimum(mins, balances)
            balances -= payments
        else:
            remaining_budget = float(monthly_budget)
            payments = np.zeros(len(balances))

            for i in range(len(balances)):
                if balances[i] > EPS:
                    payment = min(mins[i], balances[i], remaining_budget)
                    payments[i] = payment
                    balances[i] -= payment
                    remaining_budget -= payment

            for i in range(len(balances)):
                if balances[i] > EPS and remaining_budget > EPS:
                    extra = min(balances[i], remaining_budget)
                    balances[i] -= extra
                    payments[i] += extra
                    remaining_budget -= extra

        balances = np.where(balances < EPS, 0.0, balances)

        monthly_payments.append(float(payments.sum()))
        loan_payments_by_month.append(payments.tolist())

    return {
        "strategy": strategy,
        "total_interest": round(total_interest_paid, 2),
        "total_months": total_months,
        "monthly_payments": monthly_payments,
        "loan_names": loans["Loan_Name"].tolist(),
        "loan_payments_by_month": loan_payments_by_month,
    }


def build_report(budget, currency, res_base, res_ava, res_snow):
    lines = [
        "",
        "=" * 64,
        f" LOAN REPAYMENT OPTIMIZATION REPORT (Budget: {budget:,.2f} {currency})",
        "=" * 64,
    ]

    summary_data = [
        ["Baseline (Minimums)", res_base["total_months"], f"{res_base['total_interest']:,.2f}"],
        ["Avalanche (High Interest)", res_ava["total_months"], f"{res_ava['total_interest']:,.2f}"],
        ["Snowball (Low Balance)", res_snow["total_months"], f"{res_snow['total_interest']:,.2f}"],
    ]
    df_summary = pd.DataFrame(summary_data, columns=["Strategy", "Months to Payoff", f"Total Interest ({currency})"])
    lines.append(df_summary.to_string(index=False))

    lines.append("\n" + "-" * 64)
    lines.append(" KEY INSIGHTS:")

    ava_saved = res_base["total_interest"] - res_ava["total_interest"]
    ava_months = res_base["total_months"] - res_ava["total_months"]
    lines.append(f" * Avalanche saves {ava_saved:,.2f} {currency} and {ava_months} months vs. Baseline.")

    if res_ava["total_interest"] < res_snow["total_interest"]:
        diff = res_snow["total_interest"] - res_ava["total_interest"]
        lines.append(f" * RECOMMENDATION: Avalanche mathematically beats Snowball by {diff:,.2f} {currency}.")
    elif res_snow["total_interest"] < res_ava["total_interest"]:
        diff = res_ava["total_interest"] - res_snow["total_interest"]
        lines.append(f" * RECOMMENDATION: Snowball beats Avalanche by {diff:,.2f} {currency}.")
    else:
        lines.append(" * RECOMMENDATION: Avalanche and Snowball yield identical total interest.")

    lines.append("=" * 64)
    lines.append("")
    return "\n".join(lines)


def plot_monthly_payments(results, budget, currency, output_path):
    strategy_labels = {
        "baseline": "Baseline (Minimums)",
        "avalanche": "Avalanche (High Interest)",
        "snowball": "Snowball (Low Balance)",
    }
    fig, ax = plt.subplots(figsize=(10, 6))
    for res in results:
        months = list(range(1, len(res["monthly_payments"]) + 1))
        ax.plot(months, res["monthly_payments"], label=strategy_labels[res["strategy"]], linewidth=2)
    ax.axhline(budget, color="gray", linestyle="--", linewidth=1.2, label=f"Monthly Budget ({budget:,.0f} {currency})")
    ax.set_xlabel("Month")
    ax.set_ylabel(f"Total Monthly Payment ({currency})")
    ax.set_title("Monthly Payment Trajectories by Strategy")
    ax.legend(loc="upper right")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    print(f"Chart saved to {os.path.normpath(output_path)}")


def plot_allocation_chart(res, budget, currency, output_path, title):
    months = list(range(1, len(res["loan_payments_by_month"]) + 1))
    data = np.array(res["loan_payments_by_month"])
    fig, ax = plt.subplots(figsize=(10, 6))
    ax.stackplot(months, data.T, labels=res["loan_names"], alpha=0.85)
    ax.axhline(budget, color="gray", linestyle="--", linewidth=1.2, label=f"Monthly Budget ({budget:,.0f} {currency})")
    ax.set_xlabel("Month")
    ax.set_ylabel(f"Monthly Payment ({currency})")
    ax.set_title(title)
    ax.legend(loc="upper right")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    print(f"Chart saved to {os.path.normpath(output_path)}")


def export_payment_schedule(res, output_path):
    schedule = pd.DataFrame(res["loan_payments_by_month"], columns=res["loan_names"])
    schedule.insert(0, "Month", [f"Month {i + 1}" for i in range(len(schedule))])
    schedule.to_csv(output_path, index=False)
    print(f"Schedule saved to {os.path.normpath(output_path)}")


def main():
    parser = argparse.ArgumentParser(description="Fixed-Installment Loan Repayment Optimizer.")
    parser.add_argument("--file", required=True, help="Path to normalized loan portfolio CSV")
    parser.add_argument("--budget", type=float, required=True, help="Total monthly repayment budget")
    parser.add_argument("--currency", default="USD", help="Currency label for reports/charts (default: USD)")
    parser.add_argument("--output-dir", default="loan_outputs", help="Directory for output artifacts")
    args = parser.parse_args()

    try:
        df = pd.read_csv(args.file)
        validate_inputs(df, args.budget, args.file)
    except Exception as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    res_base = calculate_amortization(df, args.budget, strategy="baseline")
    res_ava = calculate_amortization(df, args.budget, strategy="avalanche")
    res_snow = calculate_amortization(df, args.budget, strategy="snowball")

    report = build_report(args.budget, args.currency, res_base, res_ava, res_snow)
    print(report)

    output_dir = os.path.abspath(args.output_dir)
    os.makedirs(output_dir, exist_ok=True)

    report_path = os.path.join(output_dir, "optimization_report.txt")
    with open(report_path, "w", encoding="utf-8") as fh:
        fh.write(report)
    print(f"Report saved to {os.path.normpath(report_path)}")

    plot_monthly_payments([res_base, res_ava, res_snow], args.budget, args.currency,
                          os.path.join(output_dir, "comparison_chart.png"))
    plot_allocation_chart(res_base, args.budget, args.currency,
                          os.path.join(output_dir, "baseline_allocation.png"),
                          "Baseline: Monthly Payments to Each Debt")
    plot_allocation_chart(res_ava, args.budget, args.currency,
                          os.path.join(output_dir, "avalanche_allocation.png"),
                          "Avalanche: Monthly Payments to Each Debt")
    plot_allocation_chart(res_snow, args.budget, args.currency,
                          os.path.join(output_dir, "snowball_allocation.png"),
                          "Snowball: Monthly Payments to Each Debt")

    export_payment_schedule(res_base, os.path.join(output_dir, "baseline_schedule.csv"))
    export_payment_schedule(res_ava, os.path.join(output_dir, "avalanche_schedule.csv"))
    export_payment_schedule(res_snow, os.path.join(output_dir, "snowball_schedule.csv"))


if __name__ == "__main__":
    main()
