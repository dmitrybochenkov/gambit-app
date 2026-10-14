"""Bind planning and weekly templates to immutable tournament variants."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "2c3d4e5f6a7b"
down_revision: str | None = "1b2c3d4e5f6a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    mappings = connection.execute(
        sa.text(
            "SELECT legacy_tournament_type_id, id FROM tournament_variants "
            "WHERE legacy_tournament_type_id IS NOT NULL"
        )
    ).fetchall()
    mapped_type_ids = {int(row[0]) for row in mappings}
    template_type_ids = {
        int(row[0])
        for row in connection.execute(
            sa.text("SELECT DISTINCT tournament_type_id FROM weekly_tournament_templates")
        )
    }
    if not template_type_ids.issubset(mapped_type_ids):
        raise RuntimeError("Weekly template contains an unmapped legacy tournament type.")

    with op.batch_alter_table("weekly_tournament_templates") as batch:
        batch.add_column(sa.Column("variant_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_weekly_tournament_templates_variant_id",
            "tournament_variants",
            ["variant_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_index("ix_weekly_tournament_templates_variant_id", ["variant_id"])
    connection.execute(
        sa.text(
            "UPDATE weekly_tournament_templates SET variant_id=("
            "SELECT id FROM tournament_variants "
            "WHERE legacy_tournament_type_id=weekly_tournament_templates.tournament_type_id)"
        )
    )
    if connection.execute(
        sa.text("SELECT COUNT(*) FROM weekly_tournament_templates WHERE variant_id IS NULL")
    ).scalar_one():
        raise RuntimeError("Weekly template variant backfill is incomplete.")


def downgrade() -> None:
    with op.batch_alter_table("weekly_tournament_templates") as batch:
        batch.drop_index("ix_weekly_tournament_templates_variant_id")
        batch.drop_constraint("fk_weekly_tournament_templates_variant_id", type_="foreignkey")
        batch.drop_column("variant_id")
