"""Allow variant-only tournaments and weekly templates.

Revision ID: 4e5f6a7b8c9d
Revises: 3d4e5f6a7b8c
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "4e5f6a7b8c9d"
down_revision: str | None = "3d4e5f6a7b8c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("tournaments") as batch_op:
        batch_op.alter_column(
            "tournament_type_id",
            existing_type=sa.Integer(),
            nullable=True,
        )
    with op.batch_alter_table("weekly_tournament_templates") as batch_op:
        batch_op.alter_column(
            "tournament_type_id",
            existing_type=sa.Integer(),
            nullable=True,
        )


def downgrade() -> None:
    connection = op.get_bind()
    missing_tournament_types = connection.execute(
        sa.text("SELECT COUNT(*) FROM tournaments WHERE tournament_type_id IS NULL")
    ).scalar_one()
    missing_template_types = connection.execute(
        sa.text("SELECT COUNT(*) FROM weekly_tournament_templates WHERE tournament_type_id IS NULL")
    ).scalar_one()
    if missing_tournament_types or missing_template_types:
        raise RuntimeError(
            "Cannot downgrade variant-only planning rows to required legacy tournament types"
        )

    with op.batch_alter_table("weekly_tournament_templates") as batch_op:
        batch_op.alter_column(
            "tournament_type_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
    with op.batch_alter_table("tournaments") as batch_op:
        batch_op.alter_column(
            "tournament_type_id",
            existing_type=sa.Integer(),
            nullable=False,
        )
