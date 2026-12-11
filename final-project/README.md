# Multi-Loan Repayment Optimizer (`loan-repayment-optimizer`)

A reusable **WorkSwarm Agent Skill** and deterministic Python optimization pipeline for multi-loan debt repayment planning, built for **IEDA 4000H — Optimization in Financial Engineering (HKUST, Autumn 2026)** and the [openJiuwen / JiuwenSwarm](https://github.com/openJiuwen-ai/jiuwenswarm) ecosystem.

## Finance User, Task, and Supported Scope
* **User & Task:** Individual borrowers managing multiple simultaneous liabilities (credit cards, student loans, installment loans) who want to allocate a fixed monthly budget to minimize total cumulative interest.
* **Method:** Decouples natural-language orchestration (WorkSwarm) from deterministic math (Python). Computes and compares three repayment policies under identical budget and minimum-payment constraints:
  1. **Debt Avalanche (Optimal):** Pays mandatory minimums first, then directs 100% of monthly surplus to the highest-APR loan.
  2. **Debt Snowball (Behavioral Benchmark):** Directs monthly surplus to the lowest remaining principal balance.
  3. **Minimum-Only Baseline:** Pays only contractual minimums each month.
* **Supported Scope:** Fixed nominal APRs, constant monthly budget $C$, monthly compounding, and no prepayment penalties or tax adjustments.

## Required Software and Environment Setup
* **Python:** 3.12 or newer
* **Agent Platform:** WorkSwarm ([openJiuwen / JiuwenSwarm](https://github.com/openJiuwen-ai/jiuwenswarm))

From `final-project/`, create and activate a virtual environment, then install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Repository Structure

```text
final-project/
├── README.md
├── requirements.txt
├── data/
│   ├── synthetic_loans.csv        # Synthetic multi-loan test portfolio
│   ├── empirical_loans.csv        # Empirical loan portfolio subset
│   ├── lending_club_10k.csv       # Public Lending Club sample subset
│   └── fresh_case_eur.csv         # Fresh EUR-denominated self-reproduction case
├── scripts/
│   ├── prepare_real_data.py       # Data preparation for empirical loan inputs
│   ├── loan_optimizer.py          # v1 multi-loan optimization pipeline
│   ├── loan_optimizer_v2.py       # v2 multi-loan optimization & charting pipeline
│   ├── verify_cashflow.py         # v1 independent schedule & cash-flow verifier
│   ├── verify_cashflow_v2.py      # v2 independent schedule & cash-flow verifier
│   └── workswarm_audit_v2.py      # Automated WorkSwarm audit suite
├── skills/
│   └── loan-repayment-optimizer/
│       ├── SKILL.md               # Reusable WorkSwarm Skill specification
│       ├── examples/
│       │   └── sample_loans.csv   # Minimal example input portfolio
│       └── scripts/
│           ├── optimize_loans.py  # Packaged Skill optimization script
│           └── verify_schedules.py# Packaged Skill independent verifier
├── outputs/                       # v1 generated schedules, report, and charts
└── outputs_v2/                    # v2 verified schedules, audit report, and charts
```

## Input Files, Units, and Data Sources
* **Fields & Units:** Input CSVs define each loan's identifier, starting principal balance (USD in default cases, EUR in `data/fresh_case_eur.csv`), nominal annual percentage rate (APR), and required monthly minimum payment.
* **Sources:** Includes lightweight synthetic test portfolios (`synthetic_loans.csv`, `examples/sample_loans.csv`), a fresh EUR validation portfolio (`fresh_case_eur.csv`), and cleaned public Lending Club sample subsets (`lending_club_10k.csv`, `empirical_loans.csv`).

## How to Start

### Option 1: Run as a Reusable WorkSwarm Skill (Recommended)
1. In the WorkSwarm Skills interface, import the absolute path to `final-project/skills/loan-repayment-optimizer/` (or its `SKILL.md`) and confirm the Skill is enabled.
2. Start a fresh conversation and provide a loan CSV (e.g., `skills/loan-repayment-optimizer/examples/sample_loans.csv` or `data/fresh_case_eur.csv`) along with your monthly budget.
3. Follow `skills/loan-repayment-optimizer/SKILL.md`: WorkSwarm parses the inputs, runs `scripts/optimize_loans.py`, audits the schedules with `scripts/verify_schedules.py`, and reports verified savings only after all checks pass.

### Option 2: Run Scripts Directly from Terminal
From `final-project/` with `.venv` activated:

```bash
# Packaged Skill scripts
python skills/loan-repayment-optimizer/scripts/optimize_loans.py --help
python skills/loan-repayment-optimizer/scripts/verify_schedules.py --help

# Project v2 optimization, verification, and audit scripts
python scripts/loan_optimizer_v2.py
python scripts/verify_cashflow_v2.py
python scripts/workswarm_audit_v2.py
```

## Output Files and What They Mean (`outputs_v2/`)
* `optimization_report.txt` — Summary comparing total interest paid, interest saved, and months to payoff across Avalanche, Snowball, and Minimum-Only.
* `avalanche_schedule.csv`, `snowball_schedule.csv`, `baseline_schedule.csv` — Month-by-month amortization tables.
* `comparison_chart.png` & `*_allocation.png` — Visual comparisons of cumulative interest cost and monthly allocations.
* `workswarm_audit_report.md` — Structured audit record from the v2 validation workflow.

## Verification and Fresh-Case Reproducibility
* **Independent Checks:** `verify_schedules.py` and `verify_cashflow_v2.py` independently re-simulate monthly interest accrual, principal conservation, minimum-payment compliance, monthly budget caps, and zero terminal balances.
* **Fresh-Run Validation (Self-Reproduction):** Reproducibility outside the original USD development scenarios was verified in a clean run on `data/fresh_case_eur.csv` (EUR-denominated portfolio), passing optimization and independent verification without code modification.

## Known Failures and Limitations
* **Infeasible Budgets:** If the monthly budget is below the sum of contractual minimums, the solver raises an infeasible-budget error rather than underpaying minimums.
* **Model Scope:** Assumes fixed nominal APRs, constant monthly budget, monthly compounding, and no prepayment penalties, refinancing fees, or tax adjustments.
* **Path Assumptions:** Commands assume execution from `final-project/` (or relative to the loaded Skill directory in WorkSwarm).

## Reused Work, AI Assistance, Attribution, and License
* **Ecosystem & Reused Work:** Built on the IEDA 4000H WorkSwarm classroom setup and Skill packaging workflow for [openJiuwen / JiuwenSwarm](https://github.com/openJiuwen-ai/jiuwenswarm), using public Lending Club sample subsets alongside synthetic portfolios.
* **AI Assistance:** Substantial AI assistance (WorkSwarm and LLM coding/writing tools) was used for script drafting, debugging, `SKILL.md` refinement, and documentation. All numerical results and schedules are produced by deterministic Python scripts and independently audited rather than generated by unverified LLM arithmetic.
* **Upstream Link:** [https://github.com/openJiuwen-ai/jiuwenswarm](https://github.com/openJiuwen-ai/jiuwenswarm)
* **License:** Open for educational and community reuse with attribution (standard MIT-style reuse unless superseded by the parent course repository license).