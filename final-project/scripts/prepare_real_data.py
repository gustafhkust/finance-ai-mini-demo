import argparse
import os
import sys
import pandas as pd

RAW_COLS = ["loan_amnt", "int_rate", "installment", "grade", "purpose", "term"]


def prepare_empirical_portfolio(input_path, output_path, n_loans=5, seed=42):
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input file not found: '{input_path}'")

    df = pd.read_csv(input_path, usecols=RAW_COLS, low_memory=False)
    raw_count = len(df)

    # Defensive string cleanup if int_rate contains '%' in any rows
    if df["int_rate"].dtype == object:
        df["int_rate"] = df["int_rate"].astype(str).str.replace("%", "", regex=False).str.strip()

    for col in ["loan_amnt", "int_rate", "installment"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    clean = df.dropna(subset=["loan_amnt", "int_rate", "installment", "grade", "purpose"]).copy()
    clean = clean[
        (clean["loan_amnt"] > 0) &
        (clean["int_rate"] > 0) &
        (clean["installment"] > 0)
    ].copy()

    # Convert percentage APR (e.g., 13.99) to decimal (0.1399)
    clean["Annual_Interest_Rate"] = clean["int_rate"] / 100.0

    # Guardrail: installment must exceed Month-1 interest to guarantee convergence
    month1_interest = clean["loan_amnt"] * (clean["Annual_Interest_Rate"] / 12.0)
    clean = clean[clean["installment"] > month1_interest * 1.05].copy()
    clean_count = len(clean)

    if clean_count < n_loans:
        raise ValueError(f"Only {clean_count} valid loans available; cannot sample {n_loans}.")

    # Deterministically sample 1 loan per distinct purpose for a realistic household mix
    shuffled = clean.sample(frac=1.0, random_state=seed)
    sampled = shuffled.drop_duplicates(subset=["purpose"]).head(n_loans).copy()
    if len(sampled) < n_loans:
        remaining = shuffled.drop(index=sampled.index).head(n_loans - len(sampled))
        sampled = pd.concat([sampled, remaining], ignore_index=True)

    # Build guaranteed-unique Loan_Name labels
    names = []
    seen = {}
    for _, row in sampled.iterrows():
        purpose_label = str(row["purpose"]).replace("_", " ").title()
        base = f"{purpose_label} (Grade {str(row['grade']).strip()})"
        count = seen.get(base, 0) + 1
        seen[base] = count
        names.append(base if count == 1 else f"{base} #{count}")

    portfolio = pd.DataFrame({
        "Loan_Name": names,
        "Principal_Balance": sampled["loan_amnt"].round(2).to_numpy(),
        "Annual_Interest_Rate": sampled["Annual_Interest_Rate"].round(6).to_numpy(),
        "Minimum_Monthly_Payment": sampled["installment"].round(2).to_numpy(),
    })

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    portfolio.to_csv(output_path, index=False)

    total_principal = portfolio["Principal_Balance"].sum()
    total_mins = portfolio["Minimum_Monthly_Payment"].sum()
    suggested_budget = int(round((total_mins * 1.35) / 100.0) * 100)

    print(f"Loaded {raw_count:,} raw rows -> {clean_count:,} valid loans after cleaning.")
    print(f"Saved {len(portfolio)}-loan empirical portfolio to: {output_path}\n")
    print(portfolio.to_string(index=False))
    print(f"\nTotal Principal:      ${total_principal:,.2f} USD")
    print(f"Total Minimums:       ${total_mins:,.2f} USD/month")
    print(f"Suggested Test Budget: ${suggested_budget:,} USD/month (~1.35x minimums)")


def main():
    parser = argparse.ArgumentParser(description="Clean Lending Club slice into an empirical loan portfolio CSV.")
    parser.add_argument("--input", default="data/lending_club_10k.csv", help="Path to raw Lending Club CSV slice")
    parser.add_argument("--output", default="data/empirical_loans.csv", help="Path for cleaned portfolio CSV")
    parser.add_argument("--n-loans", type=int, default=5, help="Number of loans to sample (default: 5)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility (default: 42)")
    args = parser.parse_args()

    try:
        prepare_empirical_portfolio(args.input, args.output, args.n_loans, args.seed)
    except Exception as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()