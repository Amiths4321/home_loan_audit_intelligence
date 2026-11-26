from pathlib import Path

import pandas as pd

from src.ingestion.batch_validator import validate_loan_batch
from src.audit_engine.rule_engine import run_batch_audit
from src.documents.document_pipeline import process_documents
from src.verification.document_reconciliation import reconcile
from src.reporting.report_generator import generate_report


def main():
    sample_file = Path("data/samples/loan_master.csv")
    processed_dir = Path("data/processed")
    reports_dir = Path("reports")

    processed_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    print("\nSTEP 1: VALIDATING LOAN DATA")
    loans = pd.read_csv(sample_file)
    valid_loans, validation_errors, summary = validate_loan_batch(loans)

    validation_errors.to_csv(
        processed_dir / "validation_errors.csv", index=False
    )
    valid_loans.to_csv(
        processed_dir / "validated_loans.csv", index=False
    )
    print(summary)

    print("\nSTEP 2: RUNNING LOAN AUDIT")
    findings = run_batch_audit(valid_loans)
    findings.to_csv(reports_dir / "audit_findings.csv", index=False)
    print("Findings generated:", len(findings))

    print("\nSTEP 3: PROCESSING PDF DOCUMENTS")
    process_documents()

    print("\nSTEP 4: RECONCILING DOCUMENT FIELDS")
    fields_file = Path(
        "data/processed/documents/extracted_fields.csv"
    )
    if fields_file.exists() and fields_file.stat().st_size > 2:
        reconcile()
    else:
        print("No extracted document fields available; skipped.")

    print("\nSTEP 5: GENERATING PDF SUMMARY")
    generate_report()

    print("\nPROTOTYPE RUN COMPLETED")
    print("Audit findings: reports/audit_findings.csv")
    print("Validation errors: data/processed/validation_errors.csv")
    print("Document manifest: data/processed/documents/document_manifest.csv")
    print("PDF report: reports/home_loan_audit_summary.pdf")


if __name__ == "__main__":
    main()
