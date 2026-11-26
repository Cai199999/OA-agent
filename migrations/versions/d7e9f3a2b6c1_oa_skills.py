"""oa task skills

Revision ID: d7e9f3a2b6c1
Revises: c4d8e2f6a1b3
Create Date: 2026-11-26 16:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7e9f3a2b6c1"
down_revision: Union[str, None] = "c4d8e2f6a1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "fa_canonical_task",
        sa.Column("skill_id", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_fa_canonical_task_skill_id"),
        "fa_canonical_task",
        ["skill_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_fa_canonical_task_skill_id"),
        table_name="fa_canonical_task",
    )
    op.drop_column("fa_canonical_task", "skill_id")
