
import pandas as pd


def calculate_foir(row):
    income = row["monthly_income"]
    if income <= 0:
        return None
    return (
        (row["existing_emi"] + row["proposed_emi"]) / income
    ) * 100


def calculate_ltv(row):
    value = row["property_value"]
    if value <= 0:
        return None
    return (row["sanctioned_amount"] / value) * 100


def audit_loan(row):
    findings = []

    def add(rule_id, category, observation, severity):
        findings.append({
            "loan_id": row["loan_id"],
            "branch_id": row["branch_id"],
            "rule_id": rule_id,
            "category": category,
            "observation": observation,
            "severity": severity
        })

    # PRE-DISBURSEMENT CHECKS

    if row["kyc_status"] != "VERIFIED":
        add("PRE-001", "KYC",
            "KYC verification incomplete", "HIGH")

    if row["legal_status"] != "APPROVED":
        add("PRE-002", "Property",
            "Legal verification not approved", "HIGH")

    if row["valuation_status"] != "APPROVED":
        add("PRE-003", "Property",
            "Property valuation approval missing", "HIGH")

    if row["sanction_approval"] != "APPROVED":
        add("PRE-004", "Sanction",
            "Sanction approval not completed", "CRITICAL")

    if row["loan_status"] == "SANCTIONED":
        if row["disbursement_approval"] != "APPROVED":
            add("PRE-005", "Disbursement",
                "Disbursement approval pending", "HIGH")

    foir = calculate_foir(row)
    ltv = calculate_ltv(row)

    if foir is None:
        add("PRE-006", "Financial",
            "Unable to calculate FOIR: invalid income", "HIGH")
    elif foir > 60:
        add("PRE-007", "Financial",
            f"FOIR is {foir:.2f}%; review against applicable bank policy",
            "HIGH")

    if ltv is None:
        add("PRE-008", "Property",
            "Unable to calculate LTV: invalid property value", "HIGH")
    elif ltv > 80:
        add("PRE-009", "Property",
            f"LTV is {ltv:.2f}%; review against applicable policy",
            "HIGH")

    # POST-DISBURSEMENT CHECKS

    if row["loan_status"] == "DISBURSED":

        if row["disbursed_amount"] > row["sanctioned_amount"]:
            difference = (
                row["disbursed_amount"] - row["sanctioned_amount"]
            )
            add("POST-001", "Disbursement",
                f"Disbursement exceeds sanction by Rs. {difference:,.2f}",
                "CRITICAL")

        if row["overdue_amount"] > 0:
            add("POST-002", "Repayment",
                f"Overdue amount Rs. {row['overdue_amount']:,.2f}",
                "MEDIUM")

        if row["dpd"] >= 90:
            add("POST-003", "Delinquency",
                f"DPD is {row['dpd']}; review applicable IRACP classification",
                "CRITICAL")
        elif row["dpd"] > 0:
            add("POST-004", "Delinquency",
                f"Loan has {row['dpd']} days past due",
                "MEDIUM")

    return findings


def run_batch_audit(df):
    all_findings = []

    for _, row in df.iterrows():
        all_findings.extend(audit_loan(row))

    return pd.DataFrame(all_findings)


if __name__ == "__main__":
    from config.settings import SAMPLES_DIR, REPORTS_DIR

    input_file = SAMPLES_DIR / "loan_master.csv"
    df = pd.read_csv(input_file)

    results = run_batch_audit(df)

    output_file = REPORTS_DIR / "audit_findings.csv"
    results.to_csv(output_file, index=False)

    print("\nHOME LOAN AUDIT COMPLETED")
    print("-" * 45)
    print("Loans processed:", len(df))
    print("Findings detected:", len(results))

    if not results.empty:
        print("\nFindings by severity:")
        print(results["severity"].value_counts())

        print("\nDetailed findings:")
        print(results.to_string(index=False))

    print("\nReport saved:", output_file)

# --- Enterprise evidence evaluation interface ---
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any


class AuditOutcome(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    UNABLE_TO_CHECK = "UNABLE_TO_CHECK"


@dataclass
class AuditFinding:
    rule_id: str
    outcome: AuditOutcome
    requires_human_signoff: bool
    observation: str = ""


class AuditRuleEngine:
    def __init__(self, min_confidence: float = 0.85):
        if not 0 <= min_confidence <= 1:
            raise ValueError("min_confidence must be between 0 and 1")
        self.min_confidence = min_confidence

    def evaluate_rule(
        self,
        rule_id: str,
        evidence: Optional[Dict[str, Any]]
    ) -> AuditFinding:
        if not evidence or evidence.get("value") is None:
            return AuditFinding(
                rule_id, AuditOutcome.UNABLE_TO_CHECK, True,
                "Evidence is missing or unavailable"
            )

        confidence = evidence.get("confidence", 0.0)
        if not isinstance(confidence, (int, float)):
            confidence = 0.0

        if confidence < self.min_confidence:
            return AuditFinding(
                rule_id, AuditOutcome.UNABLE_TO_CHECK, True,
                "Evidence confidence is below the required threshold"
            )

        if evidence.get("compliant") is True:
            return AuditFinding(
                rule_id, AuditOutcome.PASS, False,
                "Evidence meets the evaluated control"
            )

        return AuditFinding(
            rule_id, AuditOutcome.FAIL, True,
            "Evidence does not meet the evaluated control"
        )
