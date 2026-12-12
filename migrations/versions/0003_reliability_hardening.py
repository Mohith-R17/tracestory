"""Durable execution accounting, revision evidence and shared access budgets."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = depends_on = None


def upgrade():
    for name in ("execution_starts", "execution_failures", "delivery_recoveries"):
        op.add_column("outbox_events", sa.Column(name, sa.Integer(), nullable=False, server_default="0"))
    op.add_column("outbox_events", sa.Column("last_started_at", sa.DateTime()))
    op.add_column("outbox_events", sa.Column("checkpoint", sa.JSON()))
    op.add_column("incidents", sa.Column("analysis_revision", sa.Integer(), nullable=False, server_default="0"))
    op.execute("UPDATE incidents SET analysis_revision = COALESCE((SELECT analysis_revision FROM trace_processing WHERE trace_processing.trace_id = incidents.trace_id), 0)")
    op.add_column("trace_processing", sa.Column("enrichment_revision", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("trace_processing", sa.Column("enrichment_completed_generation", sa.Integer(), nullable=False, server_default="-1"))
    op.add_column("trace_processing", sa.Column("category_override", sa.String()))
    op.create_index("ix_spans_parent_id", "spans", ["parent_id"])
    op.create_index("ix_ingestion_requests_status", "ingestion_requests", ["status"])
    op.create_table("access_budgets", sa.Column("principal", sa.String(), primary_key=True),
                    sa.Column("window_started_at", sa.DateTime(), nullable=False),
                    sa.Column("requests", sa.Integer(), nullable=False, server_default="0"))
    op.create_table("request_leases", sa.Column("lease_id", sa.String(), primary_key=True),
                    sa.Column("principal", sa.String(), nullable=False),
                    sa.Column("expires_at", sa.DateTime(), nullable=False))
    op.create_index("ix_request_leases_principal", "request_leases", ["principal"])
    op.create_index("ix_request_leases_expires_at", "request_leases", ["expires_at"])


def downgrade():
    op.drop_table("request_leases")
    op.drop_table("access_budgets")
    op.drop_index("ix_ingestion_requests_status", table_name="ingestion_requests")
    op.drop_index("ix_spans_parent_id", table_name="spans")
    op.drop_column("trace_processing", "category_override")
    op.drop_column("trace_processing", "enrichment_completed_generation")
    op.drop_column("trace_processing", "enrichment_revision")
    op.drop_column("incidents", "analysis_revision")
    for name in ("checkpoint", "last_started_at", "delivery_recoveries", "execution_failures", "execution_starts"):
        op.drop_column("outbox_events", name)
