import pandas as pd
from sqlalchemy import select

from src.db.session import get_session_factory
from src.db.models import Branch
from src.portfolio.branch_hierarchy import load_branch_master

master = load_branch_master()

session = get_session_factory()()

try:
    inserted = 0
    skipped = 0

    for _, row in master.iterrows():
        existing = session.get(Branch, str(row["branch_id"]).strip())

        if existing:
            skipped += 1
            continue

        branch = Branch(
            branch_id=str(row["branch_id"]).strip(),
            branch_name=str(row["branch_name"]).strip(),
            state=str(row["state"]).strip(),
            region_id=str(row["region"]).strip(),
            zone_id=str(row["zone"]).strip(),
            city=str(row["city"]).strip(),
            branch_type=str(row["branch_type"]).strip(),
            active_status=str(row["active_status"]).strip(),
        )

        session.add(branch)
        inserted += 1

    session.commit()

    print(f"Inserted sample branches: {inserted}")
    print(f"Skipped existing branches: {skipped}")

except Exception:
    session.rollback()
    raise

finally:
    session.close()
