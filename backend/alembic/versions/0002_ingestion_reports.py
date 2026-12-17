"""csv ingestion source key + archived reports

Revision ID: 0002
Revises: 0001
Create Date: 2024-01-02 00:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "transactions", sa.Column("source_s3_key", sa.String(length=255), nullable=True)
    )

    op.create_table(
        "archived_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("blob_name", sa.String(length=255), nullable=False),
        sa.Column("container", sa.String(length=128), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_archived_reports_user_id", "archived_reports", ["user_id"])


def downgrade() -> None:
    op.drop_table("archived_reports")
    op.drop_column("transactions", "source_s3_key")
