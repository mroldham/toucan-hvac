"""Add equipment lifecycle and photograph associations."""

from alembic import op
import sqlalchemy as sa

revision = "b74e92c135a0"
down_revision = "8b2e61f4c901"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "equipment_lifecycle",

        sa.Column(
            "equipment_id", sa.Integer(),
            primary_key=True
        ),

        sa.Column(
            "status", sa.String(20),
            nullable=False,
            server_default="active"
        ),

        sa.Column("installed_on", sa.Date()),
        sa.Column("retired_on", sa.Date()),

        sa.Column(
            "retirement_reason", sa.String(255)
        ),

        sa.Column(
            "replacement_equipment_id", sa.Integer()
        ),

        sa.Column(
            "updated_at", sa.DateTime(),
            nullable=False,
            server_default=sa.func.now()
        ),

        sa.Column("updated_by", sa.Integer()),

        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"]
        ),

        sa.ForeignKeyConstraint(
            ["replacement_equipment_id"], ["equipment.id"]
        ),

        sa.ForeignKeyConstraint(
            ["updated_by"], ["user.id"]
        ),

        sa.CheckConstraint(
            "status IN ('active', 'inactive', 'retired', 'archived')",
            name="ck_equipment_lifecycle_status"
        ),

        sa.CheckConstraint(
            "replacement_equipment_id IS NULL OR "
            "replacement_equipment_id != equipment_id",
            name="ck_equipment_not_self_replacement"
        )
    )

    op.create_table(
        "equipment_photo_links",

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
            "component", sa.String(40),
            nullable=False,
            server_default="general"
        ),

        sa.Column(
            "photo_type", sa.String(40),
            nullable=False,
            server_default="general"
        ),

        sa.Column(
            "assigned_at", sa.DateTime(),
            nullable=False,
            server_default=sa.func.now()
        ),

        sa.Column("assigned_by", sa.Integer()),

        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"]
        ),

        sa.ForeignKeyConstraint(
            ["assigned_by"], ["user.id"]
        ),

        sa.UniqueConstraint(
            "equipment_id",
            "photo_category",
            "photo_id",
            name="uq_equipment_photo_link"
        ),

        sa.CheckConstraint(
            "photo_category IN ('customer_photo', 'property_photo')",
            name="ck_equipment_photo_category"
        ),

        sa.CheckConstraint(
            "component IN ("
            "'general', 'condenser', 'furnace', "
            "'evaporator', 'air_handler', 'heat_pump', "
            "'ductwork', 'thermostat', 'electrical', "
            "'toucan_monitor')",
            name="ck_equipment_photo_component"
        ),

        sa.CheckConstraint(
            "photo_type IN ("
            "'general', 'nameplate', 'installation', "
            "'repair', 'inspection', 'maintenance', "
            "'before', 'after', 'damage', 'warranty')",
            name="ck_equipment_photo_type"
        )
    )

    op.create_index(
        "ix_equipment_photo_source",
        "equipment_photo_links",
        ["photo_category", "photo_id"]
    )

    op.execute("""
        INSERT INTO equipment_lifecycle (
            equipment_id, status
        )
        SELECT
            id,
            CASE
                WHEN instr(COALESCE(notes, ''), '[ARCHIVED]') > 0
                THEN 'archived'
                ELSE 'active'
            END
        FROM equipment
    """)


def downgrade():
    raise RuntimeError(
        "Automatic destructive downgrade disabled. "
        "Preserve equipment history and photograph associations."
    )
