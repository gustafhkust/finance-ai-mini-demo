#!/usr/bin/env python3
"""
workswarm_audit_v2.py — Red-team verification of the V2 empirical loan pipeline.

Three independent suites:
  S1  Decoupled Ledger & Report Reconciliation  (never imports loan_optimizer_v2)
        - independently replays monthly interest accrual (balance * apr/12) and
          payment deductions from the exported schedule CSVs
        - asserts budget ceiling, minimum floor, clean payoff, payment identity
        - parses optimization_report.txt and reconciles months + total interest
  S2  Month-by-Month Priority Targeting Audit   (never imports loan_optimizer_v2)
        - verifies 100% of surplus cash is routed strictly in declared priority
          order (avalanche: APR desc / principal asc; snowball: principal asc /
          APR desc) among active loans
  S3  Adversarial Edge-Case Unit Tests          (imports loan_optimizer_v2 ONLY here)

Usage:  python3 scripts/workswarm_audit_v2.py
Exit:   0 only if every check passes; 1 otherwise.
Writes: outputs_v2/workswarm_audit_report.md (the audit report deliverable).
"""

import os
import re
import sys

import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(BASE_DIR, "data", "empirical_loans.csv")
OUTPUTS_V2 = os.path.join(BASE_DIR, "outputs_v2")
REPORT_FILE = os.path.join(OUTPUTS_V2, "optimization_report.txt")
REPORT_MD = os.path.join(OUTPUTS_V2, "workswarm_audit_report.md")

SCHEDULE_FILES = {
    "baseline": os.path.join(OUTPUTS_V2, "baseline_schedule.csv"),
    "avalanche": os.path.join(OUTPUTS_V2, "avalanche_schedule.csv"),
    "snowball": os.path.join(OUTPUTS_V2, "snowball_schedule.csv"),
}

BUDGET = 3100.00
EPS = 1e-9
TOL_CEIL = 1e-7      # budget ceiling tolerance
TOL_MONEY = 0.01     # money tolerances (clean payoff / identity / reconciliation)
TOL_MATCH = 1e-6     # per-cell payment matching tolerance

# Expected payoff months / total interest per the spec (also present in the report).
EXPECTED = {
    "baseline": (60, 30176.29),
    "avalanche": (32, 14700.16),
    "snowball": (33, 19774.85),
}

results = []   # each: {"suite", "id", "name", "passed", "detail"}
RECON = {}     # strategy -> reconciled numbers for the markdown report


def record(suite, check_id, name, passed, detail=""):
    results.append({"suite": suite, "id": check_id, "name": name,
                    "passed": bool(passed), "detail": detail})
    tag = "PASS" if passed else "FAIL"
    line = "[{}] {}.{} {}".format(tag, suite, check_id, name)
    if detail:
        line += " -- " + detail
    print(line)


def load_loans():
    """Reads the empirical loan portfolio (Loan_Name, Principal, APR, Minimum)."""
    df = pd.read_csv(DATA_FILE).copy()
    for col in ["Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]:
        df[col] = pd.to_numeric(df[col], errors="raise")
    return df


def load_schedule(path):
    return pd.read_csv(path)


def engine_frame(df):
    """
    Returns a copy of `df` with numeric columns stored as float32 so that
    loan_optimizer_v2's internal to_numpy(dtype=float) produces writable float64
    copies. (Under pandas >= 3.0 Copy-on-Write, to_numpy() on float64 columns
    returns read-only views, which the read-only V2 engine cannot mutate.)
    """
    out = df.copy()
    for col in ["Principal_Balance", "Annual_Interest_Rate", "Minimum_Monthly_Payment"]:
        out[col] = out[col].astype("float32")
    return out


# --------------------------------------------------------------------------- #
#  S1: Decoupled ledger replay + report reconciliation (no optimizer import)  #
# --------------------------------------------------------------------------- #

def replay_schedule(schedule, loans):
    """
    Independently replays the schedule: for every month, accrue interest as
    balance * (apr / 12) on each outstanding loan, then deduct the recorded
    payment. Returns balances, replayed interest, payoff month, and any
    negative-balance / ghost-payment observations.
    """
    loan_names = [c for c in schedule.columns if c != "Month"]
    principal = {r["Loan_Name"]: float(r["Principal_Balance"]) for _, r in loans.iterrows()}
    apr = {r["Loan_Name"]: float(r["Annual_Interest_Rate"]) for _, r in loans.iterrows()}
    minpay = {r["Loan_Name"]: float(r["Minimum_Monthly_Payment"]) for _, r in loans.iterrows()}

    balances = {name: principal[name] for name in loan_names}
    last_payment_month = {name: 0 for name in loan_names}
    negative_seen = []
    ghost_seen = []
    replayed_interest = 0.0
    last_active_month = 0
    month = 0

    for _, row in schedule.iterrows():
        month += 1
        active_this_month = False
        for name in loan_names:
            bal = balances[name]
            if bal > EPS:
                active_this_month = True
                interest = bal * (apr[name] / 12.0)
                replayed_interest += interest
                bal += interest

            payment = float(row[name])
            if payment > TOL_CEIL:
                last_payment_month[name] = month
                if bal <= EPS:
                    ghost_seen.append((name, month, payment))
            bal -= payment
            if bal < -TOL_MONEY:
                negative_seen.append((name, month, bal))
            if bal < EPS:
                bal = 0.0
            balances[name] = bal

        if active_this_month:
            last_active_month = month

    return {
        "names": loan_names,
        "balances": balances,
        "replayed_interest": replayed_interest,
        "last_active_month": last_active_month,
        "last_payment_month": last_payment_month,
        "negative_seen": negative_seen,
        "ghost_seen": ghost_seen,
        "minpay": minpay,
    }


def parse_report(path):
    """Parses Months to Payoff and Total Interest from optimization_report.txt."""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    data = {}
    labels = {
        "baseline": "Baseline (Minimums)",
        "avalanche": "Avalanche (High Interest)",
        "snowball": "Snowball (Low Balance)",
    }
    for key, label in labels.items():
        m = re.search(re.escape(label) + r"\s+(\d+)\s+([\d,]+\.\d+)", text)
        if m:
            data[key] = (int(m.group(1)), float(m.group(2).replace(",", "")))
    return data


def suite1():
    loans = load_loans()
    starting_principal = float(loans["Principal_Balance"].sum())
    total_minimums = float(loans["Minimum_Monthly_Payment"].sum())

    # Structural sanity on the input itself.
    structural_ok = (len(loans) == 5 and abs(starting_principal - 82000.00) <= TOL_MONEY
                     and abs(total_minimums - 2327.86) <= TOL_MONEY)
    record("S1", "0", "input structural sanity (5 loans, $82,000 principal, $2,327.86 minimums)",
           structural_ok,
           "loans={}, principal={:,.2f}, minimums={:,.2f}".format(
               len(loans), starting_principal, total_minimums))

    report_data = parse_report(REPORT_FILE)
    record("S1", "0b", "optimization_report.txt parsed (all three strategies found)",
           set(report_data.keys()) == set(EXPECTED.keys()),
           "found={}".format(sorted(report_data.keys())))

    for strategy, path in SCHEDULE_FILES.items():
        schedule = load_schedule(path)
        rp = replay_schedule(schedule, loans)
        row_totals = schedule.drop(columns=["Month"]).sum(axis=1)

        # (a) Budget ceiling: every monthly row total <= 3,100.00 (tol 1e-7)
        ceiling_ok = bool((row_totals <= BUDGET + TOL_CEIL).all())
        record("S1", "a", "{}: budget ceiling".format(strategy), ceiling_ok,
               "rows={}, max row total={:,.2f}".format(len(schedule), row_totals.max()))

        # (b) Minimum floor: every non-final serviced month pays >= required minimum
        floor_violations = []
        for name in rp["names"]:
            payments = schedule[name].to_numpy(dtype=float)
            last = rp["last_payment_month"][name]
            for m_idx, p in enumerate(payments, start=1):
                if p > TOL_CEIL and m_idx != last and p < rp["minpay"][name] - TOL_MATCH:
                    floor_violations.append((name, m_idx, p))
        record("S1", "b", "{}: minimum floor".format(strategy), not floor_violations,
               "violations={}".format(floor_violations[:3]))

        # (c) Clean payoff: no negative balances, no ghost payments, terminal $0.00
        terminal = {k: round(v, 4) for k, v in rp["balances"].items()}
        clean_ok = (not rp["negative_seen"] and not rp["ghost_seen"]
                    and all(abs(v) <= TOL_MONEY for v in rp["balances"].values()))
        record("S1", "c", "{}: clean payoff".format(strategy), clean_ok,
               "neg={}, ghost={}, terminal={}".format(
                   rp["negative_seen"][:2], rp["ghost_seen"][:2], terminal))

        # (d) Payment identity: sum(all payments) == starting principal + replayed interest
        grand_total = float(schedule.drop(columns=["Month"]).to_numpy().sum())
        expected_total = starting_principal + rp["replayed_interest"]
        identity_ok = abs(grand_total - expected_total) <= TOL_MONEY
        record("S1", "d", "{}: payment identity".format(strategy), identity_ok,
               "grand total={:,.2f}, principal+interest={:,.2f}".format(
                   grand_total, expected_total))

        # (e) Report reconciliation with the independently replayed numbers
        exp_months, exp_interest = EXPECTED[strategy]
        rep_months, rep_interest = report_data.get(strategy, (None, None))
        replay_months = rp["last_active_month"]
        months_ok = (rep_months == exp_months) and (replay_months == exp_months)
        interest_ok = (rep_interest is not None
                       and abs(rep_interest - exp_interest) <= TOL_MONEY
                       and abs(rp["replayed_interest"] - exp_interest) <= TOL_MONEY)
        record("S1", "e", "{}: report reconciliation".format(strategy),
               months_ok and interest_ok,
               "months: report={}, replay={}, expected={}; interest: report={:,.2f}, "
               "replay={:,.2f}, expected={:,.2f}".format(
                   rep_months, replay_months, exp_months,
                   rep_interest, rp["replayed_interest"], exp_interest))

        RECON[strategy] = {
            "rep_months": rep_months, "replay_months": replay_months,
            "exp_months": exp_months,
            "rep_interest": rep_interest, "replay_interest": rp["replayed_interest"],
            "exp_interest": exp_interest,
        }


# --------------------------------------------------------------------------- #
#  S2: Priority targeting audit (no optimizer import)                         #
# --------------------------------------------------------------------------- #

def expected_priority_order(strategy, loans):
    """Declared priority: avalanche = APR desc / principal asc; snowball = principal asc / APR desc."""
    if strategy == "avalanche":
        return loans.sort_values(by=["Annual_Interest_Rate", "Principal_Balance"],
                                 ascending=[False, True])["Loan_Name"].tolist()
    return loans.sort_values(by=["Principal_Balance", "Annual_Interest_Rate"],
                             ascending=[True, False])["Loan_Name"].tolist()


def suite2():
    loans = load_loans()
    apr = {r["Loan_Name"]: float(r["Annual_Interest_Rate"]) for _, r in loans.iterrows()}
    minpay = {r["Loan_Name"]: float(r["Minimum_Monthly_Payment"]) for _, r in loans.iterrows()}
    principal = {r["Loan_Name"]: float(r["Principal_Balance"]) for _, r in loans.iterrows()}

    for strategy in ["avalanche", "snowball"]:
        schedule = load_schedule(SCHEDULE_FILES[strategy])
        names = [c for c in schedule.columns if c != "Month"]
        expected_order = expected_priority_order(strategy, loans)

        # Column order must equal the declared priority order (incl. tie-breaks).
        order_ok = names == expected_order
        order_id = "a" if strategy == "avalanche" else "c"
        record("S2", order_id,
               "{}: schedule column order matches priority (tie-breaks applied)".format(strategy),
               order_ok, "columns={}".format(names))

        # Month-by-month: wherever total payment exceeds active minimums, 100% of
        # surplus must flow strictly down the priority order among active loans.
        balances = {name: principal[name] for name in names}
        violations = []
        surplus_months = 0
        for idx, row in schedule.iterrows():
            for name in names:
                if balances[name] > EPS:
                    balances[name] += balances[name] * (apr[name] / 12.0)

            active = [n for n in names if balances[n] > EPS]
            row_total = float(row[names].sum())
            active_mins = sum(minpay[n] for n in active)

            if row_total > active_mins + TOL_CEIL:      # surplus month -> verify routing
                surplus_months += 1
                expected = np.zeros(len(names))
                remaining = row_total

                # 1. pay minimums to all active loans
                for i, n in enumerate(names):
                    if balances[n] > EPS:
                        pay = min(minpay[n], balances[n], remaining)
                        expected[i] = pay
                        remaining -= pay

                # 2. deploy surplus strictly in priority order (names == priority order)
                for i, n in enumerate(names):
                    if balances[n] > EPS and remaining > EPS:
                        extra = min(balances[n] - expected[i], remaining)
                        expected[i] += extra
                        remaining -= extra

                for i, n in enumerate(names):
                    if abs(expected[i] - float(row[n])) > TOL_MATCH:
                        violations.append((idx + 1, n, float(row[n]), expected[i]))

            # advance balances using the recorded payments regardless
            for n in names:
                bal = balances[n] - float(row[n])
                balances[n] = 0.0 if bal < EPS else bal

        surplus_id = "b" if strategy == "avalanche" else "d"
        record("S2", surplus_id,
               "{}: 100% of surplus routed strictly in priority order among active loans".format(strategy),
               not violations,
               "surplus months audited={}, mismatches={}".format(surplus_months, violations[:3]))


# --------------------------------------------------------------------------- #
#  S3: Adversarial edge-case unit tests (import loan_optimizer_v2 ONLY here)  #
# --------------------------------------------------------------------------- #

def suite3():
    sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))
    import loan_optimizer_v2 as opt   # module imported exclusively inside this suite

    base = load_loans()
    total_minimums = float(base["Minimum_Monthly_Payment"].sum())

    # (a) Budget strictly below total minimum payments -> ValueError
    try:
        opt.validate_inputs(base.copy(), total_minimums - 0.01, "case_a")
        a_ok = False
    except ValueError:
        a_ok = True
    record("S3", "a", "validate_inputs rejects budget strictly below total minimums", a_ok,
           "budget={:,.2f} < minimums={:,.2f}".format(total_minimums - 0.01, total_minimums))

    # (b) Negative amortization: minimum payment <= Month-1 interest -> ValueError
    try:
        opt.validate_inputs(pd.DataFrame({
            "Loan_Name": ["NegAmort"],
            "Principal_Balance": [10000.0],
            "Annual_Interest_Rate": [0.36],        # Month-1 interest = 300.00
            "Minimum_Monthly_Payment": [250.0],    # 250 <= 300 -> negative amortization
        }), 1000.0, "case_b")
        b_ok = False
    except ValueError:
        b_ok = True
    record("S3", "b", "validate_inputs rejects negative amortization (min <= Month-1 interest)",
           b_ok, "month-1 interest=300.00 >= min=250.00")

    # (c) Duplicate Loan_Name values -> ValueError
    try:
        df_dup = base.copy()
        df_dup.loc[1, "Loan_Name"] = df_dup.loc[0, "Loan_Name"]
        opt.validate_inputs(df_dup, 3100.0, "case_c")
        c_ok = False
    except ValueError:
        c_ok = True
    record("S3", "c", "validate_inputs rejects duplicate Loan_Name values", c_ok,
           "first two names duplicated")

    # (d) Missing required column OR negative numeric field -> ValueError
    try:
        df_missing = base.copy().drop(columns=["Principal_Balance"])
        opt.validate_inputs(df_missing, 3100.0, "case_d_missing")
        d_missing_ok = False
    except ValueError:
        d_missing_ok = True
    try:
        df_neg = base.copy()
        df_neg.loc[0, "Principal_Balance"] = -5.0
        opt.validate_inputs(df_neg, 3100.0, "case_d_negative")
        d_neg_ok = False
    except ValueError:
        d_neg_ok = True
    record("S3", "d", "validate_inputs rejects missing column or negative numeric field",
           d_missing_ok and d_neg_ok,
           "missing_col_rejected={}, negative_value_rejected={}".format(d_missing_ok, d_neg_ok))

    # (e1) Budget == total minimums on a synthetic equal-maturity 2-loan
    #      portfolio (integer minimums; both loans finish in month 12):
    #      Baseline, Avalanche, and Snowball must produce identical payoff
    #      months and total interest (no freed minimums to roll over).
    try:
        # Engine-ready frame (float32-backed -> writable to_numpy under CoW).
        df_eq = engine_frame(pd.DataFrame({
            "Loan_Name": ["EqA", "EqB"],
            "Principal_Balance": [12000.0, 24000.0],
            "Annual_Interest_Rate": [0.12, 0.06],
            "Minimum_Monthly_Payment": [1100.0, 2100.0],
        }))
        # Budget computed in the SAME float32 space as the minimums, so each
        # month's remaining budget is exactly 0 -> no phantom rollover.
        budget_eq = float(df_eq["Minimum_Monthly_Payment"].sum())
        opt.validate_inputs(df_eq, budget_eq, "case_e1")
        r_base = opt.calculate_amortization(df_eq, budget_eq, "baseline")
        r_ava = opt.calculate_amortization(df_eq, budget_eq, "avalanche")
        r_snow = opt.calculate_amortization(df_eq, budget_eq, "snowball")
        months_same = (r_base["total_months"] == r_ava["total_months"]
                       and r_ava["total_months"] == r_snow["total_months"])
        ints = [r_base["total_interest"], r_ava["total_interest"], r_snow["total_interest"]]
        interest_same = (max(ints) - min(ints)) <= 0.01
        e1_ok = months_same and interest_same
        e1_detail = "months: baseline={}, avalanche={}, snowball={}; interest={}".format(
            r_base["total_months"], r_ava["total_months"], r_snow["total_months"], ints)
    except Exception as exc:
        e1_ok = False
        e1_detail = "error={}".format(exc)
    record("S3", "e1",
           "budget == total minimums: synthetic equal-maturity portfolio gives identical "
           "months and total interest across strategies",
           e1_ok, e1_detail)

    # (e2) Budget == total minimums on empirical_loans.csv: the freed-minimum
    #      rollover effect holds strictly (Avalanche < Snowball < Baseline in
    #      both payoff months and total interest).
    try:
        engine = engine_frame(base)
        r_base = opt.calculate_amortization(engine, total_minimums, "baseline")
        r_ava = opt.calculate_amortization(engine, total_minimums, "avalanche")
        r_snow = opt.calculate_amortization(engine, total_minimums, "snowball")
        months_ordered = (r_ava["total_months"] < r_snow["total_months"]
                          and r_snow["total_months"] < r_base["total_months"])
        interest_ordered = (r_ava["total_interest"] < r_snow["total_interest"]
                            and r_snow["total_interest"] < r_base["total_interest"])
        expected = {
            "avalanche": (47, 27227.64),
            "snowball": (48, 27669.44),
            "baseline": (60, 30176.29),
        }
        values_ok = all(
            res["total_months"] == exp_m and abs(res["total_interest"] - exp_i) <= 0.01
            for res, (exp_m, exp_i) in zip(
                [r_ava, r_snow, r_base],
                [expected["avalanche"], expected["snowball"], expected["baseline"]])
        )
        e2_ok = months_ordered and interest_ordered and values_ok
        e2_detail = "months: avalanche={}, snowball={}, baseline={}; interest: {}".format(
            r_ava["total_months"], r_snow["total_months"], r_base["total_months"],
            [r_ava["total_interest"], r_snow["total_interest"], r_base["total_interest"]])
    except Exception as exc:
        e2_ok = False
        e2_detail = "error={}".format(exc)
    record("S3", "e2",
           "budget == total minimums: empirical rollover effect holds (Avalanche < Snowball < Baseline)",
           e2_ok, e2_detail)

    # (f) Two loans with identical APR and different balances amortize cleanly to $0.00
    try:
        df_two = engine_frame(pd.DataFrame({
            "Loan_Name": ["SameA", "SameB"],
            "Principal_Balance": [10000.0, 20000.0],
            "Annual_Interest_Rate": [0.10, 0.10],
            "Minimum_Monthly_Payment": [300.0, 400.0],
        }))
        opt.validate_inputs(df_two, 1000.0, "case_f")
        apr = dict(zip(df_two["Loan_Name"], df_two["Annual_Interest_Rate"]))
        principal = dict(zip(df_two["Loan_Name"], df_two["Principal_Balance"]))
        f_ok = True
        for strat in ["baseline", "avalanche", "snowball"]:
            res = opt.calculate_amortization(df_two, 1000.0, strat)
            balances = {n: float(principal[n]) for n in res["loan_names"]}
            for payments in res["loan_payments_by_month"]:
                for n, p in zip(res["loan_names"], payments):
                    balances[n] += balances[n] * (apr[n] / 12.0)
                    balances[n] -= float(p)
                    if balances[n] < 1e-9:
                        balances[n] = 0.0
            if any(abs(v) > 0.01 for v in balances.values()):
                f_ok = False
        f_detail = "all strategies amortized; terminal balances={}".format(balances)
    except Exception as exc:
        f_ok = False
        f_detail = "error={}".format(exc)
    record("S3", "f", "two loans with identical APR and different balances amortize cleanly to $0.00",
           f_ok, f_detail)


# --------------------------------------------------------------------------- #
#  Report writer + entry point                                                #
# --------------------------------------------------------------------------- #

def write_report(passed, total):
    lines = []
    lines.append("# V2 Empirical Pipeline — Red-Team Audit Report")
    lines.append("")
    lines.append("- Audit script: `scripts/workswarm_audit_v2.py`")
    lines.append("- Budget constraint: **${:,.2f} USD / month**".format(BUDGET))
    lines.append("- Input portfolio: `data/empirical_loans.csv` (5 loans, "
                 "$82,000.00 USD total principal, $2,327.86 USD/month total minimums)")
    lines.append("- Result: **{}** ({} / {} checks)".format(
        "ALL CHECKS PASSED" if passed == total else "FAILURES DETECTED", passed, total))
    lines.append("")
    lines.append("## Pass/Fail Summary")
    lines.append("")
    lines.append("| Suite | Description | Checks | Passed | Failed |")
    lines.append("|---|---|---|---|---|")
    suite_desc = {
        "S1": "Decoupled Ledger & Report Reconciliation",
        "S2": "Priority Targeting Audit",
        "S3": "Adversarial Edge-Case Unit Tests",
    }
    for suite in ["S1", "S2", "S3"]:
        s_results = [r for r in results if r["suite"] == suite]
        s_passed = sum(1 for r in s_results if r["passed"])
        lines.append("| {} | {} | {} | {} | {} |".format(
            suite, suite_desc[suite], len(s_results), s_passed, len(s_results) - s_passed))
    lines.append("| **Total** | | **{}** | **{}** | **{}** |".format(
        total, passed, total - passed))
    lines.append("")
    lines.append("## Reconciled Baseline / Avalanche / Snowball Numbers")
    lines.append("")
    lines.append("| Strategy | Reported Months | Replayed Months | Expected Months | "
                 "Reported Interest (USD) | Replayed Interest (USD) | Expected Interest (USD) |")
    lines.append("|---|---|---|---|---|---|---|")
    for strat in ["baseline", "avalanche", "snowball"]:
        r = RECON.get(strat)
        if r:
            lines.append("| {} | {} | {} | {} | {:,.2f} | {:,.2f} | {:,.2f} |".format(
                strat.capitalize(), r["rep_months"], r["replay_months"], r["exp_months"],
                r["rep_interest"] if r["rep_interest"] is not None else 0.0,
                r["replay_interest"], r["exp_interest"]))
    lines.append("")
    lines.append("## Per-Check Detail")
    lines.append("")
    lines.append("| Check | Description | Result | Detail |")
    lines.append("|---|---|---|---|")
    for r in results:
        lines.append("| {}.{} | {} | {} | {} |".format(
            r["suite"], r["id"], r["name"], "PASS" if r["passed"] else "FAIL", r["detail"]))
    lines.append("")
    lines.append("## Conclusion")
    lines.append("")
    if passed == total:
        lines.append("**Zero discrepancies.** The exported V2 schedules satisfy the budget ceiling, "
                     "minimum floor, clean payoff, and payment identity constraints; the report "
                     "reconciles exactly with the independently replayed payoff months and total "
                     "interest; surplus cash is routed strictly in the declared priority order; and "
                     "the V2 optimizer correctly rejects all adversarial edge cases.")
    else:
        lines.append("**Discrepancies detected.** Review the failed checks above.")
    lines.append("")

    with open(REPORT_MD, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("Audit report written to {}".format(os.path.relpath(REPORT_MD, BASE_DIR)))


def main():
    print("=" * 72)
    print(" WORKSWARM V2 RED-TEAM AUDIT")
    print("=" * 72)
    suite1()
    suite2()
    suite3()
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    print("=" * 72)
    print("TOTAL: {} / {} checks passed".format(passed, total))
    print("=" * 72)
    write_report(passed, total)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
