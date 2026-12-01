"""Processing job queue + derived representations (ADR-0011).

Tables: processing_jobs (operational state — the truth about work owed;
claimed with FOR UPDATE SKIP LOCKED, leased, retried with backoff,
dead-lettered) and representations (derived state keyed by blob + kind;
losing a row costs only recomputation).

Downgrade REFUSES while unfinished jobs exist (queued or running) —
dropping owed work is not reversibility (V0.2/V0.3 precedent). Finished
jobs and representations are dropped: the former are history of completed
operational work, the latter are derived and regenerate.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, UUID

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "processing_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("blob_id", UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False, server_default=sa.text("'queued'")),
        sa.Column("attempts", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer, nullable=False, server_default=sa.text("5")),
        sa.Column(
            "run_after", TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("lease_expires_at", TIMESTAMP(timezone=True), nullable=True),
        sa.Column("locked_by", sa.Text, nullable=True),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("payload", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "created_at", TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued','running','succeeded','dead')",
            name="ck_processing_jobs_state_valid",
        ),
        sa.CheckConstraint("kind <> ''", name="ck_processing_jobs_kind_nonempty"),
        sa.CheckConstraint("attempts >= 0", name="ck_processing_jobs_attempts_nonneg"),
        sa.CheckConstraint(
            "max_attempts >= 1", name="ck_processing_jobs_max_attempts_positive"
        ),
        sa.CheckConstraint(
            "(state = 'running') = (lease_expires_at IS NOT NULL AND locked_by IS NOT NULL)",
            name="ck_processing_jobs_lease_iff_running",
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_processing_jobs_idempotency_key"),
        sa.ForeignKeyConstraint(
            ["blob_id"],
            ["blobs.id"],
            ondelete="RESTRICT",
            name="fk_processing_jobs_blob_id_blobs",
        ),
    )
    op.create_index(
        "ix_processing_jobs_due",
        "processing_jobs",
        ["run_after"],
        postgresql_where=sa.text("state = 'queued'"),
    )
    op.create_index(
        "ix_processing_jobs_leased",
        "processing_jobs",
        ["lease_expires_at"],
        postgresql_where=sa.text("state = 'running'"),
    )

    op.create_table(
        "representations",
        sa.Column("blob_id", UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("processor_version", sa.Text, nullable=False),
        sa.Column(
            "created_at", TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("blob_id", "kind", name="pk_representations"),
        sa.CheckConstraint("kind IN ('text')", name="ck_representations_kind_valid"),
        sa.ForeignKeyConstraint(
            ["blob_id"],
            ["blobs.id"],
            ondelete="RESTRICT",
            name="fk_representations_blob_id_blobs",
        ),
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM processing_jobs WHERE state IN ('queued','running')) THEN
                RAISE EXCEPTION
                    'refusing to downgrade 0006: unfinished processing jobs would be lost';
            END IF;
        END $$;
        """
    )
    op.drop_table("representations")
    op.drop_index("ix_processing_jobs_leased", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_due", table_name="processing_jobs")
    op.drop_table("processing_jobs")
