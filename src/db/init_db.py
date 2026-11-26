"""Local development schema bootstrap. Use Alembic migrations for shared environments."""
from src.db.base import Base
from src.db.session import get_engine
# Import models so metadata is populated.
from src.db import models  # noqa: F401

def initialize_database():
    Base.metadata.create_all(bind=get_engine())

if __name__ == "__main__":
    initialize_database()
    print("HeronIDP local database schema initialized.")
