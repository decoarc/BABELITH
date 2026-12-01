"""chunk and review_issue

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chunk",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("core_start_ms", sa.Integer(), nullable=False),
        sa.Column("core_end_ms", sa.Integer(), nullable=False),
        sa.Column("read_start_ms", sa.Integer(), nullable=False),
        sa.Column("read_end_ms", sa.Integer(), nullable=False),
        sa.Column("plan_hash", sa.String(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"], ["job.id"], name=op.f("fk_chunk_job_id_job"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["task.id"], name=op.f("fk_chunk_task_id_task"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunk")),
        sa.UniqueConstraint("job_id", "ordinal", name=op.f("uq_chunk_job_id_ordinal")),
    )
    op.create_table(
        "review_issue",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False),
        sa.Column("unit_key", sa.String(), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("severity", sa.String(), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("start_ms", sa.Integer(), nullable=True),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"], ["job.id"], name=op.f("fk_review_issue_job_id_job"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_issue")),
        sa.UniqueConstraint(
            "job_id",
            "unit_key",
            "code",
            "start_ms",
            name=op.f("uq_review_issue_job_id_unit_key_code_start_ms"),
        ),  # fmt: skip
    )
    with op.batch_alter_table("review_issue", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_review_issue_job_id_status"), ["job_id", "status"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("review_issue", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_review_issue_job_id_status"))
    op.drop_table("review_issue")
    op.drop_table("chunk")
