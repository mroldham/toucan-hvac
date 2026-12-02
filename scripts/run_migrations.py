import argparse
import sqlite3
from pathlib import Path
from contextlib import closing

from sqlalchemy import create_engine
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.runtime.environment import EnvironmentContext
from alembic.migration import MigrationContext

ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser()
parser.add_argument("--database", required=True)
parser.add_argument("--apply", action="store_true")
args = parser.parse_args()

database = Path(args.database).expanduser().resolve()

if not database.is_file():
    raise SystemExit("Database not found. No changes made.")

config = Config(str(ROOT / "migrations/alembic.ini"))
config.set_main_option(
    "script_location", str(ROOT / "migrations")
)

scripts = ScriptDirectory.from_config(config)
target = scripts.get_current_head()

with closing(sqlite3.connect(
    database.as_uri() + "?mode=ro", uri=True
)) as db:

    integrity = db.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0]

    revisions = db.execute(
        "SELECT version_num FROM alembic_version"
    ).fetchall()

    if integrity != "ok":
        raise SystemExit("Database integrity check failed.")

    if len(revisions) != 1:
        raise SystemExit("Unexpected migration history.")

    current = revisions[0][0]

print("Current revision:", current)
print("Target revision:", target)
print("Database integrity:", integrity)

if current == target:
    print("Database already up to date.")
    raise SystemExit(0)

# Require a valid forward migration path.
steps = scripts._upgrade_revs(target, current)

if not steps:
    raise SystemExit("No valid forward migration found.")

if not args.apply:
    print("PREVIEW ONLY. No database changes made.")
    raise SystemExit(0)

engine = create_engine(f"sqlite:///{database}")

try:
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")

        try:
            context = MigrationContext.configure(connection)

            if context.get_current_revision() != current:
                raise RuntimeError("Database revision changed.")

            def upgrade(revision, context):
                return scripts._upgrade_revs(target, revision)

            with EnvironmentContext(config, scripts) as environment:
                environment.configure(
                    connection=connection,
                    fn=upgrade,
                    transactional_ddl=True
                )

                with environment.begin_transaction():
                    environment.run_migrations()

            revision = connection.exec_driver_sql(
                "SELECT version_num FROM alembic_version"
            ).scalar_one()

            integrity = connection.exec_driver_sql(
                "PRAGMA integrity_check"
            ).scalar_one()

            if revision != target or integrity != "ok":
                raise RuntimeError("Migration verification failed.")

            connection.commit()

        except Exception:
            connection.rollback()
            raise

    print("MIGRATION SUCCESSFUL")
    print("Database revision:", target)
    print("Database integrity: OK")

finally:
    engine.dispose()
