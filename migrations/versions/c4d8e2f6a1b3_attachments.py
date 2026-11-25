"""attachments metadata

Revision ID: c4d8e2f6a1b3
Revises: b7f2c9d1a4e8
Create Date: 2026-11-25 18:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4d8e2f6a1b3"
down_revision: Union[str, None] = "b7f2c9d1a4e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "fa_attachment",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("attachment_no", sa.String(length=40), nullable=False),
        sa.Column("draft_no", sa.String(length=40), nullable=True),
        sa.Column("request_no", sa.String(length=40), nullable=True),
        sa.Column("request_id", sa.Integer(), nullable=True),
        sa.Column("uploader_actor_id", sa.String(length=64), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=512), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["request_id"], ["fa_request.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_fa_attachment_attachment_no"),
        "fa_attachment",
        ["attachment_no"],
        unique=True,
    )
    op.create_index(
        op.f("ix_fa_attachment_draft_no"), "fa_attachment", ["draft_no"], unique=False
    )
    op.create_index(
        op.f("ix_fa_attachment_request_no"),
        "fa_attachment",
        ["request_no"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fa_attachment_request_id"),
        "fa_attachment",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fa_attachment_uploader_actor_id"),
        "fa_attachment",
        ["uploader_actor_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fa_attachment_object_key"),
        "fa_attachment",
        ["object_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_fa_attachment_object_key"), table_name="fa_attachment")
    op.drop_index(
        op.f("ix_fa_attachment_uploader_actor_id"), table_name="fa_attachment"
    )
    op.drop_index(op.f("ix_fa_attachment_request_id"), table_name="fa_attachment")
    op.drop_index(op.f("ix_fa_attachment_request_no"), table_name="fa_attachment")
    op.drop_index(op.f("ix_fa_attachment_draft_no"), table_name="fa_attachment")
    op.drop_index(
        op.f("ix_fa_attachment_attachment_no"), table_name="fa_attachment"
    )
    op.drop_table("fa_attachment")
