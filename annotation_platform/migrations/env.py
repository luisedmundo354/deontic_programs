"""Migrations exclusively for the standalone annotation database."""
from alembic import context
from sqlalchemy import create_engine
from lift_annotations.config import settings
from lift_annotations.models import Base
from lift_annotations import case_references  # Register verified case metadata for drift checks.
from lift_annotations import uscis_checklist_reviews  # Register USCIS checklist metadata.
from lift_annotations.preparation import models  # Register preparation metadata for drift checks.

config = context.config
target_metadata = Base.metadata

def run():
    engine = config.attributes.get("engine")
    owned = engine is None
    if owned:
        engine = create_engine(settings()["DATABASE_URL"])
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata,
                              compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        if owned:
            engine.dispose()

run()
