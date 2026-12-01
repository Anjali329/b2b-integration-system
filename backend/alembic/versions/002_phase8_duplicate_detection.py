"""phase 8 duplicate detection traceability columns

Revision ID: 002_phase8_duplicate_detection
Revises: 001_initial_tables
Create Date: 2026-12-01 15:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '002_phase8_duplicate_detection'
down_revision: Union[str, None] = '001_initial_tables'
branch_labels: Union[Sequence[str], None] = None
depends_on: Union[Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add indexed normalized_transaction_id column to transactions
    op.add_column(
        'transactions',
        sa.Column('normalized_transaction_id', sa.String(length=100), nullable=True),
    )
    op.execute(
        "UPDATE transactions SET normalized_transaction_id = UPPER(TRIM(transaction_id)) "
        "WHERE transaction_id IS NOT NULL"
    )
    op.create_index(
        op.f('ix_transactions_normalized_transaction_id'),
        'transactions',
        ['normalized_transaction_id'],
        unique=False,
    )

    # 2. Add traceability reference columns to duplicate_records
    op.add_column(
        'duplicate_records',
        sa.Column('original_transaction_record_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'duplicate_records',
        sa.Column('duplicate_transaction_record_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'duplicate_records',
        sa.Column('original_file_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'duplicate_records',
        sa.Column('duplicate_file_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'duplicate_records',
        sa.Column('original_source_location', sa.String(length=100), nullable=True),
    )
    op.add_column(
        'duplicate_records',
        sa.Column('source_location', sa.String(length=100), nullable=True),
    )
    op.add_column(
        'duplicate_records',
        sa.Column('details', sa.Text(), nullable=True),
    )

    op.create_foreign_key(
        'fk_duplicate_records_orig_tx_id',
        'duplicate_records',
        'transactions',
        ['original_transaction_record_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_duplicate_records_dup_tx_id',
        'duplicate_records',
        'transactions',
        ['duplicate_transaction_record_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_duplicate_records_orig_file_id',
        'duplicate_records',
        'uploaded_files',
        ['original_file_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_duplicate_records_dup_file_id',
        'duplicate_records',
        'uploaded_files',
        ['duplicate_file_id'],
        ['id'],
        ondelete='SET NULL',
    )

    op.create_index(
        op.f('ix_duplicate_records_original_transaction_record_id'),
        'duplicate_records',
        ['original_transaction_record_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_duplicate_records_duplicate_transaction_record_id'),
        'duplicate_records',
        ['duplicate_transaction_record_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_duplicate_records_original_file_id'),
        'duplicate_records',
        ['original_file_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_duplicate_records_duplicate_file_id'),
        'duplicate_records',
        ['duplicate_file_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_duplicate_records_duplicate_file_id'), table_name='duplicate_records')
    op.drop_index(op.f('ix_duplicate_records_original_file_id'), table_name='duplicate_records')
    op.drop_index(op.f('ix_duplicate_records_duplicate_transaction_record_id'), table_name='duplicate_records')
    op.drop_index(op.f('ix_duplicate_records_original_transaction_record_id'), table_name='duplicate_records')

    op.drop_constraint('fk_duplicate_records_dup_file_id', 'duplicate_records', type_='foreignkey')
    op.drop_constraint('fk_duplicate_records_orig_file_id', 'duplicate_records', type_='foreignkey')
    op.drop_constraint('fk_duplicate_records_dup_tx_id', 'duplicate_records', type_='foreignkey')
    op.drop_constraint('fk_duplicate_records_orig_tx_id', 'duplicate_records', type_='foreignkey')

    op.drop_column('duplicate_records', 'details')
    op.drop_column('duplicate_records', 'source_location')
    op.drop_column('duplicate_records', 'original_source_location')
    op.drop_column('duplicate_records', 'duplicate_file_id')
    op.drop_column('duplicate_records', 'original_file_id')
    op.drop_column('duplicate_records', 'duplicate_transaction_record_id')
    op.drop_column('duplicate_records', 'original_transaction_record_id')

    op.drop_index(op.f('ix_transactions_normalized_transaction_id'), table_name='transactions')
    op.drop_column('transactions', 'normalized_transaction_id')
