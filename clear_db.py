import sys

from app import create_app
from app.extensions import db


def clear_database(force: bool = False) -> None:
    """
    Drops and recreates all DB tables using the current SQLAlchemy models.

    WARNING: This deletes all data.
    """
    if not force:
        print("This will DROP ALL TABLES and DELETE ALL DATA in the configured database.")
        confirm = input("Type RESET to continue: ").strip()
        if confirm != "RESET":
            print("Canceled.")
            return

    app = create_app()
    with app.app_context():
        db.drop_all()
        db.create_all()
        print("Database reset complete (drop_all + create_all).")


if __name__ == "__main__":
    force_flag = "--yes" in sys.argv or "--force" in sys.argv
    clear_database(force=force_flag)
