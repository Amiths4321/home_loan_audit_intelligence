from pathlib import Path

import pandas as pd


REQUIRED_COLUMNS = [
    "loan_id",
    "branch_id",
    "customer_name",
    "loan_status",
    "sanctioned_amount",
    "property_value",
    "monthly_income",
    "existing_emi",
    "proposed_emi",
    "disbursed_amount",
    "overdue_amount",
    "dpd",
    "kyc_status",
    "legal_status",
    "valuation_status",
    "sanction_approval",
    "disbursement_approval",
]

NUMERIC_COLUMNS = [
    "sanctioned_amount",
    "property_value",
    "monthly_income",
    "existing_emi",
    "proposed_emi",
    "disbursed_amount",
    "overdue_amount",
    "dpd",
]

POSITIVE_COLUMNS = ["property_value", "monthly_income"]

ALLOWED_VALUES = {
    "loan_status": {"SANCTIONED", "DISBURSED"},
    "kyc_status": {"VERIFIED", "PENDING", "REJECTED"},
    "legal_status": {"APPROVED", "PENDING", "REJECTED"},
    "valuation_status": {"APPROVED", "PENDING", "REJECTED"},
    "sanction_approval": {"APPROVED", "PENDING", "REJECTED"},
    "disbursement_approval": {"APPROVED", "PENDING", "REJECTED"},
}


def validate_loan_batch(df: pd.DataFrame):
    """
    Returns:
        valid_df: rows with no validation errors
        errors_df: one row per validation issue
        summary: validation counts
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("Input must be a pandas DataFrame.")

    working = df.copy()
    errors = []

    def add_error(row_index, field, issue, value=None):
        loan_id = (
            working.at[row_index, "loan_id"]
            if "loan_id" in working.columns
            else None
        )
        errors.append({
            "source_row": row_index + 2,
            "loan_id": loan_id,
            "field": field,
            "issue": issue,
            "value": value,
        })

    # Check required columns before checking individual rows.
    missing_columns = [
        column for column in REQUIRED_COLUMNS
        if column not in working.columns
    ]

    for column in missing_columns:
        errors.append({
            "source_row": None,
            "loan_id": None,
            "field": column,
            "issue": "Required column is missing",
            "value": None,
        })

    if missing_columns:
        errors_df = pd.DataFrame(errors)
        return (
            working.iloc[0:0].copy(),
            errors_df,
            {
                "total_rows": len(working),
                "valid_rows": 0,
                "invalid_rows": len(working),
                "total_errors": len(errors),
                "missing_columns": missing_columns,
            },
        )

    # Normalize text fields without changing the original source file.
    text_columns = [
        "loan_id", "branch_id", "customer_name",
        *ALLOWED_VALUES.keys(),
    ]

    for column in text_columns:
        working[column] = working[column].astype("string").str.strip()

    # Required fields cannot be blank.
    required_values = [
        "loan_id", "branch_id", "customer_name",
        *NUMERIC_COLUMNS, *ALLOWED_VALUES.keys(),
    ]

    for row_index in working.index:
        for column in required_values:
            value = working.at[row_index, column]
            if pd.isna(value) or str(value).strip() == "":
                add_error(row_index, column, "Required value is blank", value)

    # Loan IDs must be unique. Flag every occurrence of a duplicate.
    duplicate_mask = working["loan_id"].notna() & working["loan_id"].duplicated(
        keep=False
    )

    for row_index in working.index[duplicate_mask]:
        add_error(
            row_index,
            "loan_id",
            "Duplicate loan ID in batch",
            working.at[row_index, "loan_id"],
        )

    # Numeric validation.
    for column in NUMERIC_COLUMNS:
        original_values = working[column].copy()
        converted = pd.to_numeric(original_values, errors="coerce")

        for row_index in working.index:
            original = original_values.at[row_index]

            if pd.isna(original) or str(original).strip() == "":
                continue

            if pd.isna(converted.at[row_index]):
                add_error(
                    row_index, column,
                    "Value must be numeric", original
                )
                continue

            value = converted.at[row_index]

            if value < 0:
                add_error(
                    row_index, column,
                    "Negative value is not permitted", original
                )

            if column in POSITIVE_COLUMNS and value <= 0:
                add_error(
                    row_index, column,
                    "Value must be greater than zero", original
                )

        working[column] = converted

    # Validate controlled status values.
    for column, allowed in ALLOWED_VALUES.items():
        for row_index in working.index:
            value = working.at[row_index, column]

            if pd.isna(value) or str(value).strip() == "":
                continue

            normalized = str(value).strip().upper()
            working.at[row_index, column] = normalized

            if normalized not in allowed:
                add_error(
                    row_index,
                    column,
                    f"Invalid status; allowed values: {', '.join(sorted(allowed))}",
                    value,
                )

    # DPD should be a whole number.
    for row_index in working.index:
        dpd = working.at[row_index, "dpd"]
        if pd.notna(dpd) and dpd % 1 != 0:
            add_error(
                row_index, "dpd",
                "DPD must be a whole number", dpd
            )

    errors_df = pd.DataFrame(
        errors,
        columns=["source_row", "loan_id", "field", "issue", "value"],
    )

    invalid_indexes = set()
    if not errors_df.empty:
        invalid_indexes = {
            row - 2
            for row in errors_df["source_row"].dropna().tolist()
        }

    valid_df = working.loc[
        ~working.index.isin(invalid_indexes)
    ].copy()

    summary = {
        "total_rows": len(working),
        "valid_rows": len(valid_df),
        "invalid_rows": len(invalid_indexes),
        "total_errors": len(errors_df),
        "missing_columns": [],
    }

    return valid_df, errors_df, summary


if __name__ == "__main__":
    input_file = Path("data/samples/loan_master.csv")

    if not input_file.exists():
        raise FileNotFoundError(f"Input file not found: {input_file}")

    source_df = pd.read_csv(input_file)
    valid_df, errors_df, summary = validate_loan_batch(source_df)

    output_dir = Path("data/processed")
    output_dir.mkdir(parents=True, exist_ok=True)

    valid_df.to_csv(output_dir / "validated_loans.csv", index=False)
    errors_df.to_csv(output_dir / "validation_errors.csv", index=False)

    print("\nBATCH VALIDATION SUMMARY")
    print("-----------------------")
    for key, value in summary.items():
        print(f"{key}: {value}")

    print("\nValidation errors:")
    print(errors_df.to_string(index=False) if not errors_df.empty else "None")

    print("\nFiles created:")
    print("data/processed/validated_loans.csv")
    print("data/processed/validation_errors.csv")
