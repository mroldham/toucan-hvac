"""Additional customer and property information."""

from alembic import op

from modules.customer_manager.schema import (
    ensure_customer_information_schema
)

revision = "e7c41b92a605"
down_revision = "d8a41c72f903"
branch_labels = None
depends_on = None


def upgrade():
    ensure_customer_information_schema(op.get_bind())


def downgrade():
    raise RuntimeError(
        "Automatic downgrade disabled to protect "
        "saved customer and property information."
    )
