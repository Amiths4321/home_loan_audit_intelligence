from pathlib import Path
import re

import pandas as pd


LOAN_FILE = Path("data/samples/loan_master.csv")
FIELD_FILE = Path("data/processed/documents/extracted_fields.csv")
OUTPUT_DIR = Path("data/processed/reconciliation")


def clean_name(value):
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def to_number(value):
    try:
        return float(str(value).replace(",", "").replace("₹", "").strip())
    except (ValueError, TypeError):
        return None


def reconcile():
    if not LOAN_FILE.exists():
        raise FileNotFoundError(LOAN_FILE)

    if not FIELD_FILE.exists():
        raise FileNotFoundError(
            "Run the document pipeline before reconciliation."
        )

    loans = pd.read_csv(LOAN_FILE, dtype={"loan_id": str})
    fields = pd.read_csv(FIELD_FILE)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    results = []

    # This prototype matches documents using the extracted account number.
    # The bank must configure its own authoritative account-number mapping.
    for _, field in fields.iterrows():
        field_name = str(field.get("field", ""))
        extracted = field.get("extracted_value")
        file_name = field.get("file_name")
        page_number = field.get("page_number")

        if field_name not in {
            "loan_account_number",
            "applicant_name",
            "sanctioned_amount",
            "property_value",
        }:
            continue

        if pd.isna(extracted) or str(extracted).strip() == "":
            continue

        if field_name == "loan_account_number":
            candidates = loans[
                loans["loan_id"].astype(str).str.upper()
                == str(extracted).strip().upper()
            ]
            if candidates.empty:
                results.append({
                    "file_name": file_name,
                    "page_number": page_number,
                    "field": field_name,
                    "extracted_value": extracted,
                    "master_value": None,
                    "result": "NO_MATCHING_LOAN",
                    "review_required": True,
                })
            continue

        # Applicant name and amounts cannot be linked safely to a loan
        # unless a matching account number was extracted from the same file.
        file_fields = fields[
            fields["file_name"] == file_name
        ]
        account_rows = file_fields[
            file_fields["field"] == "loan_account_number"
        ]

        if account_rows.empty:
            results.append({
                "file_name": file_name,
                "page_number": page_number,
                "field": field_name,
                "extracted_value": extracted,
                "master_value": None,
                "result": "UNABLE_TO_LINK_TO_LOAN",
                "review_required": True,
            })
            continue

        account_number = str(
            account_rows.iloc[0]["extracted_value"]
        ).strip().upper()

        candidates = loans[
            loans["loan_id"].astype(str).str.upper()
            == account_number
        ]

        if len(candidates) != 1:
            results.append({
                "file_name": file_name,
                "page_number": page_number,
                "field": field_name,
                "extracted_value": extracted,
                "master_value": None,
                "result": "AMBIGUOUS_OR_NO_LOAN_MATCH",
                "review_required": True,
            })
            continue

        loan = candidates.iloc[0]

        mapping = {
            "applicant_name": "customer_name",
            "sanctioned_amount": "sanctioned_amount",
            "property_value": "property_value",
        }
        master_field = mapping[field_name]
        master_value = loan[master_field]

        if field_name == "applicant_name":
            matched = clean_name(extracted) == clean_name(master_value)
        else:
            extracted_number = to_number(extracted)
            master_number = to_number(master_value)
            matched = (
                extracted_number is not None
                and master_number is not None
                and abs(extracted_number - master_number) < 0.01
            )

        results.append({
            "file_name": file_name,
            "page_number": page_number,
            "loan_id": account_number,
            "field": field_name,
            "extracted_value": extracted,
            "master_value": master_value,
            "result": "MATCH" if matched else "MISMATCH",
            "review_required": not matched,
        })

    result_df = pd.DataFrame(results)
    result_df.to_csv(
        OUTPUT_DIR / "document_reconciliation.csv", index=False
    )

    print("Reconciliation complete.")
    print("Records compared:", len(result_df))

    if not result_df.empty:
        print(result_df["result"].value_counts().to_string())

    print("Output:", OUTPUT_DIR / "document_reconciliation.csv")
    return result_df


if __name__ == "__main__":
    reconcile()
