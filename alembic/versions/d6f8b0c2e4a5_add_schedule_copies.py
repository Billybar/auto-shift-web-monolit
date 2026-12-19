"""add schedule_copies

Revision ID: d6f8b0c2e4a5
Revises: c5e7a9b1d3f4
Create Date: 2026-12-17 12:00:00.000000

Named copies of a week's board (up to 2 per location and week), kept beside the real schedule. Adds
only; no rows change. The table may already exist, created by the app's startup create_all before this
migration ran.
Hand-written, like the previous migrations: autogenerate also picks up unrelated drift.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd6f8b0c2e4a5'
down_revision: Union[str, Sequence[str], None] = 'c5e7a9b1d3f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    if sa.inspect(op.get_bind()).has_table('schedule_copies'):
        return
    op.create_table(
        'schedule_copies',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('location_id', sa.Integer(), nullable=False),
        sa.Column('week_start_date', sa.Date(), nullable=False),
        sa.Column('slot', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('cards', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(
            ['location_id'], ['locations.id'], name='fk_schedule_copies_location_id', ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['created_by_user_id'], ['users.id'], name='fk_schedule_copies_created_by_user_id', ondelete='SET NULL'
        ),
        sa.UniqueConstraint(
            'location_id', 'week_start_date', 'slot', name='uq_schedule_copies_location_week_slot'
        ),
        sa.CheckConstraint('slot BETWEEN 1 AND 2', name='ck_schedule_copies_slot'),
    )
    op.create_index('ix_schedule_copies_id', 'schedule_copies', ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_schedule_copies_id', table_name='schedule_copies')
    op.drop_table('schedule_copies')
