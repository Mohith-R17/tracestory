from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = depends_on = None

def upgrade():
    op.add_column("spans", sa.Column("payload_hash", sa.String(64), nullable=True))
    op.create_table('ingestion_requests',
        sa.Column('ingestion_id', sa.String(), nullable=False, primary_key=True),
        sa.Column('idempotency_key', sa.String(length=256), nullable=True, unique=True),
        sa.Column('payload_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('trace_ids', sa.JSON(), nullable=False),
        sa.Column('accepted_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )
    op.create_table('trace_processing',
        sa.Column('trace_id', sa.String(), nullable=False, primary_key=True),
        sa.Column('ingestion_id', sa.String(), sa.ForeignKey('ingestion_requests.ingestion_id'), nullable=True),
        sa.Column('data_revision', sa.Integer(), nullable=False),
        sa.Column('analysis_revision', sa.Integer(), nullable=False),
        sa.Column('enrichment_generation', sa.Integer(), nullable=False),
        sa.Column('ingestion_state', sa.String(), nullable=False),
        sa.Column('rca_state', sa.String(), nullable=False),
        sa.Column('summary_state', sa.String(), nullable=False),
        sa.Column('explanation_state', sa.String(), nullable=False),
        sa.Column('enrichment_state', sa.String(), nullable=False),
        sa.Column('analysis_outcome', sa.String(), nullable=True),
        sa.Column('explanation_source', sa.String(), nullable=True),
        sa.Column('summary_source', sa.String(), nullable=True),
        sa.Column('category_source', sa.String(), nullable=True),
        sa.Column('category_recommendation', sa.String(), nullable=True),
        sa.Column('failed_stage', sa.String(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('retry_count', sa.Integer(), nullable=False),
        sa.Column('performance_insight', sa.JSON(), nullable=True),
        sa.Column('root_candidate', sa.JSON(), nullable=True),
        sa.Column('is_partial', sa.Boolean(), nullable=False),
        sa.Column('explicit_complete', sa.Boolean(), nullable=False),
        sa.Column('assembly_started_at', sa.DateTime(), nullable=False),
        sa.Column('last_span_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )
    op.create_table('ingestion_traces',
        sa.Column('ingestion_id', sa.String(), sa.ForeignKey('ingestion_requests.ingestion_id'), nullable=False, primary_key=True),
        sa.Column('trace_id', sa.String(), sa.ForeignKey('trace_processing.trace_id'), nullable=False, primary_key=True),
        sa.Column('target_revision', sa.Integer(), nullable=False),
    )
    op.create_table('outbox_events',
        sa.Column('event_id', sa.String(), nullable=False, primary_key=True),
        sa.Column('event_type', sa.String(), nullable=False),
        sa.Column('aggregate_id', sa.String(), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('execution_attempts', sa.Integer(), nullable=False),
        sa.Column('next_attempt_at', sa.DateTime(), nullable=False),
        sa.Column('claimed_until', sa.DateTime(), nullable=True),
        sa.Column('claim_token', sa.String(), nullable=True),
        sa.Column('execution_until', sa.DateTime(), nullable=True),
        sa.Column('execution_token', sa.String(), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('delivered_at', sa.DateTime(), nullable=True),
        sa.Column('processed_at', sa.DateTime(), nullable=True),
    )
    op.create_index('ix_outbox_events_aggregate_id', 'outbox_events', ['aggregate_id'])
    op.create_index('ix_ingestion_traces_trace_id', 'ingestion_traces', ['trace_id'])
    op.create_index('ix_outbox_due', 'outbox_events', ['status', 'next_attempt_at'])
    op.create_index('ix_outbox_events_next_attempt_at', 'outbox_events', ['next_attempt_at'])
    op.create_index('ix_outbox_events_status', 'outbox_events', ['status'])

def downgrade():
    op.drop_table('outbox_events')
    op.drop_table('ingestion_traces')
    op.drop_table('trace_processing')
    op.drop_table('ingestion_requests')
    op.drop_column("spans", "payload_hash")
