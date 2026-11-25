"""user binding for OA identity matrix

Revision ID: 9c1a7d2e4b60
Revises: 6417d379563a
Create Date: 2026-11-25 16:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9c1a7d2e4b60"
down_revision: Union[str, None] = "6417d379563a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fa_user_binding",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False),
        sa.Column("employee_no", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=64), nullable=False),
        sa.Column("dept_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=True),
        sa.Column("position_id", sa.String(length=64), nullable=False),
        sa.Column("approver_actor_id", sa.String(length=64), nullable=True),
        sa.Column("dept_head_actor_id", sa.String(length=64), nullable=True),
        sa.Column("hr_actor_id", sa.String(length=64), nullable=True),
        sa.Column("hr_head_actor_id", sa.String(length=64), nullable=True),
        sa.Column("leader_actor_id", sa.String(length=64), nullable=True),
        sa.Column("clearance", sa.String(length=16), nullable=False),
        sa.Column("business_roles_json", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_fa_user_binding_actor_id"),
        "fa_user_binding",
        ["actor_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_fa_user_binding_actor_id"), table_name="fa_user_binding")
    op.drop_table("fa_user_binding")
