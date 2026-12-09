"""Additional service history and photograph information."""

from alembic import op
from modules.service_manager.schema import (
    ensure_service_history_schema
)

revision = "f8d52c03b716"
down_revision = "e7c41b92a605"
branch_labels = None
depends_on = None


def upgrade():
    ensure_service_history_schema(op.get_bind())


def downgrade():
    raise RuntimeError(
        "Automatic downgrade disabled to protect "
        "saved service history and photograph information."
    )
