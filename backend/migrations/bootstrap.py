"""Initial schema for a fresh Compose volume."""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run

SCHEMA = (Account, Dataset, Run, Review, Event)

# Additive columns introduced after the first volume was created. create_all
# only makes whole tables, so existing deployments need these applied in place;
# the default keeps old rows valid until they are recomputed.
BACKFILL = (
    ("runs", "revision", "INTEGER NOT NULL DEFAULT 1"),
    ("reviews", "version", "INTEGER NOT NULL DEFAULT 1"),
)


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    inspector = inspect(engine)
    present = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table, column, spec in BACKFILL:
            if table not in present:
                continue
            columns = {item["name"] for item in inspector.get_columns(table)}
            if column not in columns:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {spec}"))
