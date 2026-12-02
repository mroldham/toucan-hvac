"""Add non-destructive photograph editing settings."""

from alembic import op
import sqlalchemy as sa

revision = "8b2e61f4c901"
down_revision = "535e56f14b86"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "photo_edit_settings",

        sa.Column(
            "id", sa.Integer(),
            primary_key=True
        ),

        sa.Column(
            "photo_category", sa.String(40),
            nullable=False
        ),

        sa.Column(
            "photo_id", sa.Integer(),
            nullable=False
        ),

        sa.Column(
            "rotation", sa.Integer(),
            nullable=False,
            server_default=sa.text("0")
        ),

        sa.Column(
            "updated_at", sa.DateTime(),
            nullable=False,
            server_default=sa.func.now()
        ),

        sa.Column(
            "updated_by", sa.Integer(),
            nullable=True
        ),

        sa.UniqueConstraint(
            "photo_category",
            "photo_id",
            name="uq_photo_edit_record"
        ),

        sa.CheckConstraint(
            "rotation IN (0, 90, 180, 270)",
            name="ck_photo_rotation"
        ),

        sa.ForeignKeyConstraint(
            ["updated_by"], ["user.id"]
        )
    )


def downgrade():
    raise RuntimeError(
        "Automatic destructive downgrade disabled. "
        "Preserve photo editing settings before rollback."
    )
