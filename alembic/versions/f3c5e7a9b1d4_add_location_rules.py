"""add location_rules

Revision ID: f3c5e7a9b1d4
Revises: e7a9c1d3f5b6
Create Date: 2026-12-19 18:00:00.000000

A location's hard scheduling rules, one row per location. The first rule, work_streak_scope, says
whether the "at most 6 work days in a row" limit carries over the trailing streak from the previous
week ('rolling', today's behaviour) or counts only the scheduled week ('week'). Every existing
location gets a row with 'rolling', so nothing changes until a scheduler picks otherwise.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f3c5e7a9b1d4'
down_revision: Union[str, Sequence[str], None] = 'e7a9c1d3f5b6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Created on its own (checkfirst), so create_table doesn't try to create it again
work_streak_scope = postgresql.ENUM('rolling', 'week', name='workstreakscope', create_type=False)


def upgrade() -> None:
    """Upgrade schema."""
    # The app's startup create_all may already have created the (empty) table and its type
    work_streak_scope.create(op.get_bind(), checkfirst=True)
    if not sa.inspect(op.get_bind()).has_table('location_rules'):
        _create_location_rules_table()
    # Existing locations keep today's behaviour
    op.execute(
        "INSERT INTO location_rules (location_id, work_streak_scope) "
        "SELECT l.id, 'rolling' FROM locations l "
        "WHERE NOT EXISTS (SELECT 1 FROM location_rules r WHERE r.location_id = l.id)"
    )


def _create_location_rules_table() -> None:
    op.create_table(
        'location_rules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('location_id', sa.Integer(), nullable=False),
        sa.Column('work_streak_scope', work_streak_scope, server_default='rolling', nullable=False),
        sa.ForeignKeyConstraint(['location_id'], ['locations.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('location_id'),
    )
    op.create_index('ix_location_rules_id', 'location_rules', ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_location_rules_id', table_name='location_rules')
    op.drop_table('location_rules')
    work_streak_scope.drop(op.get_bind(), checkfirst=True)
