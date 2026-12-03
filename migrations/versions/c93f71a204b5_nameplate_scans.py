"""Add persistent equipment nameplate scan records."""

from alembic import op
import sqlalchemy as sa

revision = "c93f71a204b5"
down_revision = "b74e92c135a0"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "equipment_nameplate_scans",

        sa.Column(
            "id", sa.Integer(),
            primary_key=True
        ),

        sa.Column(
            "equipment_id", sa.Integer(),
            nullable=False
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
            "photograph_sha256", sa.String(64),
            nullable=False
        ),

        sa.Column(
            "rotation", sa.Integer(),
            nullable=False,
            server_default="0"
        ),

        sa.Column(
            "engine", sa.String(20),
            nullable=False
        ),

        sa.Column(
            "model", sa.String(100),
            nullable=False
        ),

        sa.Column(
            "scanner_version", sa.String(30),
            nullable=False
        ),

        sa.Column(
            "result_json", sa.Text(),
            nullable=False
        ),

        sa.Column("raw_text", sa.Text()),

        sa.Column(
            "elapsed_seconds", sa.Float()
        ),

        sa.Column(
            "input_tokens", sa.Integer(),
            nullable=False,
            server_default="0"
        ),

        sa.Column(
            "output_tokens", sa.Integer(),
            nullable=False,
            server_default="0"
        ),

        sa.Column("usage_json", sa.Text()),

        sa.Column(
            "estimated_cost_usd", sa.Numeric(14, 8)
        ),

        sa.Column(
            "review_status", sa.String(20),
            nullable=False,
            server_default="pending"
        ),

        sa.Column(
            "created_at", sa.DateTime(),
            nullable=False,
            server_default=sa.func.now()
        ),

        sa.Column("created_by", sa.Integer()),

        sa.Column("reviewed_at", sa.DateTime()),

        sa.Column("reviewed_by", sa.Integer()),

        sa.Column("approved_fields_json", sa.Text()),

        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"]
        ),

        sa.ForeignKeyConstraint(
            ["created_by"], ["user.id"]
        ),

        sa.ForeignKeyConstraint(
            ["reviewed_by"], ["user.id"]
        ),

        sa.CheckConstraint(
            "photo_category IN "
            "('customer_photo', 'property_photo')",
            name="ck_nameplate_photo_category"
        ),

        sa.CheckConstraint(
            "engine IN ('ocr', 'ai')",
            name="ck_nameplate_engine"
        ),

        sa.CheckConstraint(
            "rotation IN (0, 90, 180, 270)",
            name="ck_nameplate_rotation"
        ),

        sa.CheckConstraint(
            "review_status IN "
            "('pending', 'approved', 'rejected')",
            name="ck_nameplate_review_status"
        )
    )

    op.create_index(
        "ix_nameplate_equipment",
        "equipment_nameplate_scans",
        ["equipment_id"]
    )

    op.create_index(
        "ix_nameplate_cache",
        "equipment_nameplate_scans",
        [
            "photograph_sha256",
            "rotation",
            "engine",
            "model",
            "scanner_version"
        ]
    )

    op.create_index(
        "ix_nameplate_created_at",
        "equipment_nameplate_scans",
        ["created_at"]
    )


def downgrade():
    raise RuntimeError(
        "Automatic destructive downgrade disabled. "
        "Preserve nameplate recognition history."
    )
