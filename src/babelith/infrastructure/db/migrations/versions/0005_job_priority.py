"""job priority and queue sequence (ADR 0008)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("job") as b:
        b.add_column(sa.Column("priority", sa.Integer(), server_default="0", nullable=False))
        b.add_column(sa.Column("seq", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE job SET seq = (SELECT COUNT(*) FROM job AS o"
        " WHERE o.created_at < job.created_at"
        " OR (o.created_at = job.created_at AND o.id <= job.id))"
    )
    with op.batch_alter_table("job") as b:
        b.alter_column("seq", existing_type=sa.Integer(), nullable=False)
        b.create_unique_constraint(op.f("uq_job_seq"), ["seq"])


def downgrade() -> None:
    with op.batch_alter_table("job") as b:
        b.drop_constraint(op.f("uq_job_seq"), type_="unique")
        b.drop_column("seq")
        b.drop_column("priority")
