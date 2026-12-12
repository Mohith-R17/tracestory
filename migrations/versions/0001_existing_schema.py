from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = depends_on = None

def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    required = {
        "spans": ({"span_id", "trace_id", "parent_id", "service_name", "operation_name", "duration_ms", "status", "attributes", "category", "created_at"}, "span_id"),
        "trace_summaries": ({"trace_id", "summary", "root_service", "total_duration_ms", "has_error", "category", "created_at"}, "trace_id"),
        "incidents": ({"trace_id", "severity", "title", "root_cause_span_id", "root_cause_service", "root_cause_operation", "reason", "duration_ms", "status", "latency_percentage", "explanation", "created_at"}, "trace_id"),
    }
    for name, (columns, key) in required.items():
        if name in tables:
            actual = {column["name"] for column in inspector.get_columns(name)}
            primary = inspector.get_pk_constraint(name).get("constrained_columns", [])
            if not columns <= actual or primary != [key]:
                raise RuntimeError("Legacy schema preflight failed for " + name + "; review schema drift before adoption")
    if 'spans' not in tables:
        op.create_table('spans',
            sa.Column('span_id', sa.String(), nullable=False, primary_key=True),
            sa.Column('trace_id', sa.String(), nullable=False),
            sa.Column('parent_id', sa.String(), nullable=True),
            sa.Column('service_name', sa.String(), nullable=False),
            sa.Column('operation_name', sa.String(), nullable=False),
            sa.Column('duration_ms', sa.Float(), nullable=False),
            sa.Column('status', sa.String(), nullable=False),
            sa.Column('attributes', sa.JSON(), nullable=True),
            sa.Column('category', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
        )
        op.create_index('ix_spans_trace_id', 'spans', ['trace_id'])
    if 'trace_summaries' not in tables:
        op.create_table('trace_summaries',
            sa.Column('trace_id', sa.String(), nullable=False, primary_key=True),
            sa.Column('summary', sa.Text(), nullable=False),
            sa.Column('root_service', sa.String(), nullable=True),
            sa.Column('total_duration_ms', sa.Float(), nullable=True),
            sa.Column('has_error', sa.String(), nullable=True),
            sa.Column('category', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
        )
    if 'incidents' not in tables:
        op.create_table('incidents',
            sa.Column('trace_id', sa.String(), nullable=False, primary_key=True),
            sa.Column('severity', sa.String(), nullable=False),
            sa.Column('title', sa.String(), nullable=False),
            sa.Column('root_cause_span_id', sa.String(), nullable=False),
            sa.Column('root_cause_service', sa.String(), nullable=False),
            sa.Column('root_cause_operation', sa.String(), nullable=False),
            sa.Column('reason', sa.String(), nullable=False),
            sa.Column('duration_ms', sa.Float(), nullable=False),
            sa.Column('status', sa.String(), nullable=False),
            sa.Column('latency_percentage', sa.Float(), nullable=False),
            sa.Column('explanation', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
        )

def downgrade():
    # Baseline adoption is intentionally non-destructive.
    pass
