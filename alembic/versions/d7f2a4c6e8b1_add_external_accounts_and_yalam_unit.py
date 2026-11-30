"""add external_accounts and the Yalam unit of a location

Revision ID: d7f2a4c6e8b1
Revises: c4e6a8b0d2f3
Create Date: 2026-11-30 12:00:00.000000

The constraints sync from Yalam: external_accounts keeps each user's Yalam login (the password
encrypted), and locations.yalam_customer_id / yalam_branch_id / yalam_comp_id name the Yalam unit
whose constraints the location imports. Adds only; no rows change. The table may already exist,
created by the app's startup create_all before this migration ran.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd7f2a4c6e8b1'
down_revision: Union[str, Sequence[str], None] = 'c4e6a8b0d2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Created on its own (checkfirst), so create_table doesn't try to create it again
constraint_source = postgresql.ENUM('yalam', 'mishmarot', name='constraint_source', create_type=False)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('locations', sa.Column('yalam_customer_id', sa.Integer(), nullable=True))
    op.add_column('locations', sa.Column('yalam_branch_id', sa.Integer(), nullable=True))
    op.add_column('locations', sa.Column('yalam_comp_id', sa.Integer(), nullable=True))

    # The app's startup create_all may already have created the table and its type (it never adds the
    # locations columns above)
    constraint_source.create(op.get_bind(), checkfirst=True)
    if not sa.inspect(op.get_bind()).has_table('external_accounts'):
        _create_external_accounts_table()


def _create_external_accounts_table() -> None:
    op.create_table(
        'external_accounts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source', constraint_source, nullable=False),
        sa.Column('username', sa.String(), nullable=False),
        sa.Column('password_encrypted', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'source', name='uq_external_accounts_user_source'),
    )
    op.create_index('ix_external_accounts_id', 'external_accounts', ['id'])
    op.create_index('ix_external_accounts_user_id', 'external_accounts', ['user_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_external_accounts_user_id', table_name='external_accounts')
    op.drop_index('ix_external_accounts_id', table_name='external_accounts')
    op.drop_table('external_accounts')
    constraint_source.drop(op.get_bind(), checkfirst=True)

    op.drop_column('locations', 'yalam_comp_id')
    op.drop_column('locations', 'yalam_branch_id')
    op.drop_column('locations', 'yalam_customer_id')
