"""initial tables

Revision ID: 001_initial_tables
Revises: 
Create Date: 2026-11-29 22:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_initial_tables'
down_revision: Union[str, None] = None
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    # ── 1. uploaded_files ─────────────────────────────────────────────────────
    op.create_table(
        'uploaded_files',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('original_filename', sa.String(length=255), nullable=False),
        sa.Column('stored_filename', sa.String(length=255), nullable=False),
        sa.Column('file_hash', sa.String(length=64), nullable=False),
        sa.Column('file_format', sa.String(length=10), nullable=False),
        sa.Column('file_size', sa.BigInteger(), nullable=False),
        sa.Column('storage_path', sa.String(length=500), nullable=False),
        sa.Column('upload_status', sa.String(length=20), nullable=False, server_default='PENDING'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_uploaded_files_file_hash'), 'uploaded_files', ['file_hash'], unique=False)
    op.create_index(op.f('ix_uploaded_files_stored_filename'), 'uploaded_files', ['stored_filename'], unique=True)

    # ── 2. transactions ───────────────────────────────────────────────────────
    op.create_table(
        'transactions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('uploaded_file_id', sa.Integer(), nullable=False),
        sa.Column('transaction_id', sa.String(length=100), nullable=False),
        sa.Column('transaction_type', sa.String(length=50), nullable=False),
        sa.Column('sender_id', sa.String(length=100), nullable=True),
        sa.Column('receiver_id', sa.String(length=100), nullable=True),
        sa.Column('transaction_date', sa.DateTime(timezone=True), nullable=True),
        sa.Column('product_id', sa.String(length=100), nullable=True),
        sa.Column('quantity', sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='PENDING'),
        sa.Column('raw_data', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['uploaded_file_id'], ['uploaded_files.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_transactions_uploaded_file_id'), 'transactions', ['uploaded_file_id'], unique=False)
    op.create_index(op.f('ix_transactions_transaction_id'), 'transactions', ['transaction_id'], unique=False)
    op.create_index(op.f('ix_transactions_transaction_type'), 'transactions', ['transaction_type'], unique=False)
    op.create_index(op.f('ix_transactions_sender_id'), 'transactions', ['sender_id'], unique=False)
    op.create_index(op.f('ix_transactions_receiver_id'), 'transactions', ['receiver_id'], unique=False)
    op.create_index(op.f('ix_transactions_transaction_date'), 'transactions', ['transaction_date'], unique=False)
    op.create_index(op.f('ix_transactions_product_id'), 'transactions', ['product_id'], unique=False)
    op.create_index(op.f('ix_transactions_status'), 'transactions', ['status'], unique=False)

    # ── 3. validation_runs ────────────────────────────────────────────────────
    op.create_table(
        'validation_runs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('uploaded_file_id', sa.Integer(), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('validation_status', sa.String(length=30), nullable=False, server_default='RUNNING'),
        sa.Column('total_transactions', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('valid_transactions', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('invalid_transactions', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('warning_transactions', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('total_errors', sa.Integer(), nullable=False, server_default='0'),
        sa.ForeignKeyConstraint(['uploaded_file_id'], ['uploaded_files.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_validation_runs_uploaded_file_id'), 'validation_runs', ['uploaded_file_id'], unique=False)
    op.create_index(op.f('ix_validation_runs_validation_status'), 'validation_runs', ['validation_status'], unique=False)

    # ── 4. validation_errors ──────────────────────────────────────────────────
    op.create_table(
        'validation_errors',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('validation_run_id', sa.Integer(), nullable=False),
        sa.Column('transaction_id', sa.String(length=100), nullable=True),
        sa.Column('error_code', sa.String(length=50), nullable=False),
        sa.Column('error_category', sa.String(length=50), nullable=False),
        sa.Column('severity', sa.String(length=20), nullable=False, server_default='ERROR'),
        sa.Column('field_name', sa.String(length=100), nullable=True),
        sa.Column('actual_value', sa.Text(), nullable=True),
        sa.Column('expected_value', sa.Text(), nullable=True),
        sa.Column('source_location', sa.String(length=100), nullable=True),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('suggested_resolution', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['validation_run_id'], ['validation_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_validation_errors_validation_run_id'), 'validation_errors', ['validation_run_id'], unique=False)
    op.create_index(op.f('ix_validation_errors_transaction_id'), 'validation_errors', ['transaction_id'], unique=False)
    op.create_index(op.f('ix_validation_errors_error_code'), 'validation_errors', ['error_code'], unique=False)
    op.create_index(op.f('ix_validation_errors_error_category'), 'validation_errors', ['error_category'], unique=False)
    op.create_index(op.f('ix_validation_errors_severity'), 'validation_errors', ['severity'], unique=False)

    # ── 5. duplicate_records ──────────────────────────────────────────────────
    op.create_table(
        'duplicate_records',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('validation_run_id', sa.Integer(), nullable=False),
        sa.Column('original_transaction_id', sa.String(length=100), nullable=False),
        sa.Column('duplicate_transaction_id', sa.String(length=100), nullable=False),
        sa.Column('duplicate_type', sa.String(length=50), nullable=False),
        sa.Column('detected_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['validation_run_id'], ['validation_runs.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_duplicate_records_validation_run_id'), 'duplicate_records', ['validation_run_id'], unique=False)
    op.create_index(op.f('ix_duplicate_records_original_transaction_id'), 'duplicate_records', ['original_transaction_id'], unique=False)
    op.create_index(op.f('ix_duplicate_records_duplicate_transaction_id'), 'duplicate_records', ['duplicate_transaction_id'], unique=False)
    op.create_index(op.f('ix_duplicate_records_duplicate_type'), 'duplicate_records', ['duplicate_type'], unique=False)


def downgrade() -> None:
    op.drop_table('duplicate_records')
    op.drop_table('validation_errors')
    op.drop_table('validation_runs')
    op.drop_table('transactions')
    op.drop_table('uploaded_files')
