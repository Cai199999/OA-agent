"""canonical task persistence

Revision ID: b7f2c9d1a4e8
Revises: 9c1a7d2e4b60
Create Date: 2026-11-25 17:10:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7f2c9d1a4e8"
down_revision: Union[str, None] = "9c1a7d2e4b60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fa_canonical_task",
        sa.Column("task_id", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("output_json", sa.JSON(), nullable=True),
        sa.Column("error_json", sa.JSON(), nullable=True),
        sa.Column("confirmation_json", sa.JSON(), nullable=True),
        sa.Column("confirmation_token", sa.String(length=128), nullable=True),
        sa.Column("pending_json", sa.JSON(), nullable=True),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("events_json", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("task_id"),
    )
    op.create_index(
        op.f("ix_fa_canonical_task_status"),
        "fa_canonical_task",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fa_canonical_task_confirmation_token"),
        "fa_canonical_task",
        ["confirmation_token"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fa_canonical_task_actor_id"),
        "fa_canonical_task",
        ["actor_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_fa_canonical_task_actor_id"), table_name="fa_canonical_task"
    )
    op.drop_index(
        op.f("ix_fa_canonical_task_confirmation_token"),
        table_name="fa_canonical_task",
    )
    op.drop_index(op.f("ix_fa_canonical_task_status"), table_name="fa_canonical_task")
    op.drop_table("fa_canonical_task")
