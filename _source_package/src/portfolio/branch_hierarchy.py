from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]

BRANCH_MASTER = ROOT / "data" / "samples" / "branch_master.csv"

REQUIRED_COLUMNS = [
    "branch_id",
    "branch_name",
    "state",
    "region",
    "zone",
    "city",
    "branch_type",
    "active_status",
]


def load_branch_master():
    if not BRANCH_MASTER.exists():
        raise FileNotFoundError(
            f"Branch master not found: {BRANCH_MASTER}"
        )

    master = pd.read_csv(
        BRANCH_MASTER,
        dtype={"branch_id": str}
    )

    missing = [
        col for col in REQUIRED_COLUMNS
        if col not in master.columns
    ]

    if missing:
        raise ValueError(
            f"Branch master is missing columns: {missing}"
        )

    master["branch_id"] = master["branch_id"].str.strip()

    if master["branch_id"].duplicated().any():
        duplicates = master.loc[
            master["branch_id"].duplicated(),
            "branch_id"
        ].tolist()

        raise ValueError(
            f"Duplicate branch IDs found: {duplicates}"
        )

    return master


def enrich_loans_with_branch_data(loans):
    if loans.empty:
        return loans.copy()

    if "branch_id" not in loans.columns:
        raise ValueError(
            "Loan data must contain a branch_id column."
        )

    result = loans.copy()
    result["branch_id"] = (
        result["branch_id"].astype(str).str.strip()
    )

    master = load_branch_master()

    # Use authoritative branch master values.
    branch_columns = [
        "branch_id",
        "branch_name",
        "state",
        "region",
        "zone",
        "city",
        "branch_type",
        "active_status",
    ]

    # Remove existing branch descriptions to avoid
    # accidental conflicts during the merge.
    result = result.drop(
        columns=[
            col for col in branch_columns
            if col != "branch_id" and col in result.columns
        ],
        errors="ignore",
    )

    result = result.merge(
        master[branch_columns],
        on="branch_id",
        how="left",
        validate="many_to_one",
    )

    metadata_columns = [
        "branch_name",
        "state",
        "region",
        "zone",
        "city",
        "branch_type",
        "active_status",
    ]

    for column in metadata_columns:
        result[column] = result[column].fillna("UNMAPPED")

    return result


def get_unmapped_branches(loans):
    if loans.empty or "branch_id" not in loans.columns:
        return pd.DataFrame(columns=["branch_id"])

    master = load_branch_master()

    known_ids = set(master["branch_id"].astype(str))

    result = loans[["branch_id"]].copy()
    result["branch_id"] = result["branch_id"].astype(str).str.strip()

    unmapped = result[
        ~result["branch_id"].isin(known_ids)
    ].drop_duplicates()

    return unmapped.sort_values("branch_id").reset_index(drop=True)
