"""Add invoice revision history."""

from alembic import op
import sqlalchemy as sa

revision = "d8a41c72f903"
down_revision = "c93f71a204b5"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()

    if not sa.inspect(bind).has_table("invoice_revision"):
        op.create_table(
            "invoice_revision",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("invoice_id", sa.Integer(), nullable=False),
            sa.Column("actor_id", sa.Integer(), nullable=False),
            sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reason", sa.String(500), nullable=False),
            sa.Column("before_json", sa.Text(), nullable=False),
            sa.Column("after_json", sa.Text(), nullable=False)
        )

    indexes = sa.inspect(bind).get_indexes("invoice_revision")

    if not any(
        i["name"] == "ix_invoice_revision_invoice_id"
        for i in indexes
    ):
        op.create_index(
            "ix_invoice_revision_invoice_id",
            "invoice_revision",
            ["invoice_id"]
        )


def downgrade():
    raise RuntimeError(
        "Automatic downgrade disabled to preserve invoice history."
    )
